# claude-searle-docker

Searle's own copy of claude-docker: Claude Code in a locked-down Docker container, used as the
**Claude writer** in Searle's Chinese Room. Forked 2026-12-07 and maintained here; it does not
depend on, or share anything with, any other claude-docker install or application. It has its own
images (`claude-searle-docker:latest`, `claude-searle-docker-proxy:latest`), settings
(`~/.config/claude-searle-docker`), sign-in, sessions and held memory
(`~/.local/share/claude-searle-docker`), and its own default folder (`~/Documents/Searle`).

What a translation can do: nothing but answer. Searle passes an empty folder (read-only), the
session has no tools at all, reaches only Anthropic (through a proxy container), and runs under a
policy it cannot change (no hooks, no MCP servers, no connectors). It runs headless:

    claude-searle-docker --translate DIR --prompt-file PROMPT [--brief-file BRIEF] [--model NAME]

prints Claude Code's `stream-json` (one JSON object a line) on stdout and everything else on stderr.

    claude-searle-docker --serve DIR [--brief-file BRIEF] [--model NAME]

keeps one container running for Searle: `{"type":"serve_ready"}` when it is up; each stdin line
naming a prompt file runs a fresh, separate `claude -p` inside it (same limits as `--translate`),
ending with `{"type":"serve_done","rc":N}`; `cancel` stops the request in progress; end of stdin
or SIGTERM ends the session (sign-in saved, containers removed).

    bash install.sh                   # install the launcher and build files
    claude-searle-docker --rebuild    # build the two images (Searle's first Claude translation does this)
    claude-searle-docker --selftest   # check each protection
    claude-searle-docker --help       # everything else

The `--translate` mode: claude -p with `--tools ""` (no tools; Bash, Write, Edit, Read, Glob, Grep,
WebFetch, WebSearch and subagents denied as well), at most 2 turns, no transcript kept, not added to
the --resume list.

On Windows (Docker Desktop, which needs WSL2) and macOS (Docker Desktop), Searle's `install.ps1`
and `install-macos.sh` install the launcher with `python claude-searle-docker --install`. Its
settings and sign-in then live in `%APPDATA%\claude-searle-docker` and
`%LOCALAPPDATA%\claude-searle-docker` on Windows, and in
`~/Library/Application Support/claude-searle-docker` on macOS. The Claude window (`--gui`) is
Linux only; Searle doesn't use it.
