<#
.SYNOPSIS
    Installs required and optional tools for RedlineDeck (YT-BRUTAL) on Windows.
.DESCRIPTION
    Checks and installs uv, yt-dlp, FFmpeg/ffprobe, Deno (JS runtime for yt-dlp EJS),
    and optionally Node.js (for frontend development) using winget or official installers.
.PARAMETER WithNode
    Also install Node.js LTS (only needed if editing/rebuilding the React frontend).
.PARAMETER ForceUpdate
    Upgrade existing winget-managed packages.
#>
[CmdletBinding()]
param(
    [switch]$WithNode,
    [switch]$ForceUpdate
)

$ErrorActionPreference = "Stop"

function Write-Step([string]$Msg) {
    Write-Host "`n==> $Msg" -ForegroundColor Cyan
}

function Write-Ok([string]$Msg) {
    Write-Host "  [OK] $Msg" -ForegroundColor Green
}

function Write-Warn([string]$Msg) {
    Write-Host "  [WARN] $Msg" -ForegroundColor Yellow
}

function Test-Cmd([string]$Name) {
    return [bool](Get-Command $Name -ErrorAction SilentlyContinue)
}

function Add-ToUserPath([string]$Dir) {
    if (-not (Test-Path $Dir)) { return }
    $current = [Environment]::GetEnvironmentVariable("Path", "User")
    $parts = @()
    if ($current) { $parts = $current -split ";" }
    if ($parts -notcontains $Dir) {
        $next = ($parts + $Dir | Where-Object { $_ }) -join ";"
        [Environment]::SetEnvironmentVariable("Path", $next, "User")
        Write-Ok "Added $Dir to User PATH (restart terminal if needed)"
    }
    if (($env:PATH -split ";") -notcontains $Dir) {
        $env:PATH = "$Dir;$env:PATH"
    }
}

function Install-WithWinget([string]$PackageId, [string]$DisplayName) {
    if (-not (Test-Cmd "winget")) {
        Write-Warn "winget is not available. Please install $DisplayName manually."
        return $false
    }
    if ($ForceUpdate) {
        Write-Host "  Upgrading $DisplayName via winget ($PackageId)..."
        winget upgrade --id $PackageId -e --accept-source-agreements --accept-package-agreements
    } else {
        Write-Host "  Installing $DisplayName via winget ($PackageId)..."
        winget install --id $PackageId -e --accept-source-agreements --accept-package-agreements
    }
    return ($LASTEXITCODE -eq 0)
}

Write-Host "============================================================" -ForegroundColor Red
Write-Host "  RedlineDeck // Windows Toolchain Installer" -ForegroundColor White
Write-Host "============================================================" -ForegroundColor Red

# 1. uv
Write-Step "Checking uv (Python package manager)"
$uvLocal = Join-Path $env:USERPROFILE ".local\bin"
Add-ToUserPath $uvLocal
if ((Test-Cmd "uv") -and -not $ForceUpdate) {
    Write-Ok "uv already installed: $(uv --version)"
} else {
    Write-Host "  Installing uv via astral.sh..."
    powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
    Add-ToUserPath $uvLocal
    if (Test-Cmd "uv") { Write-Ok "uv installed: $(uv --version)" }
}

# 2. Deno (JS runtime for yt-dlp EJS)
Write-Step "Checking Deno (JavaScript runtime for YouTube EJS)"
$denoBin = Join-Path $env:USERPROFILE ".deno\bin"
Add-ToUserPath $denoBin
if ((Test-Cmd "deno") -and -not $ForceUpdate) {
    Write-Ok "deno already installed: $((deno --version | Select-Object -First 1))"
} else {
    $ok = Install-WithWinget "DenoLand.Deno" "Deno"
    if (-not $ok) {
        Write-Host "  Falling back to official Deno installer..."
        irm https://deno.land/install.ps1 | iex
    }
    Add-ToUserPath $denoBin
    if (Test-Cmd "deno") { Write-Ok "deno ready: $((deno --version | Select-Object -First 1))" }
}

# 3. FFmpeg & ffprobe
Write-Step "Checking FFmpeg & ffprobe"
if ((Test-Cmd "ffmpeg") -and (Test-Cmd "ffprobe") -and -not $ForceUpdate) {
    Write-Ok "ffmpeg already installed: $((ffmpeg -version | Select-Object -First 1))"
} else {
    Install-WithWinget "Gyan.FFmpeg" "FFmpeg (Gyan.FFmpeg full build)" | Out-Null
}

# 4. yt-dlp
Write-Step "Checking yt-dlp"
if ((Test-Cmd "yt-dlp") -and -not $ForceUpdate) {
    Write-Ok "yt-dlp already installed: $(yt-dlp --version)"
} else {
    $ok = Install-WithWinget "yt-dlp.yt-dlp" "yt-dlp"
    if (-not $ok -and (Test-Cmd "uv")) {
        Write-Host "  Falling back to uv tool install yt-dlp[default]..."
        uv tool install "yt-dlp[default]" --upgrade
    }
}

# 5. Optional Node.js LTS
if ($WithNode) {
    Write-Step "Checking Node.js & npm (frontend development)"
    if ((Test-Cmd "node") -and -not $ForceUpdate) {
        Write-Ok "node already installed: $(node --version)"
    } else {
        Install-WithWinget "OpenJS.NodeJS.LTS" "Node.js LTS" | Out-Null
    }
}

Write-Step "Syncing Python project environment with uv"
$repoRoot = Split-Path -Parent $PSScriptRoot
Push-Location $repoRoot
try {
    uv sync
    Write-Ok "Python environment synced."
} finally {
    Pop-Location
}

Write-Host "`nAll checks complete! Run: uv run yt-web  (or  uv run yt-cli --check)" -ForegroundColor Green
