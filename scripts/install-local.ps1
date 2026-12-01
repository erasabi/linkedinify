# Create a venv, install the package, then run linkedinify init.
# Run: powershell -ExecutionPolicy Bypass -File scripts\install-local.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

function Test-PythonVersion([string]$Exe, [string[]]$Prefix) {
    $code = "import sys; raise SystemExit(0 if sys.version_info >= (3, 11) else 1)"
    & $Exe @Prefix -c $code
    return $LASTEXITCODE -eq 0
}

$chosen = $null
foreach ($try in @(
    @{ Exe = "py"; Prefix = @("-3.12") },
    @{ Exe = "py"; Prefix = @("-3.11") },
    @{ Exe = "py"; Prefix = @("-3") },
    @{ Exe = "python"; Prefix = @() }
)) {
    if (-not (Get-Command $try.Exe -ErrorAction SilentlyContinue)) { continue }
    if (Test-PythonVersion $try.Exe $try.Prefix) {
        $chosen = $try
        break
    }
}
if (-not $chosen) {
    Write-Host "Python 3.11+ is required. Install it from https://www.python.org/downloads/ and enable the py launcher."
    exit 1
}

& $chosen.Exe @($chosen.Prefix) -m venv "$Root\.venv"
& "$Root\.venv\Scripts\python.exe" -m pip install -e "$Root"
& "$Root\.venv\Scripts\linkedinify.exe" init
Write-Host "Installed. Add $env:USERPROFILE\.local\bin to PATH if needed."
Write-Host "Next, in your own terminal: `$env:UV_HTTP_TIMEOUT=300; uvx mcp-server-linkedin@latest --login"
Write-Host "Then: linkedinify priorities init"
