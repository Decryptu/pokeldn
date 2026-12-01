#!/usr/bin/env bash
# On-demand self-hosted GitHub Actions runner for this Apple Silicon MacBook.
# Use as a fallback when GitHub's hosted macOS arm64 runners (macos-26 / macos-15)
# time out waiting for capacity during a release:
#
#   ./scripts/local_macos_runner.sh
#   gh workflow run release.yml --repo Decryptu/pokeldn --ref vX.Y.Z -f macos_runner=self-hosted
#
# Stop the runner (Ctrl-C or SIGTERM) once the release finishes; the EXIT trap
# automatically unregisters this machine from GitHub so it is never left idle.
# Pass --once to run a single ephemeral job and exit automatically.

set -euo pipefail

REPO="${POKELDN_RUNNER_REPO:-Decryptu/pokeldn}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
RUNNER_DIR="$ROOT/scratchpad/gha-runner"
RUNNER_NAME="${POKELDN_RUNNER_NAME:-pokeldn-local-mac}"
EXTRA_CONFIG_ARGS=()

if [[ "${1:-}" == "--once" ]]; then
  EXTRA_CONFIG_ARGS+=(--ephemeral)
fi

if [[ "$(uname -s)" != "Darwin" || "$(uname -m)" != "arm64" ]]; then
  echo "error: this script is for Apple Silicon macOS (arm64)" >&2
  exit 1
fi

command -v gh >/dev/null 2>&1 || { echo "error: gh CLI not found" >&2; exit 1; }
command -v curl >/dev/null 2>&1 || { echo "error: curl not found" >&2; exit 1; }

mkdir -p "$RUNNER_DIR"
cd "$RUNNER_DIR"

if [[ ! -x "$RUNNER_DIR/config.sh" ]]; then
  echo "Downloading latest GitHub Actions runner for macOS arm64..."
  ASSET_URL="$(gh api repos/actions/runner/releases/latest \
    --jq '.assets[] | select(.name | test("^actions-runner-osx-arm64-[0-9.]+\\.tar\\.gz$")) | .browser_download_url' \
    | head -n1)"
  if [[ -z "$ASSET_URL" ]]; then
    echo "error: could not find actions-runner osx-arm64 tarball URL" >&2
    exit 1
  fi
  curl -fL "$ASSET_URL" -o actions-runner.tar.gz
  tar -xzf actions-runner.tar.gz
  rm -f actions-runner.tar.gz
fi

cleanup() {
  if [[ -f "$RUNNER_DIR/.runner" ]]; then
    echo "Unregistering $RUNNER_NAME from $REPO..."
    REMOVE_TOKEN="$(gh api -X POST "repos/$REPO/actions/runners/remove-token" --jq .token 2>/dev/null || true)"
    if [[ -n "$REMOVE_TOKEN" ]]; then
      "$RUNNER_DIR/config.sh" remove --token "$REMOVE_TOKEN" >/dev/null 2>&1 || true
    fi
  fi
}
trap cleanup EXIT INT TERM

REG_TOKEN="$(gh api -X POST "repos/$REPO/actions/runners/registration-token" --jq .token)"
./config.sh \
  --url "https://github.com/$REPO" \
  --token "$REG_TOKEN" \
  --name "$RUNNER_NAME" \
  --labels "self-hosted,macOS,ARM64" \
  --work "_work" \
  --unattended \
  --replace \
  "${EXTRA_CONFIG_ARGS[@]}"

echo "Local MacBook runner ($RUNNER_NAME) is online for $REPO."
echo "Dispatch release fallback with:"
echo "  gh workflow run release.yml --repo $REPO --ref vX.Y.Z -f macos_runner=self-hosted"
./run.sh
