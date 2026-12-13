# Searle on Windows

## What you need

- **64-bit Python 3.10 or newer.** If you don't have it, type this in **PowerShell**:
  `winget install --id Python.Python.3.13 -e --scope user`
- **This Searle folder**, copied anywhere you like, for example `Documents\Searle-app`
  (without git: **Code ▸ Download ZIP** on the project's GitHub page, then unzip it).
- **The model, which you download separately.** Searle does not include a model. Download
  Tiny Aya Global (Q4_K_M GGUF, about 2.1 GB, the file `tiny-aya-global-q4_k_m.gguf`) from Cohere Labs:
  <https://huggingface.co/CohereLabs/tiny-aya-global-GGUF>
  and put the .gguf file in Searle's `models` folder. The model is licensed separately by Cohere under
  CC-BY-NC 4.0 and Cohere's acceptable-use policy (non-commercial use only); it is not covered by
  Searle's licence. Without a model, Searle still works as a dictionary.
- **About 4 GB of free memory** to open the room with Tiny Aya (Searle checks before loading it).
- For **Claude as the writer** (optional, much faster than Tiny Aya writing):
  - **Docker Desktop**. In **PowerShell**: `winget install --id Docker.DockerDesktop -e`, or download
    it from [docker.com](https://docs.docker.com/desktop/setup/install/windows-install/).
  - **WSL2** (the Windows Subsystem for Linux, version 2). **Docker Desktop on Windows depends on it**:
    Docker's containers run inside WSL2. Docker Desktop's installer sets it up; if it doesn't, type
    `wsl --install` in PowerShell and restart Windows. WSL2 needs Windows 10 (version 22H2) or
    Windows 11, with virtualization switched on.
  - **A Claude account** (Pro, Max, Team or Enterprise).

## Install

In **PowerShell**, go to the Searle folder and run:

```
powershell -ExecutionPolicy Bypass -File install.ps1
```

It doesn't need administrator rights. It installs PyQt6, NumPy, UMAP and llama-cpp-python (a
prebuilt copy, so no compiler is needed) into a `.venv` folder inside Searle, adds a `searle` command,
installs `claude-searle-docker` (the container Claude writes in), and puts **Searle** in the Start
menu. At the end it says whether the model, Docker Desktop or WSL2 are still missing.

If it reports that llama-cpp-python does not load, install the Microsoft Visual C++ Redistributable
(`winget install --id Microsoft.VCRedist.2015+.x64 -e`) and start Searle again.

## First start

Open Searle from the Start menu, or type `searle` in a **new** PowerShell or Command Prompt window.

- **Opening the room:** choose the model in the toolbar and press **Open the room**. The first time,
  the room is built (the lexicon and worked examples are embedded and the maps fitted): about
  15 minutes, once. Progress is saved if you stop.
- **Signing in to Claude:** **Sign in…** in the toolbar opens a Claude window. In it, press Enter to
  choose your Claude account, open the link it shows in your browser, approve, paste the code the
  page gives you back into the Claude window, press Enter, then type `/exit` and press Enter. The
  sign-in is saved for Searle only.
- **Docker Desktop** has to be running for Claude to write; Searle starts it if it isn't. The first
  Claude translation builds Searle's container, which takes a few minutes.
- **Where things are kept:** settings and your text in `%APPDATA%\Searle`, built rooms in
  `%LOCALAPPDATA%\Searle`, the container's sign-in and settings in `%APPDATA%\claude-searle-docker`
  and `%LOCALAPPDATA%\claude-searle-docker`.
- If Docker Desktop reports a WSL problem, type `wsl --update` in PowerShell and start it again.

## From the command line

```
searle                          the window
searle models                   which models fit in memory now
searle analyse 我吃了饭了。      the analysis as JSON
claude-searle-docker --selftest check the container's protections one by one (needs Docker Desktop)
```

If something doesn't work, please write to zklaastest-testing@yahoo.com.
