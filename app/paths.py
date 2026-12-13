"""Where Searle keeps its files on each system.

Linux:   ~/.config/searle (settings, text)   ~/.local/share/searle (rooms, Claude requests)
Windows: %APPDATA%\\Searle                    %LOCALAPPDATA%\\Searle
macOS:   ~/Library/Application Support/Searle (both)

SEARLE_CONFIG and SEARLE_DATA override them (tests use throwaway folders).
"""
import os
import sys
from pathlib import Path

WINDOWS = os.name == "nt"
MACOS = sys.platform == "darwin"
HOME = Path.home()


def _folders():
    if WINDOWS:
        roaming = Path(os.environ.get("APPDATA") or HOME / "AppData" / "Roaming")
        local = Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local")
        config, data = roaming / "Searle", local / "Searle"
    elif MACOS:
        config = data = HOME / "Library" / "Application Support" / "Searle"
    else:
        config = Path(os.environ.get("XDG_CONFIG_HOME") or HOME / ".config") / "searle"
        data = Path(os.environ.get("XDG_DATA_HOME") or HOME / ".local" / "share") / "searle"
    return (Path(os.environ.get("SEARLE_CONFIG") or config),
            Path(os.environ.get("SEARLE_DATA") or data))


CONFIG_DIR, DATA_DIR = _folders()

# Chinese fonts, best first: whichever this system has is used.
CJK_FONTS = ["Noto Sans CJK SC", "Source Han Sans SC", "Microsoft YaHei", "PingFang SC",
             "Hiragino Sans GB", "SimSun", "WenQuanYi Micro Hei"]
