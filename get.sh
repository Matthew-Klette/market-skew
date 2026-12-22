#!/bin/bash
# Market Skew: one-line install for a Mac. Paste this into Terminal:
#   /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Matthew-Klette/market-skew/main/get.sh)"
# It gets Apple's Command Line Tools and uv if they are missing, downloads the app to ~/market-skew and runs install.sh.
set -euo pipefail
main() {
  local repo="${MARKET_SKEW_REPO:-https://github.com/Matthew-Klette/market-skew.git}" folder="$HOME/market-skew"
  [[ "$(uname -s)" == "Darwin" ]] || { echo "This is the Mac installer. On Windows use get.ps1 (see the README)."; exit 1; }
  if ! xcode-select -p >/dev/null 2>&1; then
    echo "==> Apple's Command Line Tools are needed. Click Install in the window that opens; this carries on when they're in."
    xcode-select --install >/dev/null 2>&1 || true
    until xcode-select -p >/dev/null 2>&1; do sleep 10; done
  fi
  export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin"
  if ! command -v uv >/dev/null 2>&1; then
    echo "==> Installing uv (it runs the app's Python) from astral.sh"
    curl -LsSf https://astral.sh/uv/install.sh | sh
  fi
  if [[ -d "$folder/.git" ]]; then
    echo "==> Already downloaded: getting the latest version"
    git -C "$folder" pull --ff-only
  elif [[ -e "$folder" ]]; then
    echo "Stopped: $folder already exists and isn't a copy of Market Skew. Move or rename it, then run this again."; exit 1
  else
    echo "==> Downloading Market Skew to $folder"
    git clone "$repo" "$folder"
  fi
  cd "$folder"
  ./install.sh --skip-tests "$@"  # the tests run before each version is published
}
main "$@"
