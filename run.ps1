param([int]$Port = 8000)
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
$localPython = Join-Path $PSScriptRoot '.venv/Scripts/python.exe'
$sharedPython = Join-Path (Split-Path $PSScriptRoot) '.venv/Scripts/python.exe'
$corePython = Join-Path (Split-Path (Split-Path $PSScriptRoot)) 'ai_core_project/.venv/Scripts/python.exe'
$runtime = if (Test-Path $localPython) { $localPython } elseif (Test-Path $sharedPython) { $sharedPython } elseif (Test-Path $corePython) { $corePython } else { 'python' }
$env:PYTHONIOENCODING = 'utf-8'
& $runtime -B -m uvicorn app.main:app --host 127.0.0.1 --port $Port
