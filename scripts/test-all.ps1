$ErrorActionPreference = 'Stop'

$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    $env:PYTHONDONTWRITEBYTECODE = '1'

    $pyCmd = $null
    $pyArgs = @()
    if (Get-Command python -ErrorAction SilentlyContinue) {
        $pyCmd = 'python'
    } elseif (Get-Command py -ErrorAction SilentlyContinue) {
        $pyCmd = 'py'
        $pyArgs = @('-3')
    } else {
        throw 'Python 3.10+ (python or py -3) is required on PATH.'
    }

    # A simple function (no param block) keeps arguments such as -p and -v away from PowerShell's common parameters.
    function Invoke-Python {
        & $pyCmd @pyArgs @args
        if ($LASTEXITCODE -ne 0) {
            exit $LASTEXITCODE
        }
    }

    foreach ($skillDir in Get-ChildItem -Path 'skills' -Directory | Sort-Object Name) {
        $compileTargets = @()
        $scriptsPath = Join-Path $skillDir.FullName 'scripts'
        $testsPath = Join-Path $skillDir.FullName 'tests'

        if (Test-Path $scriptsPath -PathType Container) { $compileTargets += $scriptsPath }
        if (Test-Path $testsPath -PathType Container) { $compileTargets += $testsPath }

        if ($compileTargets.Count -gt 0) {
            Write-Host "==> Compile-checking $($skillDir.Name)"
            Invoke-Python -m compileall -q @compileTargets
        }

        if (Test-Path $testsPath -PathType Container) {
            Write-Host "==> Running unit tests for $($skillDir.Name)"
            Invoke-Python -m unittest discover -s $testsPath -p 'test_*.py' -v
        }
    }

    Write-Host '==> Running repository contract tests'
    Invoke-Python -m unittest discover -s 'tests' -v
} finally {
    Pop-Location
}
