# RAG-to-Riches — Incident Copilot

**University of Wisconsin–Madison | CS 620 Capstone Project**

**Repository:** https://github.com/yeet302/RAG-to-Riches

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

## Prerequisites

- Git and a supported Python environment (Python 3.11+ is recommended for the Code Agent).
- Node.js and npm for the frontend.
- Azure CLI and an Azure account with the necessary permissions for the configured Foundry projects, Azure AI Search, and Log Analytics resources.
- Azure service endpoints, model deployments, and any required credentials provided by the team.
- Access to the project's GitHub repository; a GitHub token may be needed for authenticated API requests or higher rate limits.

**Do not commit `.env` files, API keys, tokens, or other secrets.** Each service uses its own local configuration.

## Setup and running locally

The complete team setup guide is [`SETUP.md`](SETUP.md). The steps below summarize the integrated workflow on WSL/Linux, from the repository root.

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

If your team uses a separate virtual environment for the orchestrator, install the requirements into that environment instead and use its Python executable for the commands below.

### 3. Configure environment variables

Copy the examples without overwriting existing local configurations:

```bash
cp -n orchestrator/.env.example orchestrator/.env
cp -n code_agent/.env.example code_agent/.env
cp -n logs_agent/.env.example logs_agent/.env
cp -n docs_agent/.env.example docs_agent/.env
```

Fill in the team-provided values. In particular:

- `orchestrator/.env`: agent URLs, orchestrator mode, and Azure model settings.
- `code_agent/.env`: Foundry project endpoint, model deployment, Azure AI Search endpoint/index, `CODE_REPO`, and `CODE_REF`.
- `logs_agent/.env`: Log Analytics workspace and Logs Agent configuration.
- `docs_agent/.env`: documentation model and retrieval configuration.

The Code Agent's approved repository is `yeet302/RAG-to-Riches`. For the bug-injected dataset, point `CODE_REF` to the same **indexed commit** that the team is using for its evaluation. See [`code_agent/README.md`](https://github.com/yeet302/RAG-to-Riches/blob/main/code_agent/README.md) for details on indexing and revision pinning.

### 4. Authenticate and validate configuration

```bash
az login
python orchestrator/check_setup.py --deep
```

Fix any reported `FAIL` results before starting the integrated application. Passing a service health check does not by itself prove that its Azure credentials or data sources are working.

### 5. Start the application

From the repository root, with dependencies installed in the interpreter used by the launcher:

```bash
python orchestrator/run_local.py
```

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

## Code Agent: implementation and testing

The Code Agent is responsible for inspecting the **real repository source**, rather than generating a diagnosis from the question alone.

Its workflow is:

1. Resolve the configured repository revision to a specific Git commit.
2. Retrieve relevant indexed code snippets from Azure AI Search.
3. Use the GitHub API to read actual source files and line ranges.
4. Use an Azure Foundry model to generate an investigation summary and hypotheses.
5. Validate citations against the file, commit, and line ranges retrieved through GitHub.
6. Return a structured `AgentFinding` for the orchestrator, including evidence, confidence, latency, and explicit failure status when evidence is unavailable.

Relevant files include `code_agent/agent.py`, `code_agent/retrieval.py`, `code_agent/index_repo.py`, `code_agent/service.py`, and `code_agent/contracts.py`.

A standalone investigation can be run from the repository root after configuring the Code Agent:

```bash
python -m code_agent.cli "Investigate GetAds UNAVAILABLE errors and cite the source lines responsible."
```

To index a new source revision:

```bash
python -m code_agent.index_repo
```

**Important:** Indexing updates searchable source content; it does not deploy the modified OpenTelemetry application or produce runtime logs. The relevant services must run the same bug-injected code for logs-based evaluation.

## Testing and evaluation

The team evaluates incident investigations against known bugs in its modified OpenTelemetry Demo source. Test cases record the planted behavior, a symptom-based question, the expected root cause or code fix, and the agents' or orchestrator's actual findings.

- **Round 1:** Four Ad Service scenarios were evaluated with the standalone Code Agent: generic `UNAVAILABLE` errors, targeted ad failures, high CPU use, and empty responses. All four produced correct, source-supported diagnoses in selected successful runs. Some attempts returned `no_evidence`, so these results **do not establish perfect first-attempt accuracy**.
- **Round 2:** Five additional faults were committed across Checkout, Product Catalog, Ad Service, and the frontend currency API. These provide a broader set of cases for multi-service orchestrator testing. A pushed source commit alone does **not** establish that all five cases were reproduced at runtime or correctly diagnosed by the full orchestrator.
- **Automated tests:** The repository includes agent and orchestrator test suites. Mocked or fixture-based tests validate software behavior but must not be reported as successful live Azure investigations.

**Shared accuracy results:** [Incident Copilot Accuracy Results (Google Sheets)](https://docs.google.com/spreadsheets/d/1xh9ISOvCvEJxssYZx1dvHBlHR4EbAQ07Mi0Bzk18rVc/edit)

**Bug-injected application:** [`opentelemetry-demo` branch](https://github.com/yeet302/RAG-to-Riches/tree/opentelemetry-demo)

When reviewing accuracy, compare the orchestrator's proposed **code-level fix** to the expected fix. Mark unanswered or incorrect cases separately and describe what evidence or reasoning was missing. Do not record a fix as working until it has actually been applied and verified.

## What works

- The repository contains a frontend, orchestrator, and three specialist agent implementations with defined service interfaces.
- The Code Agent can investigate indexed source and return GitHub citations verified against retrieved source lines; successful live examples have been recorded.
- The orchestrator includes source-aware routing, an execution trace, confidence information, and structured failure reporting.
- Known bugs and expected fixes provide a reproducible basis for accuracy evaluation.
- The repository includes automated tests and setup checks for local development and integration.

These are implemented or demonstrated capabilities, **not a claim that every integrated live configuration is fully working**.

## What does not work consistently / known limitations

- **External dependencies:** Live investigations require configured Azure services, permissions, and network access. Missing credentials or inaccessible agents prevent complete results.
- **Evidence reliability:** The Code Agent can identify a plausible cause without producing an acceptable, verified citation; these runs may be reported as `no_evidence`.
- **Index freshness:** New GitHub commits must be indexed before Azure AI Search can retrieve those updated snippets. Incorrect `CODE_REF` settings can cause searches against the wrong revision.
- **Limited evaluation coverage:** Four successful standalone Code Agent cases do not establish general accuracy across other services or the combined orchestrator. Round 2 requires review of actual orchestrator responses.
- **Suggested fixes are not applied automatically:** A recommended change must be independently reviewed and tested before it can be marked successful.
- **Environment-specific startup:** A clean checkout still needs separately configured `.env` files and the required Azure roles. A passing unit test or HTTP health check does not prove a live end-to-end investigation succeeds.

## Future work

1. **Improve first-attempt citation reliability** so correct diagnoses consistently include complete and valid GitHub evidence.
2. **Automate incremental index updates** after changes to the evaluated GitHub branch, while pinning all evidence to the same commit.
3. **Expand cross-service evaluation** with repeated trials, root-cause and fix-level scoring, and analysis of agent disagreements.
4. **Improve observability of agent failures** by tracking authentication errors, retrieval gaps, timeouts, and investigation latency across the pipeline.
5. **Strengthen end-to-end integration tests** against running services and compare proposed fixes with verified post-fix behavior.
6. **Simplify developer setup** through validated configuration templates and clearer local startup diagnostics.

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
| Figma design files | Add the team's Figma link here **if** design files were used; otherwise indicate "Not applicable" after confirming with the frontend team. |

If additional project documentation is maintained outside GitHub, link the final, accessible version here rather than copying private credentials or temporary drafts into the repository.

## Project status

RAG-to-Riches is a **capstone prototype** designed to demonstrate multi-agent, evidence-grounded incident investigation and measurable accuracy testing. Its outputs are debugging assistance, not automatic proof of root cause or a production-ready remediation system.
