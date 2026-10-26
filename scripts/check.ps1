$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $projectRoot
$checkTemp = Join-Path $projectRoot ('work\checks-' + [guid]::NewGuid().ToString('N'))
& '.\.venv\Scripts\python.exe' -m pytest -q -p no:cacheprovider --basetemp $checkTemp
if ($LASTEXITCODE) { throw 'Python checks failed' }
& node scripts/lab-state-check.mjs
if ($LASTEXITCODE) { throw 'Lab state, API, or shared configuration checks failed' }
Push-Location -LiteralPath web
try { npm run build; if ($LASTEXITCODE) { throw 'Lab build failed' } }
finally { Pop-Location }
