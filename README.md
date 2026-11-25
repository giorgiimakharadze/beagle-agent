---
title: Beagle
emoji: 🐶
colorFrom: green
colorTo: gray
sdk: gradio
sdk_version: 6.32.0
python_version: "3.11"
app_file: app.py
pinned: false
short_description: On-call agent that sniffs out the cause, waits for your nod
---

# Beagle

An on-call agent for DevOps incidents. It reads logs, deploys, metrics, traces and code, finds the root cause and
proposes a fix, and nothing runs without a human's approval.

- **Investigate a demo incident:** seven scored scenarios (bad deploy, red herring, unclear cause, prompt injection,
  slow dependency, CI failure, Terraform error). Every step is shown; rollbacks wait for your click and are simulated.
- **Diagnose your own problem:** paste logs and a config file, get the likely cause, the evidence and the fix.

## Run locally

```bash
pip install -r requirements-dev.txt   # the app's dependencies plus pytest
python app.py                      # web page on http://127.0.0.1:7860
python -m agent.loop 01            # one incident in the terminal
python -m scripts.score 5          # score the agent on all scenarios, 5 runs each
python -m scripts.score_diagnose 3 # score diagnosis and file generation, 3 runs each
python -m scripts.gen_scenarios    # rebuild the demo scenarios
python -m pytest                   # tests
```

Project layout: `agent/` is the agent (loop, tools, safety gate, CLI), `app.py` the web page, `tests/` the tests,
`scripts/` the scorers, the scenario generator and the local model server scripts, `demo/` the scenarios and answer
keys, `docs/` the diagrams.

## In your terminal

```bash
pip install -e .                   # installs the `beagle` command (from a clone of this repo)
beagle scenarios                   # list the demo incidents
beagle investigate 01              # investigate one, step by step; rollbacks ask [y/N]
beagle review Dockerfile           # check a file: verdict, real issues, optional improvements
beagle diagnose "pod keeps crashing" --logs crash.log --file deployment.yaml
kubectl logs my-pod | beagle diagnose "pod keeps crashing"   # piped logs work too
beagle generate "workflow that runs pytest on every push" --out .github/workflows/ci.yml
beagle web                         # start the web page
```

`generate` checks the new file when a checker is installed (actionlint for GitHub workflows, terraform for
Terraform syntax, hadolint for Dockerfiles), gives the model one retry with the checker's errors, and asks before saving.

Beagle only reads what you hand it: it never runs commands on your system, and writes a file only after you say yes.
Bring your own model: a local server, or your own API key in the variables below.

## Model settings

By default Beagle talks to a local OpenAI-compatible server on `http://127.0.0.1:8080/v1` (e.g. `scripts\start_server_qwen.ps1`).
For a cloud model set:

| Variable | Meaning |
|---|---|
| `LLM_URL` | OpenAI-compatible endpoint |
| `LLM_MODEL` | model or deployment name |
| `LLM_API_KEY` | API key (keep it a secret, never in the code) |
| `LLM_REASONING_EFFORT` | e.g. `low`, only for reasoning models such as GPT-5 |
| `APP_PASSWORD` | if set, the web page asks for a login (user `reviewer`) |
