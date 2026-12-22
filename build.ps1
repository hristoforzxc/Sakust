$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

py -3.12 -m unittest discover -s tests -v
if ($LASTEXITCODE -ne 0) {
    exit $LASTEXITCODE
}

Write-Output "Sakust checks passed."
