[CmdletBinding()]
param(
    [switch]$Console
)

$ErrorActionPreference = "Stop"
$projectRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$python = Join-Path $projectRoot ".venv\Scripts\python.exe"
$pythonw = Join-Path $projectRoot ".venv\Scripts\pythonw.exe"
$app = Join-Path $projectRoot "app.pyw"
if (-not (Test-Path $python)) {
    throw "FileBot is not set up yet. Run .\scripts\setup.ps1 first."
}

if ($Console) {
    & $python $app
    exit $LASTEXITCODE
}

if (-not (Test-Path $pythonw)) {
    throw "pythonw.exe was not found in the FileBot virtual environment."
}

# A second copy would compete for the database and the hotkey. The app's instance guard also checks this.
$running = Get-CimInstance Win32_Process -Filter "Name = 'pythonw.exe'" -ErrorAction SilentlyContinue |
    Where-Object { $_.CommandLine -like "*app.pyw*" }
if ($running) {
    Write-Host "FileBot is already running. Use the configured hotkey or the tray icon."
    exit 0
}
$quotedApp = '"' + $app + '"'
Start-Process -FilePath $pythonw -ArgumentList $quotedApp -WorkingDirectory $projectRoot -WindowStyle Hidden
Write-Host "FileBot is starting in the desktop session. Use the configured global hotkey to open it."
