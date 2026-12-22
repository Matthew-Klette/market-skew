# Market Skew: one-line install for Windows 10 and 11. Paste this into PowerShell:
#   irm https://raw.githubusercontent.com/Matthew-Klette/market-skew/main/get.ps1 | iex
# It gets Git and uv with winget if they are missing, downloads the app to your user folder and runs install.cmd.
& {
    $repo = "https://github.com/Matthew-Klette/market-skew.git"
    $folder = Join-Path $HOME "market-skew"
    function Update-Path {
        $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" + [Environment]::GetEnvironmentVariable("Path", "User") + ";" + (Join-Path $env:LOCALAPPDATA "Microsoft\WinGet\Links")
    }
    foreach ($tool in @(@("git", "Git.Git"), @("uv", "astral-sh.uv"))) {
        if (Get-Command $tool[0] -ErrorAction SilentlyContinue) { continue }
        if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
            Write-Host "Stopped: winget is missing. Install 'App Installer' from the Microsoft Store, then run this again." -ForegroundColor Yellow
            return
        }
        Write-Host "==> Installing $($tool[0])" -ForegroundColor Cyan
        winget install --id $tool[1] -e --source winget --accept-source-agreements --accept-package-agreements
        Update-Path
        if (-not (Get-Command $tool[0] -ErrorAction SilentlyContinue)) {
            Write-Host "Stopped: $($tool[0]) is not ready yet. Close this window, open a new PowerShell and run the same line again." -ForegroundColor Yellow
            return
        }
    }
    if (Test-Path (Join-Path $folder ".git")) {
        Write-Host "==> Already downloaded: getting the latest version" -ForegroundColor Cyan
        git -C $folder pull --ff-only
    } elseif (Test-Path $folder) {
        Write-Host "Stopped: $folder already exists and isn't a copy of Market Skew. Move or rename it, then run this again." -ForegroundColor Yellow
        return
    } else {
        Write-Host "==> Downloading Market Skew to $folder" -ForegroundColor Cyan
        git clone $repo $folder
    }
    if ($LASTEXITCODE -ne 0) { Write-Host "Stopped: the download did not finish. Run the same line again." -ForegroundColor Yellow; return }
    & (Join-Path $folder "install.cmd") -SkipTests   # the tests run before each version is published
}
