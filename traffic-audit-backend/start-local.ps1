param(
    [string]$PythonPath = "",
    [string]$VirtualEnvPath = "",
    [switch]$Install
)
$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
$env:PYTHONUTF8 = '1'
if (-not $VirtualEnvPath) { $VirtualEnvPath = Join-Path $PSScriptRoot '.venv' }
$venvPython = Join-Path $VirtualEnvPath 'Scripts\python.exe'
if (-not (Test-Path -LiteralPath $venvPython)) {
    if (-not $PythonPath) {
        $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
        if ($pythonCommand) { $PythonPath = $pythonCommand.Source }
    }
    if (-not $PythonPath) {
        $bundled = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
        if (Test-Path -LiteralPath $bundled) { $PythonPath = $bundled }
    }
    if (-not $PythonPath) { throw 'Python 3.12+ is required. Supply -PythonPath with its full path.' }
    & $PythonPath -m venv $VirtualEnvPath
    if ($LASTEXITCODE -ne 0) { throw 'Failed to create virtual environment.' }
    $Install = $true
}
if ($Install) {
    & $venvPython -m pip install -r requirements.lock
    if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
}
& $venvPython -m audit_backend.manage init-db
if ($LASTEXITCODE -ne 0) { throw 'Database initialization failed.' }
Write-Host 'API docs: http://127.0.0.1:8000/docs'
Write-Host 'Default development login: admin / local-dev-only (unless configured otherwise).'
& $venvPython -m uvicorn audit_backend.main:app_factory --factory --host 127.0.0.1 --port 8000
