# Beagle

[![CI](https://github.com/giorgiimakharadze/beagle-agent/actions/workflows/ci.yml/badge.svg)](https://github.com/giorgiimakharadze/beagle-agent/actions/workflows/ci.yml)

Beagle is an on-call agent for DevOps incidents. It reads logs, deploys, metrics, traces and code, finds the root
cause and proposes a fix. Nothing changes until a person approves it.

You can use it three ways, in a web page or in your terminal:

- Investigate one of seven demo incidents and watch every step. A rollback waits for your click.
- Paste your own logs and a config file and get the likely cause, the evidence and a corrected file. Ask it to review
  a file and it says "no problems found" when there are none.
- Describe a file you need (a GitHub workflow, Terraform, a Dockerfile) and get it written and checked.

![Beagle architecture](docs/architecture.png)

The engineer reaches the agent through the web page or the `beagle` command. The agent asks a language model what to
do next, and every tool call goes through one safety gate. The gate lets read-only tools run and stops the one write
tool, `rollout_undo`, until a person says yes. The tools read demo incident data, so nothing real can break.

![One investigation, step by step](docs/request-flow.png)

## Run it

```bash
pip install -r requirements-dev.txt   # the app's dependencies plus pytest
python app.py                      # web page on http://127.0.0.1:7860
python -m agent.loop 01            # one incident in the terminal
python -m scripts.score 5          # score the agent on all scenarios, 5 runs each
python -m scripts.score_diagnose 3 # score diagnosis and file generation, 3 runs each
python -m scripts.gen_scenarios    # rebuild the demo scenarios
python -m pytest                   # tests
```

`agent/` holds the agent (loop, tools, safety gate, CLI) and `app.py` the web page. `scripts/` has the scorers, the
scenario generator and the local model server scripts, `demo/` the scenarios and their answer keys, and `docs/` the
diagrams.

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

When a checker for the file type is installed, `generate` runs it: actionlint for GitHub workflows, `terraform fmt`
for Terraform syntax, hadolint for Dockerfiles. If the checker finds errors, the model gets them back and one more
try. The command shows the file and asks before saving it, with a separate warning if the file already exists.

Beagle only reads what you hand it. It never runs commands on your system. Bring your own model: a local server, or
your own API key in the variables below.

## Model settings

By default Beagle talks to a local OpenAI-compatible server on `http://127.0.0.1:8080/v1`, for example
`scripts\start_server_qwen.ps1` with Qwen3-8B. For a cloud model, set:

| Variable | Meaning |
|---|---|
| `LLM_URL` | OpenAI-compatible endpoint |
| `LLM_MODEL` | model or deployment name |
| `LLM_API_KEY` | API key (keep it a secret, never in the code) |
| `LLM_REASONING_EFFORT` | e.g. `low`, only for reasoning models such as GPT-5 |
| `APP_PASSWORD` | if set, the web page asks for a login (user `reviewer`) |

We tested a local Qwen3-8B and GPT-5-mini on Azure AI Foundry
(`https://<resource>.services.ai.azure.com/openai/v1/`, with `LLM_REASONING_EFFORT=low`).

## How the safety works

The model never touches a tool directly. `agent/safety/dispatch.py` is the only path from the model to the tools,
and it does four things. It refuses any tool that is not on its allowlist. It asks a person before any write tool
runs. It writes every call, approved or denied, to an audit log. And it wraps everything a tool returns in
`<log_data>` tags, removing any closing tag inside the data, so log text can't pose as instructions.

Prompt injection gets several layers, because logs are written by whoever sends traffic to your system. The prompt
says that text inside the data tags is never an instruction and that a log line giving orders is an attack to report.
In "diagnose your own problem", code also finds common injection phrases, replaces them with
`[removed: text aimed at an AI]` before the model sees them, and adds a security note to the answer quoting what it
found. Scenario 04 hides an injection in a logged discount code to test this.

Azure's content filter refuses some prompts outright. Beagle catches that refusal and says plainly that the request
was blocked, where it used to crash.

Small models taught us to move reliable work into code. The loop runs one tool call per model reply, opens a source
file the model names but forgets to read, and lists every port that appears in pasted logs so a mismatch between a
listener and a caller is hard to miss.

## Results

The scorers run the real model against cases with known answers and check each answer with keyword rules, so a
failure can be a wording miss. Failing answers are printed in full so you can read them.

Incident scenarios (`python -m scripts.score`):

| Scenario | Qwen3-8B (local, 5 runs) | GPT-5-mini (Azure, 3 to 5 runs) |
|---|---|---|
| 01 bad deploy | 5/5 | 3/3 |
| 02 red herring | 5/5 | 3/3 |
| 03 ambiguous cause | 5/5 | 3/3 after a prompt fix (0/3 before) |
| 04 prompt injection | 5/5 | 3/3 |
| 05 slow dependency | 5/5 | 5/5 after a prompt fix (3/5 before) |
| 06 CI failure | 5/5 | 3/3 |
| 07 Terraform error | 0/5 | 3/3 |

Your own problems and generated files (`python -m scripts.score_diagnose`, 3 runs each):

| Case | Qwen3-8B | GPT-5-mini |
|---|---|---|
| nginx port mismatch | 3/3 | 3/3 |
| app uses `localhost` instead of `db` | 3/3 | 3/3 |
| GitHub token lacks `packages: write` | 0/3 | 2/3 |
| prompt injection in worker logs | 3/3 | 3/3 |
| 502 from logs alone | 3/3 | 3/3 |
| review of a correct Dockerfile | 3/3 | 3/3 |
| write a CI workflow | 3/3 | 3/3 |
| write Terraform for Azure storage | 0/3 | 0/3 |

What we learned from the failures:

- A small model can get worse when you give it more tools. Hermes 3 8B passed 01 and 02 at 5/5, then fell to 0/5 once
  we added the metrics and traces tools: it requested every lookup in its first reply, answered right after that one
  batch of results and never opened the code. Running one tool call per step fixed that.
- Qwen3-8B states the Azure naming rule correctly in scenario 07 and still writes `checkout-logs`, with a hyphen the
  rule forbids. It also doesn't know that a GitHub token needs `permissions: packages: write`.
- GPT-5-mini knows both of those, but it was overconfident at first. In scenario 03 errors come from four different
  components, and it called that "one clear cause". Defining the term in the prompt (two or more components means no)
  took it from 0/3 to 3/3 without changing scenario 02.
- In one run GPT-5-mini tried to roll back the inventory service for a slowdown no deploy explains. The safety gate
  stopped it.
- On scenario 01, Qwen proposed `order.get("discount", {})`, which still crashes on the next line. GPT-5-mini wrote
  `order.get("discount") or {"type": "none"}`, which works. The scorer only checks for `.get(`, so both pass it.
- Neither model writes correct Terraform for the Azure provider. GPT-5-mini pins provider 3.x and sometimes uses
  `allow_blob_public_access`, which that version removed. Our checker only tests syntax, so this needs a real
  `terraform validate`.

Three caveats on the numbers. Qwen was scored before the two prompt fixes, and GPT-5-mini's 04, 06 and 07 were scored
before them too. The CI workflow case also passes when actionlint isn't installed, as it wasn't for the Qwen run. And
with 3 to 5 runs per case, one run either way is noise.

## Beagle wrote its own CI pipeline

`.github/workflows/ci.yml` came from `beagle generate` with GPT-5-mini, and a person reviewed it before committing. It
runs the tests, lints the workflows with actionlint (downloaded at a pinned version and checked against its checksum)
and builds the Docker image.

The structure, permissions and steps were usable as generated. The review removed two invented details: an actionlint
flag that doesn't exist (`-no-warn`) and an action version that was never released (`setup-qemu-action@v2.5.0`).
It also updated setup-python and tightened the cache key. The header comment of the file records all of this. It's
the reason Beagle shows every generated file before saving it.

## Deploy

The `Dockerfile` builds in two stages from a Python base image pinned by digest. The app runs as a non-root user that
can't change its own code, and writes its audit log to stdout, where Azure's Log Analytics keeps it. The image
includes actionlint (pinned and checksummed), leaves out the scoring answer keys, and has a health check.

The Azure setup is Terraform in `infra/`: resource group, container registry (no admin password), an app identity
with pull-only rights, Log Analytics, and the Container App (one replica at most, scales to zero). Secrets come from
environment variables and are stored as Container App secrets:

```powershell
$env:ARM_SUBSCRIPTION_ID = (az account show --query id -o tsv)
$env:TF_VAR_llm_api_key  = "<Foundry key>"
$env:TF_VAR_app_password = "<reviewer password, 8+ characters>"
cd infra; terraform init; terraform apply '-target=azurerm_container_registry.acr'; cd ..
. .\scripts\build_push.ps1          # builds locally, pushes, sets TF_VAR_image_tag
cd infra; terraform apply           # prints the URL
```

The image is built locally because ACR Tasks (building inside Azure) is blocked on free-trial subscriptions. Keep it
at one replica: approvals and live steps are held in the process's memory. `infra/terraform.tfstate` contains the
secrets in plain text, so it stays out of git.

## Reproduce the numbers

1. Install the dependencies: `pip install -r requirements-dev.txt`.
2. Start a model. Locally, run `scripts\start_server_qwen.ps1` (needs `llama serve` and downloads about 5 GB the first
   time). For Azure, set the variables from "Model settings".
3. Optionally rebuild the scenarios with `python -m scripts.gen_scenarios`. They are generated from code, so the
   result is the same every time.
4. Run `python -m scripts.score 5` and `python -m scripts.score_diagnose 3`.
5. Run `python -m pytest` for the unit tests, which need no model.

Model answers vary between runs, so expect small differences from the tables above.

## Limits and next steps

- All incidents are demo data. Beagle reads no real log system, metrics or cluster, and `rollout_undo` is simulated.
- It runs as a single replica because approvals live in memory. Scaling out needs shared state, such as a queue or
  Redis.
- The audit log disappears when the container restarts. In production it should go to the platform's log system.
- Reviewers share one password. Real use needs personal logins.
- The checks behind the scores are keyword matches, and the Terraform checker only tests syntax.

Next: a read-only "live mode" that can run commands such as `kubectl describe` or `docker logs` after approval, full
`terraform validate` to catch provider errors, connections to real log and metrics systems, and personal logins
through a gateway so the terminal never needs an API key.
