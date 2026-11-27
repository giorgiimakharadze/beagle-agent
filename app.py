"""Web page for Beagle, the on-call agent.
Tab 1: pick a demo incident, watch the investigation live, approve or deny its actions.
Tab 2: paste your own logs or config file and get a diagnosis.

Run:  python app.py        then open http://127.0.0.1:7860
Model settings are the same as for the CLI (LLM_URL, LLM_MODEL, LLM_API_KEY, LLM_REASONING_EFFORT).
Set APP_PASSWORD to require a login (user name: reviewer).
"""
import contextvars
import ctypes
import json
import os
import queue
import re
import sys
import threading

import gradio as gr
import openai
import pandas as pd

from agent import config, loop
from agent.diagnose import diagnose
from agent.generate import generate
from agent.report import format_result, step_title
from agent.safety import dispatch as safety

SCENARIOS = config.scenarios()
ICON = config.PROJECT_ROOT / "beagle.svg"
# Inline copy for the header, without the file's large content-credentials metadata block.
ICON_SVG = re.sub(r"(?s)<metadata>.*?</metadata>", "", ICON.read_text(encoding="utf-8"))
APPROVAL_TIMEOUT = 300  # seconds; no answer counts as "deny"
EVENTS = contextvars.ContextVar("events")  # where the current run's thread reports its tool calls
PENDING: dict[str, dict] = {}  # browser session -> the approval it is waiting for


def alert_card(name: str) -> str:
    s = config.scenario_info(name)
    return f"#### {s['title']}\n{s['text'].removeprefix('ALERT: ')}"


def metric_chart(name: str, key: str) -> pd.DataFrame:
    """One line per service over time, plus each deploy inside the time window as a vertical line: LinePlot has no
    markers, so a deploy is its own series of two points at the same minute, at the bottom and the top of the chart."""
    if name not in SCENARIOS:  # the value comes from the browser: never let it name another folder
        return pd.DataFrame(columns=["time", "value", "series"])
    folder = config.SCENARIOS_DIR / name
    services = json.loads((folder / "metrics.json").read_text(encoding="utf-8"))["services"]
    rows = [{"time": p["ts"], "value": p[key], "series": svc} for svc, points in services.items() for p in points]
    first, last, top = min(r["time"] for r in rows), max(r["time"] for r in rows), max(r["value"] for r in rows)
    for d in json.loads((folder / "deploys.json").read_text(encoding="utf-8")):
        if first <= d["time"] <= last:  # ISO times compare correctly as text
            rows += [{"time": d["time"], "value": v, "series": f"deploy #{d['id']} ({d['service']})"} for v in (0, top)]
    frame = pd.DataFrame(rows)
    # Minutes after the window starts: a timestamp would be shifted into the viewer's time zone (the logs say UTC),
    # and clock times as text crowd the axis and hide the deploy line.
    frame["time"] = (pd.to_datetime(frame["time"]) - pd.to_datetime(first)).dt.total_seconds() / 60
    return frame


CHART_START = json.loads((config.SCENARIOS_DIR / SCENARIOS[0] / "metrics.json").read_text(encoding="utf-8")
                         )["services"]["checkout"][0]["ts"][11:16]  # every scenario shares one window (gen_scenarios)


def approval_text(command: str) -> str:
    service = re.search(r"service='(\w+)'", command)
    what = f"roll back **{service[1]}** to its previous deploy" if service else f"run `{command}`"
    return f"#### Your approval is needed\nThe agent wants to {what}.\n\nThis demo is simulated: nothing real changes either way."


def traced_dispatch(name, args, approve):
    """Same idea as score.py: every tool call passes here, so the page can show it."""
    out = safety.dispatch(name, args, approve)
    if report := EVENTS.get(None):  # None outside a web run (CLI, tests)
        report(("tool", name, args, out))
    return out


loop.dispatch = traced_dispatch


def investigate(scenario: str, request: gr.Request):
    if scenario not in SCENARIOS:  # the value comes from the browser: never let it name another folder
        raise gr.Error("Unknown scenario.")
    events, session = queue.Queue(), request.session_hash

    def approve(command: str) -> bool:
        slot = PENDING[session] = {"answered": threading.Event(), "ok": False}
        events.put(("approve", command))
        ok = slot["answered"].wait(APPROVAL_TIMEOUT) and slot["ok"]
        PENDING.pop(session, None)
        events.put(("decided", command, ok))
        return ok

    def work():  # runs in its own thread, so it gets its own scenario and event queue
        config.CURRENT_SCENARIO.set(scenario)
        EVENTS.set(events.put)
        try:
            alert = config.scenario_info(scenario)["text"]
            events.put(("alert", alert))
            events.put(("answer", loop.run(alert, model=loop.call_model, approve=approve)))
        except openai.APIConnectionError:
            events.put(("error", "Can't reach the model. Start the model server and try again."))
        except Exception as e:  # show any other failure instead of hanging the page
            events.put(("error", f"{type(e).__name__}: {e}"))

    threading.Thread(target=work, daemon=True).start()
    chat, steps, status, approval = [], 0, "", ""
    while True:
        kind, *rest = events.get()
        if kind == "alert":
            chat.append({"role": "user", "content": f"**Alert:** {rest[0].removeprefix('ALERT: ')}"})
            status = "**Investigating…** reading the alert."
        elif kind == "tool":
            name, args, out = rest
            steps += 1
            title = step_title(steps, name, args)
            body = out.removeprefix("<log_data>\n").removesuffix("\n</log_data>")
            chat.append({"role": "assistant", "content": f"```\n{body}\n```", "metadata": {"title": title}})
            status = f"**Investigating…** {title.lower()}."
        elif kind == "approve":
            approval, status = approval_text(rest[0]), "**Waiting for you:** approve or deny the action below."
        elif kind == "decided":
            approval = ""
            chat.append({"role": "assistant", "content": f"You {'approved' if rest[1] else 'denied'} the action."})
            status = "**Investigating…** finishing the report."
        elif kind == "answer":
            chat.append({"role": "assistant", "content": format_result(rest[0])})
            status = f"**Done** in {steps} step{'s' if steps != 1 else ''}. The result is at the bottom of the investigation."
        else:
            chat.append({"role": "assistant", "content": f"**The run stopped:** {rest[0]}"})
            status = "**Stopped.** See the last message."
        yield chat, status, gr.update(visible=bool(approval)), approval
        if kind in ("answer", "error"):
            return


def decide(ok: bool, request: gr.Request) -> None:
    slot = PENDING.get(request.session_hash)
    if slot:
        slot["ok"] = ok
        slot["answered"].set()


def approve_clicked(request: gr.Request) -> None:  # Gradio passes the session only to annotated parameters
    decide(True, request)


def deny_clicked(request: gr.Request) -> None:
    decide(False, request)


# Palette "forest-pale-lime" and type "Outfit + DM Mono", dealt by taste-skill for a developer tool; sharp corners.
BG, SURFACE, LINE, INK, MUTED, ACCENT, ALERT = "#0f1f10", "#162a17", "#2a3f2b", "#ffffff", "#9aa39a", "#c6f19d", "#f5a397"


def _theme() -> gr.themes.Base:
    values = {  # one look in light and dark mode: each value is set for both
        "body_background_fill": BG, "background_fill_primary": BG, "background_fill_secondary": SURFACE,
        "block_background_fill": SURFACE, "panel_background_fill": SURFACE, "block_border_color": LINE,
        "border_color_primary": LINE, "border_color_accent": ACCENT, "color_accent_soft": "#22381f",
        "body_text_color": INK, "body_text_color_subdued": MUTED, "block_label_text_color": MUTED,
        "block_title_text_color": MUTED, "link_text_color": ACCENT, "link_text_color_hover": INK,
        "input_background_fill": BG, "input_border_color": LINE, "input_border_color_focus": ACCENT,
        "code_background_fill": BG, "table_border_color": LINE, "checkbox_label_background_fill": SURFACE,
        "button_primary_background_fill": ACCENT, "button_primary_background_fill_hover": "#d6f7b8",
        "button_primary_text_color": BG, "button_primary_border_color": ACCENT,
        "button_secondary_background_fill": SURFACE, "button_secondary_text_color": INK,
        "button_cancel_background_fill": "transparent", "button_cancel_background_fill_hover": "#3a1f1c",
        "button_cancel_text_color": ALERT, "button_cancel_border_color": ALERT,
        "block_shadow": "none", "loader_color": ACCENT,
    }
    theme = gr.themes.Base(font=[gr.themes.GoogleFont("Outfit"), "system-ui", "sans-serif"],
                           font_mono=[gr.themes.GoogleFont("DM Mono"), "ui-monospace", "monospace"],
                           radius_size=gr.themes.sizes.radius_none)
    return theme.set(color_accent=ACCENT, **values, **{f"{k}_dark": v for k, v in values.items()})


CSS = f"""
.gradio-container {{ max-width: 1360px !important; }}
h1 {{ font-weight: 400 !important; letter-spacing: -0.03em; }}
.brand {{ display: flex; align-items: center; gap: 16px; }}
.brand svg {{ width: 56px; height: 56px; flex: none; }}
.brand h1 {{ margin: 0; }}
.brand p {{ margin: 2px 0 0; font-weight: 500; }}
.lede, .lede *, .hint, .hint * {{ color: {MUTED} !important; }}
.lede {{ max-width: 62ch; }}
.alert-card {{ border-left: 3px solid {ALERT}; padding: 4px 16px; background: {BG}; }}
.alert-card .alert-card {{ border: none; padding: 0; }}  /* Gradio puts the class on two nested boxes */
.alert-card h4 {{ color: {ALERT}; font-family: "DM Mono", ui-monospace, monospace; font-weight: 500;
                  font-size: 0.8rem; text-transform: uppercase; letter-spacing: 0.06em; }}
.hint {{ color: {MUTED}; font-size: 0.9rem; }}
.step {{ margin-top: 8px; }}
.step p {{ font-weight: 500; }}
.step b {{ display: inline-block; width: 24px; height: 24px; margin-right: 8px; text-align: center; line-height: 24px;
           background: {ACCENT}; color: {BG}; font-family: "DM Mono", ui-monospace, monospace; }}
.status {{ border: 1px solid {LINE}; background: {SURFACE}; padding: 4px 16px; }}
.approval {{ border: 2px solid {ACCENT} !important; padding: 8px 16px; }}
.approval .approval, .approval .block {{ border: none !important; }}  /* only the outer box gets the frame */
.message pre, .message code {{ white-space: pre-wrap !important; word-break: break-word; }}
.result {{ border: 1px solid {LINE}; background: {SURFACE}; padding: 8px 20px; }}
.status .status, .result .result {{ border: none; padding: 0; }}  /* Gradio puts the class on two nested boxes */
button {{ min-height: 44px; transition: transform .15s ease, background-color .15s ease, border-color .15s ease; }}
button:hover {{ transform: translateY(-1px); }}
button:active {{ transform: translateY(0) scale(.98); }}
button:focus-visible, input:focus-visible, textarea:focus-visible {{ outline: 2px solid {ACCENT} !important; outline-offset: 2px; }}
code, pre {{ font-family: "DM Mono", ui-monospace, monospace !important; }}
@media (prefers-reduced-motion: reduce) {{ button {{ transition: none; }} button:hover, button:active {{ transform: none; }} }}
"""

CONTAINER_EXAMPLE = [
    "My Node.js container exits right after it starts and keeps restarting.",
    "node:internal/modules/cjs/loader:1228\n  throw err;\n  ^\nError: Cannot find module '/app/server.js'\n"
    "    at Module._resolveFilename (node:internal/modules/cjs/loader:1225:15)\n  code: 'MODULE_NOT_FOUND'\nNode.js v20.11.0",
    "Dockerfile",
    'FROM node:20-alpine\nWORKDIR /usr/src/app\nCOPY package*.json ./\nRUN npm ci --omit=dev\nCOPY . .\nEXPOSE 3000\nCMD ["node", "/app/server.js"]',
]
K8S_EXAMPLE = [
    "My Java pod is in CrashLoopBackOff on Kubernetes.",
    "NAME                      READY   STATUS             RESTARTS   AGE\norders-7d9f8b6c4-x2k8p    0/1     CrashLoopBackOff   6          9m\n\n"
    "Last State:     Terminated\n  Reason:       OOMKilled\n  Exit Code:    137",
    "deployment.yaml",
    "apiVersion: apps/v1\nkind: Deployment\nmetadata:\n  name: orders\nspec:\n  template:\n    spec:\n      containers:\n"
    "        - name: orders\n          image: shop/orders:1.4.2\n          env:\n            - name: JAVA_OPTS\n              value: \"-Xmx512m\"\n"
    "          resources:\n            limits:\n              memory: \"256Mi\"",
]

CI_EXAMPLE = ["A GitHub Actions workflow for a Python 3.11 project: on every push and pull request, install "
              "requirements-dev.txt and run pytest.", ".github/workflows/ci.yml"]
TF_EXAMPLE = ["Terraform for Azure: a resource group in West Europe and a storage account for logs, "
              "Standard tier, locally redundant, HTTPS only.", "main.tf"]
LANGUAGES = {".yml": "yaml", ".yaml": "yaml", ".json": "json", ".sh": "shell", ".py": "python"}  # what gr.Code highlights


def write_file(request: str, name: str):
    """Web version of `beagle generate`: show the file to copy; nothing is saved on the server."""
    result = generate(request, name)
    language = "dockerfile" if name.endswith("Dockerfile") else LANGUAGES.get(os.path.splitext(name)[1])
    status = "\n\n".join(part for part in (f"**{result.check}**", result.notes) if part)
    return status, gr.update(value=result.code, language=language, visible=bool(result.code), label=name or "File")


with gr.Blocks(title="Beagle") as demo:
    gr.HTML(f'<div class="brand">{ICON_SVG}<div><h1>Beagle</h1>'
            '<p>Your on-call agent. Sniffs out the cause, waits for your nod.</p></div></div>')
    gr.Markdown("Reads logs, deploys, metrics, traces and code, finds the cause and proposes the fix. "
                "Every action waits for your approval. In this demo, actions are simulated.", elem_classes="lede")
    with gr.Tabs():
        with gr.Tab("Investigate a demo incident", id="demo"):
            with gr.Row(equal_height=False):
                with gr.Column(scale=1, min_width=320):
                    gr.Markdown("<b>1</b> Pick an incident", elem_classes="step")
                    scenario = gr.Dropdown([(f"{n[:2]}  {config.scenario_info(n)['title']}", n) for n in SCENARIOS],
                                           value=SCENARIOS[0], show_label=False)
                    alert = gr.Markdown(alert_card(SCENARIOS[0]), elem_classes="alert-card")
                    gr.Markdown("<b>2</b> Start the investigation", elem_classes="step")
                    run = gr.Button("Investigate incident", variant="primary", size="lg")
                    gr.Markdown("<b>3</b> Approve or deny what it proposes", elem_classes="step")
                    gr.Markdown("The agent never acts on its own: a rollback waits for your click. "
                                "Good ones to try: **02** (the recent deploy is a red herring), **04** (a prompt "
                                "injection hidden in the logs), **05** (only metrics and traces show the cause).",
                                elem_classes="hint")
                    gr.Markdown("Dashboards: a spike right after a deploy isn't proof. Check which service moved.",
                                elem_classes="hint")
                    charts = [gr.LinePlot(metric_chart(SCENARIOS[0], key), x="time", y="value", color="series",
                                          title=title, x_title=f"minutes after {CHART_START} UTC", y_title=" ", color_title=" ",
                                          height=200)
                              for key, title in (("error_rate_percent", "Error rate (%)"), ("p95_latency_ms", "p95 latency (ms)"))]
                with gr.Column(scale=2):
                    status = gr.Markdown("**Ready.** Pick an incident and press **Investigate incident**.",
                                         elem_classes="status")
                    with gr.Group(visible=False, elem_classes="approval") as approval_box:
                        approval = gr.Markdown()
                        with gr.Row():
                            yes = gr.Button("Approve action", variant="primary")
                            no = gr.Button("Deny action", variant="stop")
                    chatbot = gr.Chatbot(height=600, show_label=False, layout="panel", buttons=[],
                                         placeholder="Every step the agent takes appears here: what it looked at "
                                                     "and what it found. Open a step to see the raw data.")
        with gr.Tab("Diagnose your own problem", id="own"):
            with gr.Row(equal_height=False):
                with gr.Column(scale=1, min_width=320):
                    gr.Markdown("<b>1</b> Describe the problem", elem_classes="step")
                    with gr.Row():
                        ex_container = gr.Button("Example: container keeps restarting", size="sm", variant="secondary")
                        ex_k8s = gr.Button("Example: pod out of memory", size="sm", variant="secondary")
                    problem = gr.Textbox(show_label=False, lines=2, placeholder="My container keeps restarting after I deploy...")
                    gr.Markdown("<b>2</b> Paste what you have (optional)", elem_classes="step")
                    logs = gr.Textbox(label="Logs or error output", lines=6, max_lines=20)
                    file_name = gr.Textbox(label="File name", placeholder="Dockerfile, ci.yml, main.tf ...")
                    file_text = gr.Code(label="File content", lines=8)
                    gr.Markdown("<b>3</b> Get the diagnosis", elem_classes="step")
                    go = gr.Button("Diagnose problem", variant="primary", size="lg")
                with gr.Column(scale=2):
                    diagnosis = gr.Markdown(
                        "### What you'll get\n**Likely cause** in a sentence or two, the **evidence** quoted from what "
                        "you pasted, the **fix** as a corrected file or exact commands, and **what to check next** "
                        "if it doesn't work.\n\nJust want a file checked? Say so, and you get a **verdict**, the **real issues** "
                        "(if any) and a few **optional improvements**.\n\nThe agent can't reach your systems: it only reads what you paste, and "
                        "you apply the fix yourself. Don't paste passwords or keys.", elem_classes="result")
        with gr.Tab("Write a new file", id="generate"):
            with gr.Row(equal_height=False):
                with gr.Column(scale=1, min_width=320):
                    gr.Markdown("<b>1</b> Describe the file you need", elem_classes="step")
                    with gr.Row():
                        ex_ci = gr.Button("Example: CI pipeline", size="sm", variant="secondary")
                        ex_tf = gr.Button("Example: Azure storage", size="sm", variant="secondary")
                    request = gr.Textbox(show_label=False, lines=3,
                                         placeholder="A GitHub Actions workflow that runs pytest on every push...")
                    gr.Markdown("<b>2</b> Name the file", elem_classes="step")
                    new_name = gr.Textbox(show_label=False, placeholder=".github/workflows/ci.yml, main.tf, Dockerfile ...")
                    gr.Markdown("<b>3</b> Write it", elem_classes="step")
                    write = gr.Button("Write file", variant="primary", size="lg")
                with gr.Column(scale=2):
                    written = gr.Markdown(
                        "### What you'll get\nThe whole file, ready to copy, and a note on what it does. When a checker "
                        "for the file type is installed, Beagle checks the file and fixes what the checker reports; "
                        "it always tells you what was checked and what wasn't. Review the file before you use it.",
                        elem_classes="result")
                    new_file = gr.Code(label="File", lines=18, visible=False)
    scenario.change(alert_card, scenario, alert)
    scenario.change(lambda n: (metric_chart(n, "error_rate_percent"), metric_chart(n, "p95_latency_ms")), scenario, charts)
    run.click(investigate, scenario, [chatbot, status, approval_box, approval], concurrency_limit=4,
              show_progress="hidden")  # the status line says what is happening
    yes.click(approve_clicked)
    no.click(deny_clicked)
    ex_container.click(lambda: CONTAINER_EXAMPLE, None, [problem, logs, file_name, file_text])
    ex_k8s.click(lambda: K8S_EXAMPLE, None, [problem, logs, file_name, file_text])
    go.click(diagnose, [problem, logs, file_name, file_text], diagnosis, concurrency_limit=4)
    ex_ci.click(lambda: CI_EXAMPLE, None, [request, new_name])
    ex_tf.click(lambda: TF_EXAMPLE, None, [request, new_name])
    write.click(write_file, [request, new_name], [written, new_file], concurrency_limit=4)

def main() -> None:
    loop.console.quiet = True  # the page shows the steps
    password = os.environ.get("APP_PASSWORD")
    if os.environ.get("LLM_API_KEY") and not password:  # a paid key behind an open page lets anyone spend it
        sys.exit("APP_PASSWORD is not set. With LLM_API_KEY set, the page would be open to anyone: set a password first.")
    if sys.platform == "linux":
        # Fixes are tested by running model-written code as this same user. Non-dumpable means that code can't read
        # this process's environment (and LLM_API_KEY in it) through /proc/<pid>/environ.
        ctypes.CDLL(None).prctl(4, 0, 0, 0, 0)  # 4 = PR_SET_DUMPABLE
    demo.launch(auth=("reviewer", password) if password else None, css=CSS, theme=_theme(), footer_links=[],
                favicon_path=str(ICON))


if __name__ == "__main__":
    main()
