# Third-party sources

Searle uses these open-source sources, each under its own licence.

| Source | Licence | Note |
|---|---|---|
| Python package PIL | MIT-CMU | Pillow is only imported, and only by make_icon.py to write the .ico/.icns (the script skips that step if Pillow is missing); licence MIT-CMU. It is not listed in THIRD-PARTY.md, which is worth adding but does not block clearance. |
| Python package PyQt6 | GPL-3.0-only | Imported only, not vendored (gui.py, signin.py, make_icon.py); GPL-3.0. The release is GPL-3.0-or-later per LICENSE, which is compatible. |
| Python package llama_cpp | MIT | Installed llama_cpp_python-0.3.38 METADATA says License: MIT; imported, not copied; THIRD-PARTY.md agrees. |
| Python package numpy | BSD-3-Clause | Imported only; BSD-3-Clause confirmed by THIRD-PARTY.md. |
| Python package umap | BSD-3-Clause | Package umap-learn 0.6.0; its installed LICENSE.txt is the BSD 3-Clause License (Leland McInnes). Imported, not copied. |
| 2 data files (.gz) in data/ | CC-BY-SA-4.0 AND MIT | cedict.txt.gz is CC-CEDICT with its own header (MDBG, CC-BY-SA-4.0); jieba-dict.txt.gz is jieba's dict.txt (Sun Junyi, MIT, licence in data/jieba-LICENSE.txt). Both credited in THIRD-PARTY.md; CC-BY-SA requires attribution and share-alike for the data. |
