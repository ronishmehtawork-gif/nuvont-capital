#!/usr/bin/env bash
# Sets up a GitHub Actions self-hosted runner labelled "nuvont-india" for this repository, so the Research Desk can read the BSE SME
# documents. The BSE SME site (bsesme.com) refuses GitHub's servers, so those files can only be read from a computer on an Indian
# connection: this one. It installs ONLY the GitHub runner (into ~/actions-runner); nothing else is installed or changed.
#
#   bash scripts/setup-india-runner.sh              # set up, then run it in this window (Ctrl+C stops it)
#   bash scripts/setup-india-runner.sh --service    # set up and keep it running in the background, also after a restart
#
# Registration needs a one-time token. It is fetched with the GitHub CLI if `gh` is signed in; otherwise paste it from
# Settings, Actions, Runners, New self-hosted runner (or set RUNNER_TOKEN). Before running this, check Settings, Actions, General:
# "Fork pull request workflows from outside collaborators" should be "Require approval for all outside collaborators".
set -euo pipefail

REPO="ronishmehtawork-gif/nuvont-capital"
LABEL="nuvont-india"
DIR="${RUNNER_DIR:-$HOME/actions-runner}"
SERVICE=0; [ "${1:-}" = "--service" ] && SERVICE=1

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)  PLAT="osx-arm64" ;;
  Darwin-x86_64) PLAT="osx-x64" ;;
  Linux-x86_64)  PLAT="linux-x64" ;;
  Linux-aarch64|Linux-arm64) PLAT="linux-arm64" ;;
  *) echo "Unsupported machine: $(uname -s) $(uname -m)" >&2; exit 1 ;;
esac

if [ -x "$DIR/run.sh" ] && [ -f "$DIR/.runner" ]; then
  echo "A runner is already set up in $DIR; starting it."
else
  TOKEN="${RUNNER_TOKEN:-}"
  if [ -z "$TOKEN" ] && command -v gh >/dev/null 2>&1; then
    TOKEN="$(gh api -X POST "repos/$REPO/actions/runners/registration-token" --jq .token 2>/dev/null || true)"
  fi
  if [ -z "$TOKEN" ]; then
    read -r -p "Paste the registration token from Settings > Actions > Runners > New self-hosted runner: " TOKEN
  fi
  [ -n "$TOKEN" ] || { echo "No token given." >&2; exit 1; }

  REL="$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest)"
  VER="$(printf '%s' "$REL" | sed -n 's/.*"tag_name": *"v\([^"]*\)".*/\1/p' | head -1)"
  SHA="$(printf '%s' "$REL" | tr -d '\\' | sed -n "s/.*<!-- BEGIN SHA ${PLAT} -->\([0-9a-f]\{64\}\)<!-- END SHA ${PLAT} -->.*/\1/p" | head -1)"
  [ -n "$VER" ] || { echo "Could not find the latest runner version." >&2; exit 1; }
  FILE="actions-runner-${PLAT}-${VER}.tar.gz"
  mkdir -p "$DIR"; cd "$DIR"
  curl -fsSL -o "$FILE" "https://github.com/actions/runner/releases/download/v${VER}/${FILE}"
  if [ -n "$SHA" ]; then
    GOT="$( (shasum -a 256 "$FILE" 2>/dev/null || sha256sum "$FILE") | cut -d' ' -f1)"
    [ "$GOT" = "$SHA" ] || { echo "Checksum mismatch for $FILE; not installing." >&2; rm -f "$FILE"; exit 1; }
  else
    echo "Note: no checksum was published for $PLAT; continuing without one." >&2
  fi
  tar xzf "$FILE"; rm -f "$FILE"
  # default labels (self-hosted, OS, architecture) are kept; nuvont-india is added
  ./config.sh --url "https://github.com/$REPO" --token "$TOKEN" --labels "$LABEL" --name "$(hostname -s)-india" --unattended --replace
fi

cd "$DIR"
# actions/setup-python would otherwise try to create /Users/runner (a folder that exists only on GitHub's own Macs) and fail with
# "Permission denied"; the runner reads this file at start, so its tool cache is kept in a folder of ours instead
mkdir -p "$DIR/_work/_tool"
grep -qs '^AGENT_TOOLSDIRECTORY=' .env || echo "AGENT_TOOLSDIRECTORY=$DIR/_work/_tool" >> .env
if [ "$SERVICE" = 1 ]; then
  ./svc.sh stop >/dev/null 2>&1 || true   # a runner started earlier must restart to read .env
  ./svc.sh install || true   # already installed is fine
  ./svc.sh start || true
  ./svc.sh status || true
  echo "Running in the background. Look for 'Listening for Jobs' with: tail -f \"$DIR\"/_diag/Runner_*.log"
else
  echo "Starting the runner. Wait for 'Listening for Jobs'. Keep this window open, or re-run with --service."
  exec ./run.sh
fi
