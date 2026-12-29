# Builds desktop\dist\Stash-Setup.exe, the installer to share. Needs PyInstaller and Inno Setup 6.
# -SkipBuild reuses the last app build. -Install also installs the result for this Windows user.
# Your data is in %LOCALAPPDATA%\ProjectIndex and is never touched by this script.
param([switch]$Install, [switch]$SkipBuild)
$ErrorActionPreference = 'Stop'
$python = Join-Path $PSScriptRoot '..\.venv\Scripts\python.exe'
$setup = Join-Path $PSScriptRoot 'dist\Stash-Setup.exe'
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe") |
    Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw 'Inno Setup 6 is missing. Install it with: winget install JRSoftware.InnoSetup' }

Push-Location $PSScriptRoot
try {
    if (-not $SkipBuild) {
        & $python -m PyInstaller --noconfirm --log-level WARN app.spec
        if ($LASTEXITCODE) { throw 'Building the app failed.' }
    }
    & $iscc /Q installer.iss
    if ($LASTEXITCODE) { throw 'Building the installer failed.' }
} finally { Pop-Location }
Write-Output "Built $setup"

if ($Install) {
    $open = Get-Process 'Stash', 'Stash MCP', 'Project Index', 'Project Index MCP' -ErrorAction SilentlyContinue
    if ($open) { throw "Close these first, then run this again: $(($open.Name | Sort-Object -Unique) -join ', ')" }
    $run = Start-Process $setup '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART' -Wait -PassThru
    if ($run.ExitCode) { throw "Installing failed (code $($run.ExitCode))." }
    Write-Output 'Installed'
}
exit 0
