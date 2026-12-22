param(
    [string]$Python = "",
    [int]$MaxIterations = 0,
    [switch]$DryRun,
    [switch]$NoPublish,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$ControllerArgs
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
$controller = Join-Path $PSScriptRoot "controller.py"
$prefix = @()

if (-not $Python) {
    $py = Get-Command py.exe -ErrorAction SilentlyContinue
    if ($py) {
        $Python = $py.Source
        $prefix = @("-3.12")
    }
    else {
        $pythonCommand = Get-Command python.exe -ErrorAction SilentlyContinue
        if (-not $pythonCommand) {
            Write-Error "Python 3.12+ was not found on PATH. Pass -Python explicitly."
            exit 127
        }
        $Python = $pythonCommand.Source
    }
}

$arguments = @()
$arguments += $prefix
$arguments += $controller
$arguments += @("--root", $root, "run")
if ($MaxIterations -gt 0) {
    $arguments += @("--max-iterations", "$MaxIterations")
}
if ($DryRun) {
    $arguments += "--dry-run"
}
if ($NoPublish) {
    $arguments += "--no-publish"
}
if ($ControllerArgs) {
    $arguments += $ControllerArgs
}

& $Python @arguments
exit $LASTEXITCODE
