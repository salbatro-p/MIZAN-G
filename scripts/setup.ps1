param([string]$Python = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
if (-not $Python) {
    $bundledPython = Join-Path $env:USERPROFILE '.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe'
    if (Test-Path -LiteralPath $bundledPython) { $Python = $bundledPython }
    elseif (Get-Command python -ErrorAction SilentlyContinue) { $Python = (Get-Command python).Source }
    else { throw 'Python 3.12+ is required. Run setup.ps1 -Python C:\path\to\python.exe' }
}
& $Python -c "import sys; assert sys.version_info >= (3,12), 'Python 3.12+ required'"
if ($LASTEXITCODE) { throw 'Python version check failed' }
if (-not (Test-Path -LiteralPath '.venv\Scripts\python.exe')) { & $Python -m venv .venv }
& '.\.venv\Scripts\python.exe' -m pip install --no-cache-dir --disable-pip-version-check -r requirements.lock
if ($LASTEXITCODE) { throw 'Python dependency installation failed' }
& '.\.venv\Scripts\python.exe' -m pip install --no-cache-dir --disable-pip-version-check --no-deps --no-build-isolation -e .
if ($LASTEXITCODE) { throw 'MIZAN installation failed' }
Push-Location -LiteralPath web
try {
    npm ci --cache .npm-cache --no-audit --no-fund --ignore-scripts
    if ($LASTEXITCODE) { throw 'Frontend dependency installation failed' }
    npm run build
    if ($LASTEXITCODE) { throw 'Frontend build failed' }
} finally { Pop-Location }
Write-Output 'Ready. Run: .\scripts\start.ps1'
