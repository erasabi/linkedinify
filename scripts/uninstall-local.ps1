# Remove the Windows install (tasks, wrapper, config, local DB).
# Keeps the git clone and ~\.linkedin-mcp login.
# Run: powershell -ExecutionPolicy Bypass -File scripts\uninstall-local.ps1
$ErrorActionPreference = "Continue"
foreach ($name in @(
    "linkedinify-dashboard",
    "linkedinify-catchup",
    "linkedinify-discover",
    "linkedinify-reconcile"
)) {
    schtasks /Delete /TN $name /F 2>$null | Out-Null
}

$conf = if ($env:XDG_CONFIG_HOME) { Join-Path $env:XDG_CONFIG_HOME "linkedinify" } else { Join-Path $env:APPDATA "linkedinify" }
$data = if ($env:XDG_DATA_HOME) { Join-Path $env:XDG_DATA_HOME "linkedinify" } else { Join-Path $env:LOCALAPPDATA "linkedinify" }
$bin = Join-Path $env:USERPROFILE ".local\bin\linkedinify.cmd"
Remove-Item -Force -ErrorAction SilentlyContinue $bin
Remove-Item -Recurse -Force -ErrorAction SilentlyContinue $conf, $data
Write-Host "Removed $bin, $conf, $data"
Write-Host "LinkedIn session ($env:USERPROFILE\.linkedin-mcp) was left in place."
Write-Host "Reinstall: powershell -ExecutionPolicy Bypass -File scripts\install-local.ps1"
