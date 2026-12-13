# Searle

<!-- classifier:ai-notice -->
> **Vibe-coded:** made by Zachary Klaas with Claude (an artificial intelligence system made by Anthropic) writing the code. See the AI disclosure in [LICENSE](LICENSE).

A Chinese Room you can watch.  Named for John Searle (1932–2025), whose 1980
thought experiment imagined a person with no Chinese who answers Chinese
questions by following a rulebook about the *shapes* of the symbols.

Paste hanzi (simplified or traditional) into the left pane, select a word, a
sentence or a paragraph, and press **Enter the room** (Ctrl+Return; ⌘Return on
a Mac).  With no selection, the sentence at the cursor is used.

Searle runs on Linux, Windows and macOS.

## AI in Searle

Searle is built on AI, and the room you watch is mostly AI at work:

* **Tiny Aya** (Cohere Labs' 3.35-billion-parameter language model, run on
  your own machine) reads the symbols.  Every vector, cosine matrix and
  neighbourhood map comes from its internal states, so which rule card fires
  for a symbol rests on Tiny Aya's reading.  It can also write the English.
* **Claude** (Anthropic), if you choose it as the writer, applies the cards
  and writes the English.  The selection and the room's cards are sent to
  Anthropic.
* **UMAP**, a machine-learning method, draws the neighbourhood maps and
  weights the votes.

Not AI: the dictionary (CC-CEDICT), word segmentation (jieba word frequencies
plus fixed rules), the position checks, pinyin and bopomofo.  Without a model,
Searle uses only these, as a dictionary.

Searle's code, rule cards, lexicon and worked examples were written with
Claude (Anthropic's AI), at the direction of a person who reviewed them.

## Install

Searle does not include a model: see **Models and memory** below for the
download.  Then, in the Searle folder (without git: **Code ▸ Download ZIP** on
the project's GitHub page, then unzip it):

* **Linux**, in a terminal: `bash install.sh`
* **Windows**, in PowerShell: `powershell -ExecutionPolicy Bypass -File install.ps1`
  (details: [WINDOWS.md](WINDOWS.md))
* **macOS**, in Terminal: `bash install-macos.sh` (details: [MACOS.md](MACOS.md))

Each installer makes a `.venv` in the Searle folder with PyQt6, NumPy, UMAP and
llama-cpp-python, adds a `searle` command and a menu entry (Start menu,
Launchpad), and installs `claude-searle-docker` for Claude as the writer.
Claude as the writer also needs Docker (Docker Desktop on Windows and macOS;
on Windows that needs WSL2) and a Claude account.

## What the room shows

| Level | Word | Sentence | Paragraph |
|---|---|---|---|
| 1 Lexical meaning (CC-CEDICT, every sense) | main | yes | instruction symbols only |
| 2 Instructions + evidence | if a particle | yes | yes |
| 3 Syntactic alignment | – | literal gloss + English-order alignment | per-sentence gloss |
| 4 Semantic meaning | the sentence it sits in | yes | yes |
| 5 Context | the host sentence | tentative | topic, referents, register, links |

**Instructions.**  Every symbol gets a rule card from `app/rulebook.py`:
final/modal particles (吗 呢 吧 啊 啦 嘛 sentence-final 了 是…的), aspect
particles (verb-了 着 过 在/正在 起来 下去), structural particles (的 地 得 之
所 把 被 们 似的 连), and other function words (prepositions, negators, question
words, classifiers, locatives).  Which card fires is decided by evidence, not by
the shape alone (了 has two cards, 的 three):

* **Context map**: the symbol's contextual vector (Aya hidden state, read
  from an "echo" copy of the sentence so it has seen the whole sentence) is
  compared by cosine with the labelled symbols in `data/exemplars.txt`.
* **Lexicon map**: the symbol on its own, compared with `data/lexicon.txt`,
  leaving its own entry out.
* Votes are weighted by **UMAP's fuzzy membership strength**
  (`umap.umap_.smooth_knn_dist`), and both maps are drawn as UMAP embeddings
  in the Neighbourhoods tab, with edges to the neighbours.
* A **position check** (sentence-final, after a verb, before a verb) is shown
  alongside, and the symbol each instruction **binds to** is its most similar
  content symbol in the cosine matrix.

The fired cards are then given to the room's **writer**, which must apply
them and report an English-order alignment, the rules it applied, the
translation and (for a passage) the context.  Tiny Aya always reads the
symbols; the writer is chosen in the toolbar:

* **Tiny Aya (local)**: private, but slow on a small machine (2-4 minutes a
  sentence on a 2-thread VM).
* **Claude** (default model, Sonnet, Opus or Haiku): fast, through Searle's
  own locked-down container, `claude-searle-docker` (in this folder).  The
  selection and the room's cards are sent to Anthropic; nothing else.  Its
  session has no tools, an empty read-only folder, and network access to
  Anthropic only.  The installers above install it; sign
  in from the toolbar (Sign in…); the first Claude translation builds the
  two images (about 5 minutes).  While Claude is the writer, Searle keeps its
  container running (`--serve`), so each sentence is a fresh request without
  the container's start-up: about 5-8 s of writing.  The container ends when
  Searle closes.  Its images, settings and sign-in belong to Searle alone.  The **Cosine** tab shows the symbol × symbol
matrix and a Chinese × English matrix (each language centred on its own mean)
with the room's alignment boxed.

The Room tab's tiles keep the selection's punctuation in place (dashed tiles,
each saying what it does: clause break, list comma, quote, end of sentence…),
and each sentence of a passage starts a new row.

Pinyin and bopomofo are off by default; switch either on in the toolbar.

## Models and memory

Searle does not include a model.  Download Tiny Aya Global (Q4_K_M GGUF,
`tiny-aya-global-q4_k_m.gguf`, about 2.1 GB) from Cohere Labs:
https://huggingface.co/CohereLabs/tiny-aya-global-GGUF
and put the .gguf file in `models/`.  The model is licensed separately by
Cohere under CC-BY-NC 4.0 and Cohere's acceptable-use policy (non-commercial
use only); it is not covered by Searle's licence.  Without a model, Searle
still works as a dictionary.  Searle
checks free memory before loading and refuses a model that would not fit
(file size + 1.7 GB).  The first time a model opens the room is built: the
lexicon and worked examples are embedded and the UMAP maps fitted (minutes on
a CPU; progress is saved and resumes).  The result is cached in
`~/.local/share/searle/` (Windows: `%LOCALAPPDATA%\Searle`; macOS:
`~/Library/Application Support/Searle`).  Settings and your text are in
`~/.config/searle/` (Windows: `%APPDATA%\Searle`; macOS: the same folder as
the rooms).

## Command line

    searle                      the window
    searle models               which models fit in memory now
    searle analyse 我吃了饭了。  the analysis as JSON
    searle analyse --claude sonnet 我吃了饭了。   ... with Claude writing

If something doesn't work, please write to zklaastest-testing@yahoo.com.
