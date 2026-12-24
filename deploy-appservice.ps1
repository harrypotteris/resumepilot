param(
    [Parameter(Mandatory = $true)][string]$AppName,
    [string]$Location = "eastasia",
    [string]$Group = "resumepilot-web-rg"
)
$Plan = "resumepilot-plan"

function Check { if ($LASTEXITCODE -ne 0) { throw "Step failed. See the error above." } }
function Step($t) { Write-Host "== $t" -ForegroundColor Cyan }
function Read-DotEnv($name) {
    $line = Get-Content backend\.env | Where-Object { $_ -match "^\s*$name\s*=" } | Select-Object -First 1
    if (-not $line) { throw "$name not found in backend\.env" }
    return ($line -split "=", 2)[1].Trim().Trim('"').Trim("'")
}

foreach ($f in "backend\main.py", "backend\rag.py", "backend\requirements.txt", "backend\resume.txt", "backend\.env") {
    if (-not (Test-Path $f)) { throw "$f is missing" }
}
$NvidiaKey = Read-DotEnv "NVIDIA_API_KEY"
$NvidiaModel = Read-DotEnv "NVIDIA_MODEL"

Step "1/6 Registering App Service (few minutes)"
az provider register --namespace Microsoft.Web --wait; Check
Step "2/6 Resource group"
az group create --name $Group --location $Location --output none; Check
Step "3/6 Plan"
az appservice plan create --name $Plan --resource-group $Group --location $Location --sku B1 --is-linux --output none; Check

Step "4/6 Web app"
$Existing = az webapp list --resource-group $Group --query "[?name=='$AppName'].name" -o tsv; Check
if (-not $Existing) {
    az webapp create --name $AppName --resource-group $Group --plan $Plan --runtime "PYTHON:3.12" --output none; Check
}

Step "5/6 Settings"
$AppKey = az webapp config appsettings list --name $AppName --resource-group $Group --query "[?name=='APP_KEY'].value" -o tsv; Check
if (-not $AppKey) { $AppKey = [guid]::NewGuid().ToString("N") }
az webapp config appsettings set --name $AppName --resource-group $Group --output none --settings "NVIDIA_API_KEY=$NvidiaKey" "NVIDIA_MODEL=$NvidiaModel" "APP_KEY=$AppKey" "REQUIRE_KEY=1" "SCM_DO_BUILD_DURING_DEPLOYMENT=true" "FASTEMBED_CACHE_PATH=/home/.cache" "WEBSITES_CONTAINER_START_TIME_LIMIT=600"; Check
az webapp config set --name $AppName --resource-group $Group --output none --startup-file "python rag.py build; python -m uvicorn main:app --host 0.0.0.0 --port 8000"; Check

Step "6/6 Uploading (longest step)"
$Zip = "$env:TEMP\resumepilot-app.zip"
Compress-Archive -Path backend\main.py, backend\rag.py, backend\requirements.txt, backend\resume.txt -DestinationPath $Zip -Force
az webapp deploy --name $AppName --resource-group $Group --src-path $Zip --type zip; Check

$m = Get-Content manifest.json -Raw
if ($m -notmatch "azurewebsites") {
    $m = $m.Replace('"http://localhost:8000/*"', '"http://localhost:8000/*", "https://*.azurewebsites.net/*"')
    [IO.File]::WriteAllText((Resolve-Path manifest.json).Path, $m)
}

$HostName = az webapp show --name $AppName --resource-group $Group --query defaultHostName -o tsv; Check
Write-Host "Backend URL: https://$HostName"
Write-Host "API key: $AppKey"
