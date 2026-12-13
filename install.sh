#!/usr/bin/env bash
# Install Searle on Linux (current user, no root needed).
#
#   bash install.sh
#
# Creates .venv in this folder (using the system's PyQt6 when there is one) with
# NumPy, UMAP and llama-cpp-python, writes ~/.local/bin/searle, adds Searle to the
# applications menu, and installs claude-searle-docker (the locked-down container
# Claude writes in).  Running it again keeps what is already installed.
# Settings go to ~/.config/searle, built rooms to ~/.local/share/searle.
set -euo pipefail

APP_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${BIN_DIR:-$HOME/.local/bin}"
APPS_DIR="${APPS_DIR:-$HOME/.local/share/applications}"
LLAMA_INDEX="https://abetlen.github.io/llama-cpp-python/whl/cpu"
PY="${PYTHON:-python3}"

"$PY" -c 'import sys; sys.exit(sys.version_info < (3, 10))' \
  || { echo "Searle needs Python 3.10 or newer." >&2; exit 1; }
VENV="$APP_DIR/.venv"
if [ ! -x "$VENV/bin/python" ]; then
  if "$PY" -c 'import PyQt6.QtWidgets' 2>/dev/null; then
    "$PY" -m venv --system-site-packages "$VENV"
  else
    "$PY" -m venv "$VENV"
  fi
fi
if [ -z "${SKIP_PIP:-}" ]; then
  "$VENV/bin/python" -c 'import PyQt6.QtWidgets' 2>/dev/null \
    || "$VENV/bin/python" -m pip install --quiet PyQt6
  "$VENV/bin/python" -m pip install --quiet numpy umap-learn
  "$VENV/bin/python" -c 'import llama_cpp' 2>/dev/null \
    || "$VENV/bin/python" -m pip install --quiet --prefer-binary \
         --extra-index-url "$LLAMA_INDEX" 'llama-cpp-python>=0.3.22'
fi

mkdir -p "$BIN_DIR" "$APPS_DIR"
cat > "$BIN_DIR/searle" <<EOT
#!/usr/bin/env bash
exec "$VENV/bin/python" "$APP_DIR/searle.py" "\$@"
EOT
chmod +x "$BIN_DIR/searle"
cat > "$APPS_DIR/searle.desktop" <<EOT
[Desktop Entry]
Type=Application
Name=Searle
Comment=A Chinese Room: hanzi to English, with the instructions and the evidence
Exec=$BIN_DIR/searle
Icon=$APP_DIR/icons/searle.png
Terminal=false
Categories=Education;Languages;
StartupWMClass=searle
EOT
echo "Installed $BIN_DIR/searle and $APPS_DIR/searle.desktop"

if [ -z "${INSTALL_TEST:-}" ]; then
  bash "$APP_DIR/claude-searle-docker/install.sh"
fi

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
echo
echo "Done. Run it with:  searle      (or from the applications menu)"
