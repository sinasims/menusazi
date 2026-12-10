# Runs every rolled-back integration suite and stops with a non-zero code on failure.
# Usage: powershell -ExecutionPolicy Bypass -File scripts\run_all_tests.ps1
$ErrorActionPreference = 'Stop'
$wd = Split-Path -Parent $PSScriptRoot
$py = Join-Path $wd '.venv\Scripts\python.exe'
$env:PYTHONIOENCODING = 'utf-8'

$scripts = Get-ChildItem (Join-Path $PSScriptRoot '*test.py') | Sort-Object Name
$failed = @()
foreach ($script in $scripts) {
    # Django logs expected 404/403 lines to stderr; don't treat them as script errors.
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    $output = & $py $script.FullName 2>&1
    $ErrorActionPreference = $previous
    $code = $LASTEXITCODE
    $summary = ($output | Select-String 'checks passed' | Select-Object -Last 1).Line
    if ($code -ne 0) {
        $failed += $script.Name
        Write-Host "FAIL $($script.Name) :: $summary"
        $output | Select-String 'FAIL|Traceback|Error|Exception' | Select-Object -First 8 |
            ForEach-Object { Write-Host "     $_" }
    } else {
        Write-Host "PASS $($script.Name) :: $summary"
    }
}
Write-Host ''
Write-Host "$($scripts.Count - $failed.Count)/$($scripts.Count) scripts passed."
if ($failed.Count) { exit 1 }
