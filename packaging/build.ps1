# Builds dist\CourseSummarizer-Setup-<version>.exe: PyInstaller makes the program folder, Inno Setup the installer.
# Run from anywhere:  powershell -ExecutionPolicy Bypass -File packaging\build.ps1
# Needs Python 3.12 (a .venv in the repo is used when there is one) and Inno Setup 6
# (winget install JRSoftware.InnoSetup). -SkipInstaller stops after the program folder.
param([switch]$SkipInstaller)
$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root

$python = Join-Path $root ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) { $python = "python" }
& $python -m pip install --quiet -r requirements-build.txt
if ($LASTEXITCODE) { throw "pip install failed" }

$version = (Select-String -Path src\__init__.py -Pattern '__version__ = "(.+)"').Matches[0].Groups[1].Value
Write-Host "Building Course Summarizer $version"

# Stamp the build with its commit (src/_build.py, ignored by git): the app compares it with master on GitHub
# to offer updates. On GitHub Actions the checkout is the pushed commit, GITHUB_SHA.
$commit = if ($env:GITHUB_SHA) { $env:GITHUB_SHA } else { (git rev-parse HEAD 2>$null) }
if ($LASTEXITCODE -or -not $commit) { $commit = "" }
$dirty = if ($commit -and -not $env:GITHUB_SHA -and (git status --porcelain --untracked-files=no)) { "True" } else { "False" }
$built = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
# WriteAllText writes UTF-8 without a BOM.
[IO.File]::WriteAllText((Join-Path $root "src\_build.py"),
    "# Written by packaging/build.ps1. Not in git.`nCOMMIT = `"$commit`"`nDATE = `"$built`"`nDIRTY = $dirty`n")
Write-Host "Commit: $(if ($commit) { $commit } else { 'unknown' })$(if ($dirty -eq 'True') { ' + local changes' })"

& $python -m PyInstaller packaging\course_summarizer.spec --noconfirm --clean --distpath build\dist --workpath build\work
if ($LASTEXITCODE) { throw "PyInstaller failed" }
& "build\dist\Course Summarizer\course-summarizer-cli.exe" --help | Out-Null
if ($LASTEXITCODE) { throw "the built course-summarizer-cli.exe doesn't start" }
if ($SkipInstaller) { return }

$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { $iscc = (Get-Command iscc -ErrorAction SilentlyContinue).Source }
if (-not $iscc) { throw "Inno Setup 6 not found: winget install JRSoftware.InnoSetup" }
& $iscc /Q "/DAppVersion=$version" packaging\installer.iss
if ($LASTEXITCODE) { throw "Inno Setup failed" }
Get-Item "dist\CourseSummarizer-Setup-$version.exe" | Select-Object Name, @{n="MB"; e={[math]::Round($_.Length / 1MB, 1)}}
