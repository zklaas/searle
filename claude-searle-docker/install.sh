#!/usr/bin/env bash
# install.sh — install claude-searle-docker, Searle's own Claude container.
# Run from inside this folder:  ./install.sh   
#
# claude-searle-docker runs Claude Code in a locked-down container: the launch
# folder read-only (writable only where --write says), its own Claude sign-in, a
# network allow-list enforced by a proxy container, and a policy the session cannot
# change. Searle's Claude writer uses it (headless, --translate). See `claude-searle-docker --help`.
#
# It is independent of any other claude-docker: its own images
# (claude-searle-docker:latest, claude-searle-docker-proxy:latest), its own
# ~/.config/claude-searle-docker and ~/.local/share/claude-searle-docker.
#
# Installs:
#   ~/.local/bin/claude-searle-docker          the launcher (terminal / --gui / --shell)
#   ~/.local/bin/searle-docker-ensure          starts the Docker daemon when it's down
#   ~/.config/claude-searle-docker/Dockerfile, .dockerignore, settings.json, proxy/
#                                                   the images' build files (always updated)
#   ~/.config/claude-searle-docker/policy/managed-settings.json
#                                                   the policy — only if you have none yet
#   ~/.config/claude-searle-docker/allowed-hosts.txt, hide.txt
#                                                   your lists — created empty, never overwritten
#                                                   (Searle's translations allow none)
#   ~/.config/claude-searle-docker/default-workspace
#                                                   ~/Documents/Searle, if not set yet

set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
NAME=claude-searle-docker
CONF="$HOME/.config/$NAME"
DATA="$HOME/.local/share/$NAME"

if ! command -v docker >/dev/null 2>&1; then
    echo "NOTE: 'docker' not found; Searle's Claude writer needs it." >&2
    echo "  Install: sudo apt install -y docker.io && sudo usermod -aG docker \$USER  (then log in again)" >&2
fi
command -v xterm >/dev/null 2>&1 || echo "NOTE: xterm not found; the Claude window needs it (sudo apt install -y xterm)."

mkdir -p "$HOME/.local/bin" "$CONF/policy" "$CONF/proxy" "$DATA"
chmod 700 "$DATA"
install -m 0755 "$HERE/$NAME"                     "$HOME/.local/bin/$NAME"
install -m 0755 "$HERE/searle-docker-ensure" "$HOME/.local/bin/searle-docker-ensure"
install -m 0644 "$HERE/Dockerfile"                "$CONF/Dockerfile"
install -m 0644 "$HERE/.dockerignore"             "$CONF/.dockerignore"
install -m 0644 "$HERE/settings.json"             "$CONF/settings.json"
install -m 0644 "$HERE/proxy/Dockerfile"          "$CONF/proxy/Dockerfile"
install -m 0644 "$HERE/proxy/squid.conf"          "$CONF/proxy/squid.conf"

if [ ! -e "$CONF/policy/managed-settings.json" ]; then
    install -m 0644 "$HERE/policy/managed-settings.json" "$CONF/policy/managed-settings.json"
    echo "Installed the policy: $CONF/policy/managed-settings.json"
elif ! cmp -s "$HERE/policy/managed-settings.json" "$CONF/policy/managed-settings.json"; then
    echo "Kept your policy ($CONF/policy/managed-settings.json); review it with: $NAME --policy"
fi
[ -e "$CONF/allowed-hosts.txt" ] || install -m 0644 "$HERE/allowed-hosts.template.txt" "$CONF/allowed-hosts.txt"
[ -e "$CONF/hide.txt" ]          || install -m 0644 "$HERE/hide.template.txt"          "$CONF/hide.txt"
if [ ! -s "$CONF/default-workspace" ]; then
    mkdir -p "$HOME/Documents/Searle"
    printf '%s\n' "$HOME/Documents/Searle" > "$CONF/default-workspace"
fi

echo "Installed $HOME/.local/bin/$NAME and $CONF/"
echo "The first translation builds its two images (one time, about 5 minutes),"
echo "or build them now with:  $NAME --rebuild"
