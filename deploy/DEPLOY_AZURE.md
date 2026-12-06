# Deploy Incident Copilot to Azure App Service

This follows the App Service walkthrough from the Nov 17 sync (Azure CLI, a resource group, a B1 Linux
App Service plan, one web app, zip deploy), adapted to this project.

**How it runs on Azure.** One web app runs all four services. `deploy/azure_start.py` (the startup
command) starts the logs, docs and code agents on `127.0.0.1` inside the app and the orchestrator on the
public port. The orchestrator also serves the built website. Only the website and its API are reachable
from the internet. The agents sign in to Azure with the web app's **managed identity** instead of
`az login`, and every service reads its settings from **App Settings** instead of `.env` files.

Commands are PowerShell 7, run from the repository root.

## 0. Before you start

- Azure CLI (`winget install Microsoft.AzureCLI`), Node (for the website build), and the project running
  locally with all four `.env` files (see SETUP.md). Deploy only what works locally.
- Access to an Azure subscription where you can create a resource group.
- The owners of the Foundry project(s), the Search service and the Log Analytics workspace must be able
  to give the web app access in step 5.

## 1. Sign in and choose the subscription

```powershell
az login                       # pick the subscription number when asked
az account show --query "{name:name, tenant:tenantId}" -o table
```

## 2. Variables

```powershell
$RG   = "rg-incident-copilot"
$LOC  = "eastus"                         # az account list-locations -o table
$PLAN = "asp-incident-copilot"
$APP  = "incident-copilot-team2"         # must be unique; becomes https://$APP.azurewebsites.net
```

## 3. Create the resource group, plan and web app

```powershell
az group create -n $RG -l $LOC
az appservice plan create -g $RG -n $PLAN --is-linux --sku B1
az webapp create -g $RG -p $PLAN -n $APP --runtime "PYTHON:3.12"      # az webapp list-runtimes --os linux
az webapp config set -g $RG -n $APP --startup-file "python deploy/azure_start.py" --always-on true
az webapp update -g $RG -n $APP --https-only true
```

B1 is the smallest plan that runs this app. The free F1 plan is too small for four services.

## 4. App Settings (your `.env` values, per service)

```powershell
.\.venv\Scripts\python.exe deploy\appsettings_from_env.py
az webapp config appsettings set -g $RG -n $APP --settings "@deploy/out/appsettings.json" -o none
Remove-Item deploy\out\appsettings.json             # it contains your keys
```

The script reads `orchestrator/.env`, `logs_agent/.env`, `docs_agent/.env` and `code_agent/.env` and
prefixes each setting (`ORCH__`, `LOGS__`, `DOCS__`, `CODE__`) so that services using the same setting
name (for example `AZURE_AI_ENDPOINT`) keep their own values. It prints the names it set (never the
values) and warns about anything that only works on your computer, such as `LOG_CONNECTOR=local`.

Then check these on Azure:

- Use `ORCH__AZURE_AI_AUTH_MODE=entra` (and `DOCS__AZURE_AI_AUTH_MODE=entra` if you can) so the
  managed identity is used instead of keys.
- Add `GITHUB_TOKEN` (a read-only token) for the docs and code agents: unauthenticated GitHub requests
  are limited to 60 an hour, shared with everyone on the same Azure outbound address.
  `az webapp config appsettings set -g $RG -n $APP --settings DOCS__GITHUB_TOKEN=<token> CODE__GITHUB_TOKEN=<token>`
- To change one setting later, use the same command, or the portal: web app → Settings → Environment
  variables. Saving restarts the app.

## 5. Give the web app access to the Azure resources

```powershell
$PRINCIPAL = az webapp identity assign -g $RG -n $APP --query principalId -o tsv
```

Then the owner of each resource assigns a role to that identity (portal: the resource → Access control
(IAM) → Add role assignment → Members: Managed identity → the web app), or with the CLI:

```powershell
$SCOPE = az resource list --name "<resource name>" --query "[0].id" -o tsv
az role assignment create --assignee-object-id $PRINCIPAL --assignee-principal-type ServicePrincipal --role "<role>" --scope $SCOPE
```

| Used by | Role | On |
|---|---|---|
| Orchestrator planning and answers (`ORCH__AZURE_AI_ENDPOINT`, entra) | Cognitive Services OpenAI User | That Azure OpenAI / Foundry resource |
| Docs agent model, only with `DOCS__AZURE_AI_AUTH_MODE=entra` | Cognitive Services OpenAI User | That resource |
| Logs and code agents (Foundry agents) | Foundry User (formerly "Azure AI User") | The Foundry resource of each `FOUNDRY_PROJECT_ENDPOINT` |
| Logs agent, home-page incident status | Log Analytics Reader | The Log Analytics workspace |
| Code agent search | Search Index Data Reader | The Azure AI Search service |

New role assignments can take several minutes to apply.

## 6. Build, package and deploy

```powershell
cd frontend; npm.cmd run build; cd ..
.\.venv\Scripts\python.exe deploy\make_zip.py              # deploy/out/app.zip, no .env files
az webapp deploy -g $RG -n $APP --src-path deploy/out/app.zip --type zip
```

Azure installs the Python packages from `requirements.txt` during the deployment
(`SCM_DO_BUILD_DURING_DEPLOYMENT=true`, set in step 4). The first deployment takes a few minutes.

## 7. Check it

```powershell
az webapp log config -g $RG -n $APP --docker-container-logging filesystem
az webapp log tail -g $RG -n $APP          # lines start with [orchestrator], [logs], [docs], [code]
az webapp browse -g $RG -n $APP
```

The header should show **3/3 agents ready**. Ask B-01 and check that each agent returns evidence. If an
agent reports 401/403 or "not authorized", it is missing a role from step 5. The accuracy results
database is kept at `/home/data/accuracy.sqlite3`, which survives restarts and redeployments.

## 8. Require Microsoft Entra sign-in

The site is public until you add sign-in. Portal: web app → Settings → **Authentication** → Add identity
provider → **Microsoft** → Create new app registration → Supported account types: **Current tenant -
single tenant** → Restrict access: **Require authentication** → Unauthenticated requests: **HTTP 302
redirect** → Add. Only accounts in your tenant can then open the site. Teammates outside the tenant need
to be invited as guests. (Xander said he would share a notebook for this step.)

## Redeploy after changes

Pull main, then repeat step 6. Settings and roles stay in place.

## Cost

- **The B1 plan is billed every hour it exists, even while the app is stopped.** Stopping the app
  (`az webapp stop -g $RG -n $APP`) stops the AI and Azure query costs, because no questions are asked.
- To stop the plan's cost, delete the plan (`az appservice plan delete -g $RG -n $PLAN`), or delete
  everything (`az group delete -n $RG`). Recreating it later is steps 3 to 6.

## Troubleshooting

| Symptom | Check |
|---|---|
| Site shows "Application Error" | `az webapp log tail`; a service that exits stops the app so Azure restarts it, and the last lines say which one and why. |
| `ModuleNotFoundError` in the log | `SCM_DO_BUILD_DURING_DEPLOYMENT=true` is missing; set it and deploy again. |
| Blank page | The zip was built before `npm run build`; rebuild and redeploy. |
| An agent shows Needs attention | Its settings (prefix!) or its role assignment from step 5. |
| Answers time out after about 4 minutes | Azure's front end closes requests after 230 seconds; keep the agent time limits below that. |
