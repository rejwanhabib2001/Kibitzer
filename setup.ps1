# One-time setup for running from source: Python packages + Stockfish engine.
# Easiest: double-click install.bat.  Or:  powershell -ExecutionPolicy Bypass -File setup.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

Write-Host "Installing Python packages..."
python -m pip install -r requirements.txt

$existing = Get-ChildItem -Path "engine" -Recurse -Filter "stockfish*.exe" -ErrorAction SilentlyContinue
if ($existing) {
    Write-Host "Stockfish already present: $($existing[0].FullName)"
} else {
    Write-Host "Downloading Stockfish (official release, about 100 MB)..."
    $zip = Join-Path $env:TEMP "stockfish-windows.zip"
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest -UseBasicParsing -OutFile $zip `
        -Uri "https://github.com/official-stockfish/Stockfish/releases/latest/download/stockfish-windows-x86-64-universal.zip"
    Expand-Archive -Path $zip -DestinationPath "engine" -Force
    Remove-Item $zip
    Write-Host "Stockfish installed in .\engine"
}
Write-Host "Done. Start Kibitzer with start.bat"
