$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false

function Find-Interpreter([string]$name) {
    Get-Command $name -CommandType Application -ErrorAction SilentlyContinue |
        Select-Object -First 1 -ExpandProperty Source
}

$prefix = @()
if ($env:MARKITDOWN_PYTHON) {
    # Explicit interpreter, for example the Python of a pipx or virtual environment.
    $executable = $env:MARKITDOWN_PYTHON
    if (![System.IO.Path]::IsPathRooted($executable) -or !(Test-Path -LiteralPath $executable -PathType Leaf)) {
        [Console]::Error.WriteLine('MARKITDOWN_PYTHON must be an absolute path to an existing Python executable.')
        exit 127
    }
} else {
    $executable = Find-Interpreter python
    if (!$executable -or $executable -like '*\Microsoft\WindowsApps\python.exe') {
        $executable = Find-Interpreter py
        $prefix = @('-3')
    }
    if (!$executable) {
        throw 'MarkItDown requires Python 3.10+ on PATH (python or py), or MARKITDOWN_PYTHON.'
    }
}

$arguments = $prefix + (Join-Path $PSScriptRoot 'convert.py') + $args
if ($PSVersionTable.PSVersion -ge [version]'7.3') {
    $PSNativeCommandArgumentPassing = 'Standard'
} else {
    # Encode one quoted Windows command-line argument, even when it is empty.
    $arguments = foreach ($argument in $arguments) {
        $escaped = [regex]::Replace($argument, '(\\*)("|\z)', {
            param($match)
            $slashes = $match.Groups[1].Value
            $suffix = if ($match.Groups[2].Value -eq '"') { '\"' } else { '' }
            $slashes + $slashes + $suffix
        })
        '"' + $escaped + '"'
    }
}
& $executable @arguments
exit $LASTEXITCODE
