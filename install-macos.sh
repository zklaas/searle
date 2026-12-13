#!/usr/bin/env bash
# Install Searle on macOS (current user, no admin needed).
#
#   bash install-macos.sh
#
# Creates .venv in this folder with PyQt6, NumPy, UMAP and llama-cpp-python,
# writes the `searle` command into ~/.local/bin, installs claude-searle-docker
# (the locked-down container Claude writes in) next to it, and puts a Searle app
# (with its icon) in ~/Applications, so it opens from Launchpad, Spotlight or the Dock.
# Settings and built rooms go to ~/Library/Application Support/Searle.
#
# llama-cpp-python: Apple silicon gets a prebuilt wheel; an Intel Mac builds it
# from source, which needs Apple's command-line tools (xcode-select --install).
# Searle does not include a model: see the message at the end.
# Claude as the writer needs Docker Desktop.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
APPS_DIR="${APPS_DIR:-$HOME/Applications}"
NAME="Searle"
MIN="3.10"            # oldest Python Searle supports
MAX=""                # newest (blank = no limit)
LLAMA_INDEX="https://abetlen.github.io/llama-cpp-python/whl/cpu"

if [ "$(uname -s)" != "Darwin" ] && [ -z "${INSTALL_TEST:-}" ]; then
  echo "This installer is for macOS. On Linux use install.sh; on Windows install.ps1." >&2
  exit 1
fi

ver_ok() {  # $1 = "3.12"
  python3_ver="$1"
  awk -v v="$python3_ver" -v lo="$MIN" -v hi="$MAX" 'BEGIN {
    split(v, a, "."); split(lo, b, "."); n = a[1]*100 + a[2]; m = b[1]*100 + b[2];
    ok = (n >= m); if (hi != "") { split(hi, c, "."); ok = ok && (n <= c[1]*100 + c[2]) }
    exit ok ? 0 : 1 }'
}

PY=""
for cand in python3.13 python3.12 python3.11 python3.14 python3.10 \
            /opt/homebrew/bin/python3 /usr/local/bin/python3 \
            /Library/Frameworks/Python.framework/Versions/Current/bin/python3 \
            python3 /usr/bin/python3; do
  exe="$(command -v "$cand" 2>/dev/null || true)"
  [ -n "$exe" ] || continue
  case "$exe" in */.venv/*|*/venv/*) continue ;; esac     # another program's environment
  v="$("$exe" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
  if [ -n "$v" ] && ver_ok "$v"; then PY="$exe"; break; fi
done
if [ -z "$PY" ]; then
  echo "$NAME needs Python 3.10 or newer. Install it, then run this again:" >&2
  echo "    brew install python@3.13        (Homebrew: https://brew.sh)" >&2
  echo "  or the installer from https://www.python.org/downloads/macos/" >&2
  exit 1
fi
echo "Python: $PY"

VENV="$APP_DIR/.venv"
if [ -x "$VENV/bin/python" ]; then
  v="$("$VENV/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
  if ! ver_ok "$v"; then echo "Replacing .venv (it was made with Python $v)."; rm -rf "$VENV"; fi
fi
[ -x "$VENV/bin/python" ] || "$PY" -m venv "$VENV"
if [ -z "${SKIP_PIP:-}" ]; then
  echo "Installing PyQt6, NumPy and UMAP (a few minutes the first time)…"
  "$VENV/bin/python" -m pip install --quiet --upgrade pip
  "$VENV/bin/python" -m pip install --quiet PyQt6 numpy umap-learn
  echo "Installing llama-cpp-python…"
  if ! "$VENV/bin/python" -m pip install --quiet --only-binary llama-cpp-python \
         --extra-index-url "$LLAMA_INDEX" 'llama-cpp-python>=0.3.22' 2>/dev/null; then
    echo "No prebuilt llama-cpp-python for this Mac ($(uname -m)): building it from source (10+ minutes)."
    if ! xcode-select -p >/dev/null 2>&1; then
      echo "That needs Apple's command-line tools. Run:  xcode-select --install" >&2
      echo "then run this installer again. (Searle works as a dictionary meanwhile.)" >&2
    else
      "$VENV/bin/python" -m pip install --quiet 'llama-cpp-python>=0.3.22' \
        || echo "Building llama-cpp-python failed; Searle works as a dictionary without it." >&2
    fi
  fi
fi

# `searle` command
mkdir -p "$BIN_DIR"
cat > "$BIN_DIR/searle" <<EOT
#!/usr/bin/env bash
exec "$VENV/bin/python" "$APP_DIR/searle.py" "\$@"
EOT
chmod +x "$BIN_DIR/searle"
echo "Installed: $BIN_DIR/searle"

# claude-searle-docker, the container Claude writes in (into ~/.local/bin too)
if [ -z "${INSTALL_TEST:-}" ]; then
  "$VENV/bin/python" "$APP_DIR/claude-searle-docker/claude-searle-docker" --install
fi

# Searle.app in ~/Applications
APP="$APPS_DIR/$NAME.app"
rm -rf "$APP"
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cp "$APP_DIR/icons/searle.icns" "$APP/Contents/Resources/searle.icns"
cat > "$APP/Contents/MacOS/searle" <<EOT
#!/usr/bin/env bash
cd "$APP_DIR"
exec "$VENV/bin/python" "$APP_DIR/searle.py" "\$@"
EOT
chmod +x "$APP/Contents/MacOS/searle"
cat > "$APP/Contents/Info.plist" <<EOT
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$NAME</string>
  <key>CFBundleDisplayName</key><string>$NAME</string>
  <key>CFBundleIdentifier</key><string>local.searle</string>
  <key>CFBundleExecutable</key><string>searle</string>
  <key>CFBundleIconFile</key><string>searle.icns</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
</dict>
</plist>
EOT
LSREG=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister
[ -x "$LSREG" ] && "$LSREG" -f "$APP" >/dev/null 2>&1 || true
echo "App: $APP  (in Launchpad and Spotlight)"

mkdir -p "$APP_DIR/models"
if ! ls "$APP_DIR/models"/*.gguf >/dev/null 2>&1; then
  echo
  echo "Searle does not include a model. Download Tiny Aya Global (Q4_K_M GGUF,"
  echo "about 2.1 GB, the file tiny-aya-global-q4_k_m.gguf) from Cohere Labs:"
  echo "    https://huggingface.co/CohereLabs/tiny-aya-global-GGUF"
  echo "and put the .gguf file in $APP_DIR/models"
  echo "The model is licensed separately by Cohere under CC-BY-NC 4.0 and Cohere's"
  echo "acceptable-use policy (non-commercial use only); it is not covered by Searle's"
  echo "licence. Without a model, Searle still works as a dictionary."
fi
if ! command -v docker >/dev/null 2>&1 && [ ! -x /usr/local/bin/docker ] && [ ! -x "$HOME/.docker/bin/docker" ]; then
  echo
  echo "Claude as the writer needs Docker Desktop, which is not installed yet:"
  echo "    brew install --cask docker        or https://docs.docker.com/desktop/setup/install/mac-install/"
  echo "Tiny Aya can write without it (slowly)."
fi
echo
case ":$PATH:" in
  *":$BIN_DIR:"*) echo "Done. Run it with:  searle      (or open $NAME from Launchpad)" ;;
  *) echo "Done. Open $NAME from Launchpad, or add $BIN_DIR to your PATH to use \`searle\`:"
     echo "    echo 'export PATH=\"\$HOME/.local/bin:\$PATH\"' >> ~/.zprofile" ;;
esac
