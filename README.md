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
python score.py 5                  # score the agent on all scenarios, 5 runs each
python -m pytest                   # tests
```

## Model settings

By default Beagle talks to a local OpenAI-compatible server on `http://127.0.0.1:8080/v1` (e.g. `start_server_qwen.ps1`).
For a cloud model set:

| Variable | Meaning |
|---|---|
| `LLM_URL` | OpenAI-compatible endpoint |
| `LLM_MODEL` | model or deployment name |
| `LLM_API_KEY` | API key (keep it a secret, never in the code) |
| `LLM_REASONING_EFFORT` | e.g. `low`, only for reasoning models such as GPT-5 |
| `APP_PASSWORD` | if set, the web page asks for a login (user `reviewer`) |
