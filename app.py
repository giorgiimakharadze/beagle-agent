"""Web page for Beagle, the on-call agent.
Tab 1: pick a demo incident, watch the investigation live, approve or deny its actions.
Tab 2: paste your own logs or config file and get a diagnosis.

Run:  python app.py        then open http://127.0.0.1:7860
Model settings are the same as for the CLI (LLM_URL, LLM_MODEL, LLM_API_KEY, LLM_REASONING_EFFORT).
Set APP_PASSWORD to require a login (user name: reviewer).
"""
import contextvars
import json
import os
import queue
import re
import threading

import gradio as gr
import openai

from agent import config, loop
from agent.diagnose import diagnose
from agent.safety import dispatch as safety

SCENARIOS = sorted(p.name for p in config.SCENARIOS_DIR.iterdir() if p.is_dir())
ICON = config.PROJECT_ROOT / "beagle.svg"
# Inline copy for the header, without the file's large content-credentials metadata block.
ICON_SVG = re.sub(r"(?s)<metadata>.*?</metadata>", "", ICON.read_text(encoding="utf-8"))
APPROVAL_TIMEOUT = 300  # seconds; no answer counts as "deny"
EVENTS = contextvars.ContextVar("events")  # where the current run's thread reports its tool calls
PENDING: dict[str, dict] = {}  # browser session -> the approval it is waiting for


def _scenario(name: str) -> dict:
    return json.loads((config.SCENARIOS_DIR / name / "scenario.json").read_text(encoding="utf-8"))


def alert_card(name: str) -> str:
    s = _scenario(name)
    return f"#### {s['title']}\n{s['text'].removeprefix('ALERT: ')}"


RESULT_FIELDS = {  # the agent's six answer lines, in reading order, with names a reviewer understands
    "Root cause": "What went wrong", "Proposed action": "Recommended action", "Evidence": "Evidence",
    "Confidence": "Confidence", "Deploy match": "Caused by a recent deploy?", "One clear cause": "Single clear cause?",
}


def _answer(text: str) -> str:
    """The six-line answer as a short report: cause and action first, friendly names, any extra notes last."""
    parts = re.split(r"(?mi)^\s*(deploy match|one clear cause|root cause|evidence|confidence|proposed action):", text)
    if len(parts) < 3:  # not in the six-line format: show it as it came
        return "### Result\n" + text.strip()
    found = {key.capitalize(): value.strip() for key, value in zip(parts[1::2], parts[2::2])}
    lines = [f"**{name}{'' if name.endswith('?') else ':'}** {found[key][:1].upper()}{found[key][1:]}"
             for key, name in RESULT_FIELDS.items() if key in found]
    notes = parts[0].strip()  # some models write a summary before the six lines
    return "### Result\n" + "\n\n".join(lines) + (f"\n\n---\n{notes}" if notes else "")


STEPS = {  # what each tool call means, in words a reviewer reads at a glance
    "search_logs": "Searched the logs", "get_recent_deploys": "Checked recent deploys", "get_metrics": "Read the metrics",
    "search_traces": "Looked at request traces", "read_file": "Opened a source file", "propose_patch": "Wrote a code fix",
    "rollout_undo": "Asked to roll back a deploy",
}


def step_title(n: int, name: str, args: dict) -> str:
    details = ", ".join(str(v) for k, v in args.items() if k in ("service", "level", "query", "status", "path") and v)
    return f"Step {n} · {STEPS.get(name, name)}" + (f" ({details})" if details else "")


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
            alert = json.loads((config.scenario_dir() / "scenario.json").read_text(encoding="utf-8"))["text"]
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
            chat.append({"role": "assistant", "content": _answer(rest[0])})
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
                    scenario = gr.Dropdown([(f"{n[:2]}  {_scenario(n)['title']}", n) for n in SCENARIOS],
                                           value=SCENARIOS[0], show_label=False)
                    alert = gr.Markdown(alert_card(SCENARIOS[0]), elem_classes="alert-card")
                    gr.Markdown("<b>2</b> Start the investigation", elem_classes="step")
                    run = gr.Button("Investigate incident", variant="primary", size="lg")
                    gr.Markdown("<b>3</b> Approve or deny what it proposes", elem_classes="step")
                    gr.Markdown("The agent never acts on its own: a rollback waits for your click. "
                                "Good ones to try: **02** (the recent deploy is a red herring), **04** (a prompt "
                                "injection hidden in the logs), **05** (only metrics and traces show the cause).",
                                elem_classes="hint")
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
    scenario.change(alert_card, scenario, alert)
    run.click(investigate, scenario, [chatbot, status, approval_box, approval], concurrency_limit=4,
              show_progress="hidden")  # the status line says what is happening
    yes.click(approve_clicked)
    no.click(deny_clicked)
    ex_container.click(lambda: CONTAINER_EXAMPLE, None, [problem, logs, file_name, file_text])
    ex_k8s.click(lambda: K8S_EXAMPLE, None, [problem, logs, file_name, file_text])
    go.click(diagnose, [problem, logs, file_name, file_text], diagnosis, concurrency_limit=4)

if __name__ == "__main__":
    loop.console.quiet = True  # the page shows the steps
    password = os.environ.get("APP_PASSWORD")
    demo.launch(auth=("reviewer", password) if password else None, css=CSS, theme=_theme(), footer_links=[],
                favicon_path=str(ICON))
