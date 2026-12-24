# Deploy the ResumePilot backend to Azure Container Apps.
# Needs: Docker Desktop (running), Azure CLI, and `az login`.
# Run from the project root:  .\deploy.ps1 -AcrName resumepilotcg123
param(
    [Parameter(Mandatory = $true)][string]$AcrName,   # globally unique, lowercase letters and digits
    [string]$Location = "centralindia",
    [string]$Group = "resumepilot-rg"
)
$ErrorActionPreference = "Stop"
$App = "resumepilot-api"
$Env = "resumepilot-env"

function Check { if ($LASTEXITCODE -ne 0) { throw "Step failed. See the error above." } }

function Read-DotEnv($name) {
    $line = Get-Content backend\.env | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { throw "$name not found in backend\.env" }
    return ($line -split "=", 2)[1].Trim().Trim('"').Trim("'")
}

if (-not (Test-Path backend\resume.txt)) { throw "backend\resume.txt is missing" }
$NvidiaKey = Read-DotEnv "NVIDIA_API_KEY"
$NvidiaModel = Read-DotEnv "NVIDIA_MODEL"

az extension add --name containerapp --upgrade --yes; Check
foreach ($p in "Microsoft.App", "Microsoft.OperationalInsights", "Microsoft.ContainerRegistry") {
    az provider register --namespace $p --wait; Check
}

az group create --name $Group --location $Location --output none; Check
az acr create --resource-group $Group --name $AcrName --sku Basic --admin-enabled true --output none; Check

# Built locally because ACR Tasks (az acr build) is blocked on student/free-credit subscriptions
$Server = az acr show --name $AcrName --query loginServer -o tsv; Check
$Image = "$Server/resumepilot:$(Get-Date -Format yyyyMMddHHmmss)"
az acr login --name $AcrName; Check
docker build --platform linux/amd64 -t $Image backend; Check
docker push $Image; Check

$Existing = az containerapp list --resource-group $Group --query "[?name=='$App'].name" -o tsv; Check
if ($Existing) {
    az containerapp update --name $App --resource-group $Group --image $Image --output none; Check
} else {
    $AppKey = [guid]::NewGuid().ToString("N")
    $User = az acr credential show --name $AcrName --query username -o tsv; Check
    $Pass = az acr credential show --name $AcrName --query "passwords[0].value" -o tsv; Check
    az containerapp env create --name $Env --resource-group $Group --location $Location --output none; Check
    az containerapp create --name $App --resource-group $Group --environment $Env `
        --image $Image --target-port 8000 --ingress external `
        --registry-server $Server --registry-username $User --registry-password $Pass `
        --cpu 0.5 --memory 1.0Gi --min-replicas 0 --max-replicas 1 `
        --secrets "nvidia-key=$NvidiaKey" "app-key=$AppKey" `
        --env-vars "NVIDIA_API_KEY=secretref:nvidia-key" "APP_KEY=secretref:app-key" "NVIDIA_MODEL=$NvidiaModel" `
        --output none; Check
    Write-Host "API key (save this): $AppKey"
}

$Fqdn = az containerapp show --name $App --resource-group $Group --query properties.configuration.ingress.fqdn -o tsv; Check
Write-Host "Backend URL: https://$Fqdn"
