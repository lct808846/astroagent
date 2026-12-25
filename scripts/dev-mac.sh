#!/bin/sh
set -eu
cd "$(dirname "$0")/.."
umask 077
export PATH="/Applications/Docker.app/Contents/Resources/bin:$PATH"
# Match compose.dev.yaml for standalone plot and sandbox builds on Apple Silicon.
export DOCKER_DEFAULT_PLATFORM=linux/amd64
pwsh=".astroagent/tools/powershell/pwsh"
if [ ! -x "$pwsh" ]; then
    pwsh=$(command -v pwsh) || { echo 'Install PowerShell 7 first.' >&2; exit 1; }
fi
exec "$pwsh" -NoProfile -File scripts/dev.ps1 "$@"
