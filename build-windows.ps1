# PokeForge Desktop - Windows build script (PF-037)
# Produces a self-contained onefile executable via Nuitka:
#     dist\pokeforge.exe
#
# Requirements:
#   - Python 3.10+ with tkinter (checked at install time, included in the
#     python.org installer)
#   - a C compiler (MSVC via Visual Studio Build Tools, or MinGW when
#     Nuitka falls back to it)
#   - pip install nuitka ordered-set zstandard
#
# Usage:
#   pwsh .\build-windows.ps1            # onefile build
#   $env:MODE = "dist"; pwsh .\build-windows.ps1   # standalone folder

$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent | Out-Null; $PSScriptRoot)

$App = "PokeForge"
$Version = python -c "from pokeforge import __version__; print(__version__)"
$Mode = if ($env:MODE) { $env:MODE } else { "onefile" }

Write-Host "== $App Desktop v$Version - Nuitka $Mode build (Windows) =="

python -m nuitka --version *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Error "Nuitka not found. Install it with: pip install nuitka"
    exit 1
}

$jobs = [Environment]::ProcessorCount
$commonArgs = @(
    "--output-dir=build", "--enable-plugin=tk-inter",
    "--include-package=pokeforge",
    "--windows-console-mode=disable",
    "--assume-yes-for-downloads", "--jobs=$jobs"
)

if ($Mode -eq "dist") {
    python -m nuitka --standalone @commonArgs main.py
} else {
    python -m nuitka --onefile @commonArgs --output-filename=pokeforge main.py
}

if ($LASTEXITCODE -ne 0) { Write-Error "Nuitka build failed"; exit 1 }

# collect the results into dist\
New-Item -ItemType Directory -Force -Path dist | Out-Null
Get-ChildItem build -Filter *.exe | ForEach-Object {
    Copy-Item $_.FullName dist\ -Force
    Write-Host "built: dist\$($_.Name)"
}
Write-Host "done. Ship dist\pokeforge.exe."
