# Deploy Beagle to Azure Container Apps. Run from the repo root, signed in with `az login`:
#
#   $env:LLM_API_KEY = "<Foundry key>"; $env:APP_PASSWORD = "<reviewer password>"
#   .\scripts\deploy.ps1
#
# Safe to run again: it reuses what exists and ships the current commit as a new image.
param(
    [string]$Location = "eastus2",
    [string]$Group = "beagle-rg",
    [string]$Registry = "beagleacr4092",
    [string]$App = "beagle",
    [string]$LlmUrl = "https://beagle-resource.services.ai.azure.com/openai/v1/",
    [string]$LlmModel = "gpt-5-mini"
)

function Invoke-Az {
    # PowerShell doesn't stop when a native program fails, so check each az call. The message names only the
    # command, never its arguments, because some carry secrets.
    & az @args
    if ($LASTEXITCODE -ne 0) { throw "az $($args[0]) $($args[1]) failed. Nothing after this step ran." }
}

function Test-AzExists {
    & az @args --output none 2>$null
    return $LASTEXITCODE -eq 0
}

if (-not $env:LLM_API_KEY -or -not $env:APP_PASSWORD) {
    throw "Set `$env:LLM_API_KEY and `$env:APP_PASSWORD first (the app refuses to start with a key but no password)."
}
if (git status --porcelain) {
    throw "Commit your changes first: the image is built from this folder, and its tag is the commit ID."
}
$tag = git rev-parse --short HEAD
$image = "$Registry.azurecr.io/beagle:$tag"
$settings = @("LLM_URL=$LlmUrl", "LLM_MODEL=$LlmModel", "LLM_REASONING_EFFORT=low",
              "LLM_API_KEY=secretref:llm-api-key", "APP_PASSWORD=secretref:app-password")
$secrets = @("llm-api-key=$env:LLM_API_KEY", "app-password=$env:APP_PASSWORD")

Write-Host "1/5 Resource group $Group ($Location)"
Invoke-Az group create --name $Group --location $Location --output none

Write-Host "2/5 Container registry $Registry"
if (-not (Test-AzExists acr show --name $Registry --resource-group $Group)) {
    Invoke-Az acr create --name $Registry --resource-group $Group --sku Basic --output none
}

Write-Host "3/5 Building image $image in Azure (only the source is uploaded)"
Invoke-Az acr build --registry $Registry --image "beagle:$tag" .

Write-Host "4/5 Container Apps environment $App-env"
if (-not (Test-AzExists containerapp env show --name "$App-env" --resource-group $Group)) {
    Invoke-Az containerapp env create --name "$App-env" --resource-group $Group --location $Location --output none
}

# One replica at most: approvals and live steps are held in the process's memory.
if (-not (Test-AzExists containerapp show --name $App --resource-group $Group)) {
    Write-Host "5/5 Creating app $App (pulls the image with its own identity, no registry password)"
    Invoke-Az containerapp create --name $App --resource-group $Group --environment "$App-env" --image $image `
        --registry-server "$Registry.azurecr.io" --registry-identity system `
        --ingress external --target-port 7860 --min-replicas 0 --max-replicas 1 `
        --secrets @secrets --env-vars @settings --output none
} else {
    Write-Host "5/5 Updating app $App to $image"
    Invoke-Az containerapp secret set --name $App --resource-group $Group --secrets @secrets --output none
    Invoke-Az containerapp update --name $App --resource-group $Group --image $image `
        --min-replicas 0 --max-replicas 1 --set-env-vars @settings --output none
}

$fqdn = az containerapp show --name $App --resource-group $Group --query properties.configuration.ingress.fqdn --output tsv
Write-Host "`nBeagle is live: https://$fqdn  (user: reviewer, password: the one you set)"
