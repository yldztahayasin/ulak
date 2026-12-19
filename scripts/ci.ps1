# Haberci local CI: the same checks as .github/workflows/ci.yml, against the running compose stack.
#   powershell -ExecutionPolicy Bypass -File scripts\ci.ps1            # lint + unit/integration + frontend + e2e + perf
#   powershell -ExecutionPolicy Bypass -File scripts\ci.ps1 -Audit     # + pip-audit / npm audit (contacts PyPI/OSV/npm)
#   powershell -ExecutionPolicy Bypass -File scripts\ci.ps1 -SkipE2E   # no running stack needed
param([switch]$Audit, [switch]$SkipE2E)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$results = [ordered]@{}

function Invoke-Step([string]$name, [string]$dir, [scriptblock]$block) {
    Write-Host "`n=== $name ===" -ForegroundColor Cyan
    Push-Location (Join-Path $root $dir)
    $sw = [Diagnostics.Stopwatch]::StartNew()
    try {
        & $block
        if ($LASTEXITCODE -ne 0) { throw "exit code $LASTEXITCODE" }
        $results[$name] = "PASS ({0:n0}s)" -f $sw.Elapsed.TotalSeconds
    } catch {
        $results[$name] = "FAIL: $_"
    } finally {
        Pop-Location
    }
}

$py = Join-Path $root "backend\.venv\Scripts\python.exe"

Invoke-Step "backend lint" "backend" { & $py -m ruff check app tests; if ($LASTEXITCODE -eq 0) { & $py -m ruff format --check app tests } }
Invoke-Step "backend tests" "backend" { & $py -m pytest -q }
Invoke-Step "frontend typecheck" "frontend" { npm run typecheck }
Invoke-Step "frontend unit" "frontend" { npm test }
Invoke-Step "frontend build" "frontend" { npm run build }

if (-not $SkipE2E) {
    $up = $false
    try { $up = (Invoke-WebRequest -UseBasicParsing -TimeoutSec 5 http://127.0.0.1:8090/api/v1/health).StatusCode -eq 200 } catch {}
    if ($up) {
        Invoke-Step "e2e (playwright)" "frontend" { npx playwright test }
        Invoke-Step "perf budgets" "." { py -3.12 backend\perf\bench.py --base http://127.0.0.1:8010/api/v1 }
    } else {
        $results["e2e (playwright)"] = "SKIPPED: stack not running (docker compose up -d)"
    }
}

if ($Audit) {
    Invoke-Step "pip-audit" "backend" { & $py -m pip_audit -r requirements.txt }
    Invoke-Step "npm audit" "frontend" { npm audit --audit-level=high }
}

Write-Host "`n=== summary ===" -ForegroundColor Cyan
$failed = $false
foreach ($k in $results.Keys) {
    $v = $results[$k]
    $color = if ($v -like "PASS*") { "Green" } elseif ($v -like "SKIPPED*") { "Yellow" } else { $failed = $true; "Red" }
    Write-Host ("{0,-22} {1}" -f $k, $v) -ForegroundColor $color
}
if ($failed) { exit 1 } else { exit 0 }
