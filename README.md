# RAG-to-Riches — Incident Copilot

**University of Wisconsin–Madison | CS 620 Capstone Project**

**Repository:** https://github.com/yeet302/RAG-to-Riches

**Live app:** https://incident-copilot-team2.azurewebsites.net (Azure App Service; it may be paused between demos to save credits, and takes a few minutes to start)

## Team

Navya P., John W., Roshan S., Justina R., Kalyan M., and Lantian Y.

## Project overview

RAG-to-Riches is an AI-assisted incident investigation system for a microservices application. Instead of asking an engineer to search application logs, source files, and documentation independently, Incident Copilot coordinates three specialist agents and combines their evidence into an investigation report.

The project uses a modified version of the [OpenTelemetry Demo](https://github.com/open-telemetry/opentelemetry-demo) application as a test environment. The team has introduced known faults into the [`opentelemetry-demo` branch](https://github.com/yeet302/RAG-to-Riches/tree/opentelemetry-demo), allowing us to compare agent-generated diagnoses with known root causes and expected code changes.

## How the system works

1. **A user submits a question** about an error, symptom, or incident through the frontend or orchestrator API.
2. **The orchestrator analyzes the question** and assigns work to relevant specialist agents. For multi-source investigations, it can pass evidence between stages.
3. **The Logs Agent** retrieves and analyzes relevant telemetry or application logs to identify symptoms and patterns.
4. **The Documentation Agent** retrieves relevant technical documentation and context.
5. **The Code Agent** searches the indexed repository through Azure AI Search, reads source code through the GitHub API, and investigates possible causes. It verifies reported source-line citations against the source content it actually retrieved.
6. **The orchestrator combines findings** into a response that may include a likely cause, cited evidence, proposed investigation or remediation steps, confidence information, and an execution trace. Missing evidence or inaccessible services are reported rather than silently treated as successful results.

### Main components

| Component | Directory | Purpose |
| --- | --- | --- |
| Web frontend | [`frontend/`](frontend/) | User interface for submitting questions and reviewing responses |
| Orchestrator | [`orchestrator/`](orchestrator/) · [README](https://github.com/yeet302/RAG-to-Riches/blob/main/orchestrator/README.md) | Question analysis, agent routing, evidence coordination, and answer synthesis |
| Code Agent | [`code_agent/`](code_agent/) · [README](https://github.com/yeet302/RAG-to-Riches/blob/main/code_agent/README.md) | GitHub source investigation using Azure Foundry and Azure AI Search |
| Logs Agent | [`logs_agent/`](logs_agent/) · [README](https://github.com/yeet302/RAG-to-Riches/blob/main/logs_agent/README.md) | Application-log and telemetry investigation |
| Documentation Agent | [`docs_agent/`](docs_agent/) · [README](https://github.com/yeet302/RAG-to-Riches/blob/main/docs_agent/README.md) | Documentation retrieval and contextual evidence |
| Bug-injected application | [`opentelemetry-demo` branch](https://github.com/yeet302/RAG-to-Riches/tree/opentelemetry-demo) | Shared OpenTelemetry Demo source for controlled accuracy testing |

See [`orchestrator/PIPELINE_SUMMARY.md`](orchestrator/PIPELINE_SUMMARY.md) and [`orchestrator/INTEGRATION.md`](orchestrator/INTEGRATION.md) for more details about the architecture and service contracts.

### What you can do in the app

- **Ask a question** in plain language, or pick a known incident from the home page. The home page lists the planted bugs with their live status from the logs.
- **Watch the investigation** as it happens: planning, then the logs, documentation and source code agents, then the answer.
- **Read the likely cause** in one sentence, with a **confidence score**. Clicking the score shows how it was calculated.
- **Check the evidence.** Every log line, source file and documentation page the answer used is numbered and can be opened to see the exact excerpt.
- **Work through suggested fixes** one at a time. Each fix says why it helps, what to change (file, current value and new value) and what to check afterward. Marking a fix as worked or not worked updates the plan.
- **Ask follow-up questions**, which can be hidden.
- **See timing and routing:** which agents ran, which ran in parallel, how long each took, and advice on the slowest step.
- **Check agent status** in the header: each agent shows as ready, degraded or offline.
- **Review past answers** on the **Accuracy Results** page: every question is saved, reviewers record whether the answer and fix were correct, and the results can be downloaded as CSV.

## Prerequisites

- Git and a supported Python environment (Python 3.11+ is recommended for the Code Agent).
- Node.js and npm for the frontend.
- Azure CLI and an Azure account with the necessary permissions for the configured Foundry projects, Azure AI Search, and Log Analytics resources.
- Azure service endpoints, model deployments, and any required credentials provided by the team.
- Access to the project's GitHub repository; a GitHub token may be needed for authenticated API requests or higher rate limits.

**Do not commit `.env` files, API keys, tokens, or other secrets.** Each service uses its own local configuration.

## Setup and running locally

The complete team setup guide is [`SETUP.md`](SETUP.md). The steps below summarize the integrated workflow from the repository root. Each step shows the Linux/macOS/WSL commands first and the Windows PowerShell commands second.

### 1. Clone the repository

```bash
git clone https://github.com/yeet302/RAG-to-Riches.git
cd RAG-to-Riches
git switch main
```

### 2. Install dependencies

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r orchestrator/requirements-dev.txt

cd frontend
npm install
cd ..
```

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r orchestrator/requirements-dev.txt

cd frontend
npm install
cd ..
```

`orchestrator/requirements-dev.txt` installs the packages for all four services plus `pytest`.

### 3. Configure environment variables

Copy the examples without overwriting existing local configurations:

```bash
cp -n orchestrator/.env.example orchestrator/.env
cp -n code_agent/.env.example code_agent/.env
cp -n logs_agent/.env.example logs_agent/.env
cp -n docs_agent/.env.example docs_agent/.env
```

```powershell
foreach ($d in "orchestrator","code_agent","logs_agent","docs_agent") {
  if (-not (Test-Path "$d/.env")) { Copy-Item "$d/.env.example" "$d/.env" }
}
```

Fill in the team-provided values. In particular:

- `orchestrator/.env`: agent URLs, orchestrator mode, and Azure model settings.
- `code_agent/.env`: Foundry project endpoint, model deployment, Azure AI Search endpoint/index, `CODE_REPO`, and `CODE_REF`.
- `logs_agent/.env`: Log Analytics workspace and Logs Agent configuration.
- `docs_agent/.env`: documentation model and retrieval configuration. Add `GITHUB_TOKEN` (a read-only token) to avoid GitHub's rate limit for anonymous requests.

The Code Agent's approved repository is `yeet302/RAG-to-Riches`. For the bug-injected dataset, point `CODE_REF` to the same **indexed commit** that the team is using for its evaluation. See [`code_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/code_agent/README.md) for details on indexing and revision pinning.

### 4. Authenticate and validate configuration

```bash
az login
python orchestrator/check_setup.py --deep
```

The same two commands work in PowerShell.

Fix any reported `FAIL` results before starting the integrated application. Passing a service health check does not by itself prove that its Azure credentials or data sources are working.

### 5. Start the application

From the repository root, with dependencies installed in the interpreter used by the launcher:

```bash
python orchestrator/run_local.py
```

(The same command works in PowerShell.)

The backend is available at **http://127.0.0.1:8000**. For the frontend development server, open another terminal:

```bash
cd frontend
npm run dev
```

The frontend development interface is typically available at **http://localhost:5173**. Details about service ports and startup troubleshooting are in [`SETUP.md`](SETUP.md).

### 6. Ask a question

For example:

> Why do some GetAds requests fail with UNAVAILABLE errors in the Ad Service?

Review the answer, selected agents, execution trace, source references, and any reported errors. An answer is not automatically correct simply because the service returned an HTTP 200 response.

### 7. Run the tests

```bash
(cd orchestrator && python -m pytest -q tests)
python -m pytest -q code_agent --ignore=code_agent/accuracy_tests
python -m pytest -q docs_agent/tests
python -m pytest -q deploy/tests
```

In PowerShell, run the first line as `cd orchestrator; python -m pytest -q tests; cd ..`. The tests replace Azure and HTTP calls with stand-ins, so they run in seconds without keys.

## Deploying to Azure

The live app runs on a single Azure App Service web app (Linux, Python 3.12, B1 plan). [`deploy/azure_start.py`](deploy/azure_start.py) starts the three agents on `127.0.0.1` ports 8101–8103 and the orchestrator on the public port. The orchestrator also serves the built frontend, so it is the only public endpoint.

- **Settings.** The services share some setting names, so each service's settings are stored in App Settings with a prefix (`ORCH__`, `LOGS__`, `DOCS__`, `CODE__`). [`deploy/appsettings_from_env.py`](deploy/appsettings_from_env.py) builds them from the local `.env` files.
- **Sign-in.** The web app signs in to Azure with its managed identity, so no keys are stored for Azure services.
- **Packaging.** [`deploy/make_zip.py`](deploy/make_zip.py) packages the app without `.env` files, databases or logs.

Step-by-step instructions: [`deploy/DEPLOY_AZURE.md`](deploy/DEPLOY_AZURE.md).

## How each component works

### Orchestrator (`orchestrator/`)

`orchestrator/main.py` serves the API (`POST /api/ask/stream`, `/api/incidents`, `/api/agents/status`, `/api/accuracy`). Each question goes through these steps:

1. **Plan.** `query_analysis.py` asks an Azure model which agents to use and what task to give each one. If planning fails or times out, a keyword fallback builds the tasks from the question's own words.
2. **Gather evidence.** `orchestrator.py` runs the logs and documentation agents in parallel, then the code agent with their findings. `agents.py` sends each one an HTTP POST using the shared contract in [`agent_contracts.py`](agent_contracts.py).
3. **Write the answer.** `answer_synthesis.py` turns the evidence into the likely cause and suggested fixes.
4. **Score it.** `confidence.py` gives the answer a score from 0 to 95. The parts are: logs and code agreeing (30%), documentation relevance (10%), the agents' own context (20%), each agent's measured accuracy on the planted bugs (20%) and how well the answer is grounded in evidence (20%). High starts at 75%. When logs and code disagree, the score is capped at 74%, so the answer can't be High. The first reason shown with every score is the calculation itself.

Details: [`orchestrator/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/orchestrator/README.md) and [`orchestrator/CONFIDENCE_DEFINITION.md`](orchestrator/CONFIDENCE_DEFINITION.md).

### Logs Agent (`logs_agent/`)

The demo services send logs through OpenTelemetry to the Azure Log Analytics `OTelLogs` table. The Logs Agent lists the services that have logs, queries the relevant ones and returns error patterns and example log lines as evidence. Set `AZURE_LOG_ANALYTICS_LOOKBACK_DAYS` to change how far back it searches; the default is 7 days. Details: [`logs_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/logs_agent/README.md).

### Documentation Agent (`docs_agent/`)

The Documentation Agent collects documents from the OpenTelemetry Demo GitHub repository and the opentelemetry.io demo pages. It splits them into excerpts, ranks the excerpts by keyword match and asks an Azure model for a cited answer. Without Azure settings, it returns the ranked excerpts alone. Details: [`docs_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/docs_agent/README.md).

### Code Agent (`code_agent/`)

The Code Agent investigates the real repository source at one pinned commit (`CODE_REF`):

1. Search the code indexed in Azure AI Search.
2. Read the source files through the GitHub API.
3. Ask an Azure Foundry agent for a diagnosis.
4. Accept a citation only for lines the agent was actually shown at that commit. Unverified citations are rejected and logged with the reason.

To run an investigation on its own, or to index a new revision:

```bash
python -m code_agent.cli "Investigate GetAds UNAVAILABLE errors and cite the source lines responsible."
python -m code_agent.index_repo
```

Indexing updates the searchable source only; it does not deploy the modified OpenTelemetry application or produce runtime logs. Details: [`code_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/code_agent/README.md).

### Frontend (`frontend/`)

The frontend is a React and TypeScript app built with Vite. `src/api.ts` calls the orchestrator, and `src/types.ts` mirrors the orchestrator's response format. The main views are:

- the home page with incidents and agent status (`App.tsx`, `IncidentList.tsx`, `AgentStatus.tsx`);
- the answer page (`DiagnosisCard.tsx`, `StepList.tsx`, `EvidenceList.tsx`, `Performance.tsx`);
- Accuracy Results (`AccuracyResults.tsx`).

The design started from the team's [Figma prototype](https://www.figma.com/design/f8ofE1AEIs5cUGBBraX6j3/AI-Incident-Investigator---Customer-Interview-Prototype?node-id=0-1).

## Testing and evaluation

The team evaluates incident investigations against known bugs in its modified OpenTelemetry Demo source. Test cases record the planted behavior, a symptom-based question, the expected root cause or code fix, and the agents' or orchestrator's actual findings.

- **Round 1:** Four Ad Service scenarios were evaluated with the standalone Code Agent: generic `UNAVAILABLE` errors, targeted ad failures, high CPU use, and empty responses. All four produced correct, source-supported diagnoses in selected successful runs. Some attempts returned `no_evidence`, so these results **do not establish perfect first-attempt accuracy**.
- **Round 2:** Five additional faults were committed across Checkout, Product Catalog, Ad Service, and the frontend currency API.
- **Cart bug (C-CART):** the frontend's cart API drops every item when the cart page loads, although adding to the cart succeeds. This is the scenario used in the final demo.
- **Final result:** across these 10 planted bugs, Copilot gave the correct root cause and fix for **9 of 10**. The Accuracy Results sheet below records each case, including the one it missed.
- **Automated tests:** 409 orchestrator tests, 58 Code Agent tests, 74 Documentation Agent tests (7 more need `ORCHESTRATOR_ROOT` and are skipped) and 6 deployment tests, all passing in December 2026. These tests use stand-ins for Azure, so they check the software's behaviour, not live accuracy.

**Shared accuracy results:** [Incident Copilot Accuracy Results (Google Sheets)](https://docs.google.com/spreadsheets/d/1xh9ISOvCvEJxssYZx1dvHBlHR4EbAQ07Mi0Bzk18rVc/edit)

**Bug-injected application:** [`opentelemetry-demo` branch](https://github.com/yeet302/RAG-to-Riches/tree/opentelemetry-demo)

When reviewing accuracy, compare the orchestrator's proposed **code-level fix** to the expected fix. Mark unanswered or incorrect cases separately and describe what evidence or reasoning was missing. Do not record a fix as working until it has actually been applied and verified.

## What works

- **End to end, locally and on Azure.** All four services run together on one Azure web app with the frontend, and the agent-status pill shows each one as ready.
- **Correct diagnoses on planted bugs.** Copilot found the root cause and fix for 9 of 10 planted bugs, with logs, code and documentation evidence that can be opened from the answer.
- **Verified code evidence.** The Code Agent cites only source lines it was shown at the pinned commit, and logs any citation it rejects with the reason.
- **Explained confidence.** Every answer has a confidence score that shows its calculation, and it is held below High when the logs and code don't agree.
- **Graceful failure.** If planning times out, a keyword fallback still gives each agent a specific task. A failed or slow agent is named in the answer instead of silently dropped.
- **A full review loop.** Suggested fixes are worked through one at a time, every answer is saved, and reviewers can record the result on the Accuracy Results page.
- **Setup checks.** `check_setup.py` flags missing settings, conflict markers and sign-in problems without printing secrets.

## What does not work consistently / known limitations

- **Answers vary between runs.** The same question can get a different plan or different evidence each time. Some runs return `no_evidence` from an agent even though the cause can be found.
- **Slow questions can time out.** A full investigation takes 1–3 minutes. The orchestrator stops waiting for an agent at its time limit (code agent 90 s on Azure), and Azure ends any web request after about 230 seconds.
- **Logs age out.** The Logs Agent only searches back a fixed number of days (7 by default, 30 on the live app). Planted errors older than that are invisible, so the scenario must be re-run in the demo app before testing.
- **Live settings are invisible to the agents.** The agents read code, logs and docs, not the live feature-flag values, so they can blame code that is switched off.
- **The Documentation Agent's search is limited.** It ranks by keyword match and stops after a fixed number of pages and seconds, so it can miss relevant pages. Without `GITHUB_TOKEN` it can hit GitHub's rate limit.
- **Index freshness.** New GitHub commits must be indexed before Azure AI Search returns them. A wrong `CODE_REF` searches the wrong revision.
- **Slow start on Azure.** On the B1 plan, a restart or deployment takes several minutes before the site responds.
- **Fixes are not applied automatically.** A suggested change must be reviewed and tested before it is marked as working.
- **Setup takes access.** A clean checkout needs four `.env` files and Azure roles on the team's resources. A passing unit test or health check does not prove a live investigation will succeed.

## Future work

1. **Improve first-attempt citation reliability** so correct diagnoses consistently include complete and valid GitHub evidence.
2. **Automate incremental index updates** after changes to the evaluated GitHub branch, while pinning all evidence to the same commit.
3. **Expand cross-service evaluation** with repeated trials, root-cause and fix-level scoring, and analysis of agent disagreements.
4. **Improve observability of agent failures** by tracking authentication errors, retrieval gaps, timeouts, and investigation latency across the pipeline.
5. **Strengthen end-to-end integration tests** against running services and compare proposed fixes with verified post-fix behavior.
6. **Simplify developer setup** through validated configuration templates and clearer local startup diagnostics.
7. **Run investigations as background jobs** so long investigations finish instead of hitting web-request time limits, and show partial results as each agent returns.
8. **Give the agents live configuration**, such as feature-flag values, so they don't blame code that is switched off.

## Documentation and design resources

| Resource | Location |
| --- | --- |
| Full local setup | [`SETUP.md`](SETUP.md) |
| Orchestrator guide | [`orchestrator/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/orchestrator/README.md) |
| Orchestrator integration | [`orchestrator/INTEGRATION.md`](orchestrator/INTEGRATION.md) |
| Code Agent guide | [`code_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/code_agent/README.md) |
| Logs Agent guide | [`logs_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/logs_agent/README.md) |
| Docs Agent guide | [`docs_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/docs_agent/README.md) |
| Frontend guide | [`frontend/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/frontend/README.md) |
| Accuracy results maintained outside Git | [Shared Google Sheet](https://docs.google.com/spreadsheets/d/1xh9ISOvCvEJxssYZx1dvHBlHR4EbAQ07Mi0Bzk18rVc/edit) |
| Azure deployment | [`deploy/DEPLOY_AZURE.md`](deploy/DEPLOY_AZURE.md) |
| Confidence score definition | [`orchestrator/CONFIDENCE_DEFINITION.md`](orchestrator/CONFIDENCE_DEFINITION.md) |
| Figma prototype | [AI Incident Investigator – Customer Interview Prototype](https://www.figma.com/design/f8ofE1AEIs5cUGBBraX6j3/AI-Incident-Investigator---Customer-Interview-Prototype?node-id=0-1) |

## Project status

RAG-to-Riches is a **capstone prototype** designed to demonstrate multi-agent, evidence-grounded incident investigation and measurable accuracy testing. Its outputs are debugging assistance, not automatic proof of root cause or a production-ready remediation system.
