# Searle on macOS

## What you need

- **Python 3.10 or newer**, from [python.org](https://www.python.org/downloads/macos/) or Homebrew
  (`brew install python@3.13`).
- **This Searle folder**, copied anywhere you like, for example `Documents/Searle-app`
  (without git: **Code ▸ Download ZIP** on the project's GitHub page, then unzip it).
- **The model, which you download separately.** Searle does not include a model. Download
  Tiny Aya Global (Q4_K_M GGUF, about 2.1 GB, the file `tiny-aya-global-q4_k_m.gguf`) from Cohere Labs:
  <https://huggingface.co/CohereLabs/tiny-aya-global-GGUF>
  and put the .gguf file in Searle's `models` folder. The model is licensed separately by Cohere under
  CC-BY-NC 4.0 and Cohere's acceptable-use policy (non-commercial use only); it is not covered by
  Searle's licence. Without a model, Searle still works as a dictionary.
- **About 4 GB of free memory** to open the room with Tiny Aya (Searle checks before loading it).
- **On an Intel Mac only:** Apple's command-line tools (`xcode-select --install`), because
  llama-cpp-python is built from source there. Apple-silicon Macs get a prebuilt copy.
- For **Claude as the writer** (optional, much faster than Tiny Aya writing):
  - **Docker Desktop**, from [docker.com](https://docs.docker.com/desktop/setup/install/mac-install/)
    or Homebrew (`brew install --cask docker`). Open it once after installing, so it can finish
    setting up.
  - **A Claude account** (Pro, Max, Team or Enterprise).

## Install

In **Terminal**, go to the Searle folder and run:

```
bash install-macos.sh
```

It doesn't need administrator rights. It installs PyQt6, NumPy, UMAP and llama-cpp-python into a
`.venv` folder inside Searle, adds a `searle` command in `~/.local/bin`, installs
`claude-searle-docker` (the container Claude writes in) beside it, and puts **Searle** in
`~/Applications`, so it opens from Launchpad, Spotlight or the Dock. At the end it says whether the
model or Docker Desktop are still missing.

## First start

Open Searle from Launchpad, or type `searle` in Terminal.

- **Opening the room:** choose the model in the toolbar and press **Open the room**. The first time,
  the room is built (the lexicon and worked examples are embedded and the maps fitted): about
  15 minutes, once. Progress is saved if you stop.
- **Entering the room** is ⌘Return (Ctrl+Return on Linux and Windows).
- **Signing in to Claude:** **Sign in…** in the toolbar shows a sign-in link and a box for the code
  the page gives you. The sign-in is saved for Searle only.
- **Docker Desktop** has to be running for Claude to write; Searle starts it if it isn't. The first
  Claude translation builds Searle's container, which takes a few minutes.
- **Where things are kept:** settings, your text and built rooms in
  `~/Library/Application Support/Searle`, the container's sign-in and settings in
  `~/Library/Application Support/claude-searle-docker`.
- **First launch warning:** if macOS says the app can't be checked, right-click Searle in
  Applications and choose **Open**.

## From the command line

```
searle                          the window
searle models                   which models fit in memory now
searle analyse 我吃了饭了。      the analysis as JSON
claude-searle-docker --selftest check the container's protections one by one (needs Docker Desktop)
```

If something doesn't work, please write to zklaastest-testing@yahoo.com.
