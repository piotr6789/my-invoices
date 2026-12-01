<#
.SYNOPSIS
  Windows equivalent of `make check`: privacy check, lint, strict types, tests with coverage gates.
#>
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..")

function Invoke-Step([string]$Name, [scriptblock]$Block) {
    Write-Host "==> $Name" -ForegroundColor Cyan
    & $Block
    if ($LASTEXITCODE -ne 0) { throw "$Name failed" }
}

Invoke-Step "privacy check" { python scripts/privacy_check.py }
Push-Location backend
try {
    Invoke-Step "ruff lint"   { uv run ruff check . }
    Invoke-Step "ruff format" { uv run ruff format --check . }
    Invoke-Step "mypy"        { uv run mypy }
    Invoke-Step "pytest"      { uv run pytest }
    if (Test-Path "$env:LOCALAPPDATA\ms-playwright") {
        Invoke-Step "browser tests (e2e)" { uv run pytest -m e2e --no-cov -q }
    } else { Write-Host "==> browser tests skipped (run: uv run playwright install chromium)" -ForegroundColor Yellow }
    Invoke-Step "domain coverage >= 95%" {
        uv run coverage report --include="*/myinvoices/domain/*,*/myinvoices/integrations/ksef/*" --fail-under=95
    }
} finally { Pop-Location }
Write-Host "All checks passed" -ForegroundColor Green
