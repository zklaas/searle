"""Claude as the room's writer, through Searle's own claude-searle-docker.

Tiny Aya still reads the symbols (every vector, cosine matrix and UMAP map comes
from it).  Only the last step, "apply the cards and write the English", can go to
Claude instead.  One request is one headless run of Searle's launcher:

    claude-searle-docker --translate EMPTY_FOLDER --prompt-file P --brief-file B [--model M]

The folder is empty and read-only, the session has no tools, and the network
reaches Anthropic only.  Claude Code's stream-json comes back on stdout.

Everything here belongs to Searle alone: its own launcher, images, sign-in
(~/.local/share/claude-searle-docker on Linux) and request folders
(~/.local/share/searle/claude).  Linux uses Docker Engine; Windows (with WSL2)
and macOS use Docker Desktop.  Windows has no pseudo-terminal, so its sign-in
runs in a console window of its own (ConsoleSession).
"""
from __future__ import annotations

import json
import os
import re
import select
import shutil
import signal
import struct
import subprocess
import threading
import sys
import time
from pathlib import Path

from .engine import salvage
from .paths import DATA_DIR, MACOS, WINDOWS

LAUNCHER = "claude-searle-docker"
HOME = Path.home()
HERE = Path(__file__).resolve().parent


def _launcher_data():
    """The launcher's data folder: the same place it uses itself (its _folders())."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / LAUNCHER
    if MACOS:
        return HOME / "Library" / "Application Support" / LAUNCHER / "Data"
    return HOME / ".local" / "share" / LAUNCHER


LAUNCHER_DATA = _launcher_data()
CREDS = LAUNCHER_DATA / "credentials.json"
DATA = DATA_DIR / "claude"
REQUESTS = DATA / "requests"
WORKSPACE = DATA / "room"          # always empty: Claude has nothing to read
SIGNIN_DIR = DATA / "signin"

MODELS = [("", "Claude (the launcher's default)"),
          ("sonnet", "Claude Sonnet"),
          ("opus", "Claude Opus"),
          ("haiku", "Claude Haiku")]


# ---------------------------------------------------------------- set-up state
def bin_dir():
    """Where the launcher is installed (as its own --install puts it)."""
    if WINDOWS:
        return Path(os.environ.get("LOCALAPPDATA") or HOME / "AppData" / "Local") / "Programs" / "Searle" / "bin"
    return HOME / ".local" / "bin"


def _extend_path():
    """Add the folders holding `docker` and the launcher to PATH, for this process and
    what it starts.  An app opened from the macOS Finder gets only /usr/bin:/bin:..."""
    if WINDOWS:
        extra = [Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "resources" / "bin"]
    elif MACOS:
        extra = [Path("/usr/local/bin"), Path("/opt/homebrew/bin"), HOME / ".docker" / "bin",
                 Path("/Applications/Docker.app/Contents/Resources/bin")]
    else:
        extra = []
    have = os.environ.get("PATH", "").split(os.pathsep)
    add = [str(p) for p in [bin_dir(), *extra] if p.is_dir() and str(p) not in have]
    if add:
        os.environ["PATH"] = os.pathsep.join(add + [h for h in have if h])


_extend_path()


def launcher():
    """The installed launcher script, or None."""
    q = bin_dir() / LAUNCHER
    if WINDOWS or MACOS:
        return str(q) if q.is_file() else None
    p = shutil.which(LAUNCHER)
    if p:
        return p
    return str(q) if q.exists() else None


def launcher_argv():
    """How to start the launcher, or None.  On Windows and macOS it runs with this
    Python: Windows can't run a script by its #! line, and an app opened from the
    Finder may find no python3 (or only Apple's stub)."""
    exe = launcher()
    if not exe:
        return None
    return [sys.executable, exe] if WINDOWS or MACOS else [exe]


def install_hint():
    if WINDOWS:
        return 'powershell -ExecutionPolicy Bypass -File "%s"' % (HERE.parent / "install.ps1")
    if MACOS:
        return 'bash "%s"' % (HERE.parent / "install-macos.sh")
    return f"bash {HERE.parent / LAUNCHER / 'install.sh'}"


def docker_hint():
    """What to install for Docker, or '' when the docker command is there."""
    if shutil.which("docker"):
        return ""
    if WINDOWS:
        return ("Docker Desktop is not installed.  Claude runs in Searle's own container: "
                "https://docs.docker.com/desktop/setup/install/windows-install/ "
                "(it needs WSL2, which its installer sets up).")
    if MACOS:
        return ("Docker Desktop is not installed.  Claude runs in Searle's own container: "
                "https://docs.docker.com/desktop/setup/install/mac-install/")
    return ("Docker is not installed.  Claude runs in Searle's own container: "
            "sudo apt install -y docker.io && sudo usermod -aG docker $USER (then log in again).")


def unavailable():
    """Why Claude can't write here, or None."""
    if not launcher():
        return f"{LAUNCHER} is not installed.  Run:\n\n{install_hint()}"
    return docker_hint() or None


# Start the launcher without a console window on Windows (Searle runs under
# pythonw there), and in its own process group elsewhere (so it can be stopped whole).
DETACH = ({"creationflags": 0x08000000 | 0x00000200}     # CREATE_NO_WINDOW | NEW_PROCESS_GROUP
          if WINDOWS else {"start_new_session": True})


def terminate(proc):
    """Ask the launcher to stop (it saves the sign-in and removes its containers on
    SIGTERM; on Windows there is no SIGTERM, so the containers go at its next start)."""
    try:
        if WINDOWS:
            proc.terminate()
        else:
            os.killpg(proc.pid, signal.SIGTERM)
    except OSError:
        pass


def signin_expiry():
    try:
        o = json.loads(CREDS.read_text(encoding="utf-8")).get("claudeAiOauth", {})
        return o.get("expiresAt", 0) / 1000
    except (OSError, ValueError):
        return 0.0


def signin_state():
    """('ok'|'renews'|'expired'|'none', text)."""
    try:
        o = json.loads(CREDS.read_text(encoding="utf-8")).get("claudeAiOauth", {})
    except (OSError, ValueError):
        return "none", "Not signed in to Claude"
    exp, now = o.get("expiresAt", 0) / 1000, time.time()
    if not exp or exp > now:
        return "ok", "Signed in to Claude"
    if o.get("refreshToken") and now - exp < 14 * 86400:
        return "renews", "Signed in to Claude (renews when used)"
    return "expired", "Claude sign-in may need renewing"


def needs_signin(text):
    return bool(re.search(r"(?i)not logged in|please run /login|invalid api key|oauth token has expired|"
                          r"authentication_error|login expired|credit balance", text or ""))


# ---------------------------------------------------------------- the stream
class StreamParser:
    """Feed stdout lines of Claude Code's stream-json; read .text, .done, .error."""

    def __init__(self):
        self.text = ""
        self.done = False
        self.error = ""
        self.cost = None
        self.model = ""

    def feed(self, line):
        line = line.strip()
        if not line.startswith("{"):
            return False
        try:
            o = json.loads(line)
        except ValueError:
            return False
        typ = o.get("type")
        if typ == "system" and o.get("subtype") == "init":
            self.model = o.get("model", "")
            return False
        if typ == "stream_event":
            ev = o.get("event", {})
            if ev.get("type") == "message_start":
                self.text = ""
            elif ev.get("type") == "content_block_delta" and ev.get("delta", {}).get("type") == "text_delta":
                self.text += ev["delta"].get("text", "")
                return True
            return False
        if typ == "assistant":
            content = o.get("message", {}).get("content", []) or []
            full = "".join(c.get("text", "") for c in content if c.get("type") == "text")
            if full and len(full) >= len(self.text):
                self.text = full
                return True
            return False
        if typ == "result":
            self.done = True
            self.cost = o.get("total_cost_usd")
            res = o.get("result") or ""
            if o.get("is_error") or o.get("subtype", "success") != "success":
                self.error = res or o.get("subtype", "error")
            elif res.strip():
                self.text = res.strip()
            return True
        return False


def extract_json(text):
    """The JSON object in Claude's answer (fences and stray words allowed)."""
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        o = json.loads(t)
        if isinstance(o, dict):
            return o
    except ValueError:
        pass
    a, b = t.find("{"), t.rfind("}")
    if a >= 0 and b > a:
        try:
            o = json.loads(t[a:b + 1])
            if isinstance(o, dict):
                return o
        except ValueError:
            pass
    out = salvage(t)
    out["_raw"] = text
    out["_cut"] = True
    return out


BRIEF = """# You are the writer in Searle's Chinese Room

Searle is a translator modelled on John Searle's Chinese Room.  A program has already
segmented the Chinese, looked every word up in a dictionary, and chosen an instruction
card for each grammatical symbol from cosine-similarity and UMAP evidence.  Your job is
the last step: apply those cards and write the English.

- Your whole reply is parsed by the program.  Reply with ONE JSON object and nothing
  else: no Markdown fence, no preamble, no comment after it.
- Follow the JSON Schema you are given (field names, types, required fields).
- Keep each rule short; never explain grammar at length.
- Write in English.
"""


# ---------------------------------------------------------------- the writer
class ClaudeWriter:
    """Same generate_json() as engine.Engine, answered by Claude in Docker.

    Searle's container is kept running while the writer is in use
    (claude-searle-docker --serve): each request is a fresh, separate claude -p
    inside it, so only the first one pays for starting the container."""

    def __init__(self, model=""):
        self.model = model
        self.server = None
        self.lock = threading.Lock()       # one request at a time
        self.err_tail = []
        self.last_cost = None
        self.last_model = ""

    @property
    def name(self):
        return dict(MODELS).get(self.model, f"Claude ({self.model})")

    # ------------------------------------------------------------ the server
    def _alive(self):
        return self.server is not None and self.server.poll() is None

    def _start(self, timeout=900):
        """Start the kept-running container; returns once it is ready (the first
        time ever, the images are built first: minutes)."""
        why = unavailable()
        if why:
            raise RuntimeError(why)
        DATA.mkdir(parents=True, exist_ok=True)
        WORKSPACE.mkdir(parents=True, exist_ok=True)
        (DATA / "brief.md").write_text(BRIEF, encoding="utf-8")
        argv = [*launcher_argv(), "--serve", str(WORKSPACE), "--brief-file", str(DATA / "brief.md")]
        if self.model:
            argv += ["--model", self.model]
        self.err_tail = []
        self.server = subprocess.Popen(argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, text=True, bufsize=1,
                                       encoding="utf-8", errors="replace", **DETACH)

        def read_err(fh, tail=self.err_tail):
            for line in fh:
                tail.append(line)
                del tail[:-40]
        threading.Thread(target=read_err, args=(self.server.stderr,), daemon=True).start()
        end = time.time() + timeout
        for line in self.server.stdout:
            if line.startswith("{") and '"serve_ready"' in line:
                return
            if time.time() > end:
                break
        msg = "".join(self.err_tail).strip()[-800:] or "the container did not start"
        self.close()
        raise RuntimeError("Claude's container could not start: " + msg)

    def warm(self):
        """Start the container ahead of the first request (call off the GUI thread)."""
        with self.lock:
            if not self._alive():
                self._start()

    def close(self):
        """End the container (the launcher saves the sign-in and removes it)."""
        srv, self.server = self.server, None
        if srv is None:
            return
        try:
            srv.stdin.close()
        except OSError:
            pass
        try:
            srv.wait(timeout=30)
        except subprocess.TimeoutExpired:
            terminate(srv)
            try:
                srv.wait(timeout=30)
            except subprocess.TimeoutExpired:
                pass

    def stop(self):
        """Stop the request in progress; the container stays up."""
        if self._alive():
            try:
                self.server.stdin.write("cancel\n")
                self.server.stdin.flush()
            except OSError:
                pass

    # ------------------------------------------------------------ a request
    def _request(self, system, user, schema):
        REQUESTS.mkdir(parents=True, exist_ok=True)
        os.chmod(REQUESTS, 0o700)
        d = REQUESTS / (time.strftime("%Y%m%d-%H%M%S") + f"-{os.getpid()}-{int(time.time() * 1000) % 1000:03d}")
        d.mkdir()
        prompt = (f"{system}\n\n{user}\n\nAnswer with one JSON object that matches this JSON Schema:\n"
                  + json.dumps(schema, ensure_ascii=False) + "\n")
        (d / "prompt.md").write_text(prompt, encoding="utf-8")
        for old in sorted(REQUESTS.iterdir())[:-20]:
            shutil.rmtree(old, ignore_errors=True)
        return d / "prompt.md"

    def generate_json(self, system, user, schema, max_tokens=900, on_text=None, cancel=None):
        with self.lock:
            for attempt in (1, 2):
                if not self._alive():
                    self._start()
                try:
                    return self._ask(self._request(system, user, schema), on_text, cancel)
                except BrokenPipeError:
                    self.close()           # the container went away: start a new one once
                    if attempt == 2:
                        raise RuntimeError("Claude's container stopped unexpectedly.")

    def _ask(self, prompt_path, on_text, cancel):
        srv = self.server
        srv.stdin.write(f"{prompt_path}\n")
        srv.stdin.flush()
        parser = StreamParser()
        cancelled = False
        rc = None
        for line in srv.stdout:
            if cancel is not None and cancel() and not cancelled:
                cancelled = True
                self.stop()
            if line.startswith("{") and '"serve_done"' in line:
                try:
                    rc = json.loads(line).get("rc")
                except ValueError:
                    rc = -1
                break
            if parser.feed(line) and on_text and not parser.done and not cancelled:
                on_text(parser.text)
        else:
            raise BrokenPipeError
        self.last_cost, self.last_model = parser.cost, parser.model
        if cancelled or (cancel is not None and cancel()):
            return {}
        if parser.error or not parser.text.strip():
            msg = parser.error or "".join(self.err_tail).strip()[-800:] or f"Claude gave no answer (rc {rc})."
            if needs_signin(msg):
                self.close()               # a new sign-in needs a new container
                raise RuntimeError("Claude needs signing in: use 'Sign in…' in the toolbar.")
            raise RuntimeError("Claude could not answer: " + msg)
        if on_text:
            on_text(parser.text)
        return extract_json(parser.text)


# ---------------------------------------------------------------- sign-in
_ANSI = re.compile(rb"\x1b\[[0-9;?<>=]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(\x07|\x1b\\)|\x1b[()][A-Z0-9]|\x1b[=>78]")


def _clean(b):
    return _ANSI.sub(b"", b).decode("utf-8", "replace").replace("\r", "")


class SigninSession:
    """Sign in to Claude for Searle's container, through a pseudo-terminal.
    Methods block; run them off the GUI thread."""

    def __init__(self, log=print):
        self.log = log
        self.proc = None
        self.fd = None
        self.buf = b""

    def _read(self, seconds, until=None):
        start = len(self.buf)
        end = time.time() + seconds
        while time.time() < end:
            if self.proc.poll() is not None:
                break
            r, _, _ = select.select([self.fd], [], [], 0.3)
            if r:
                try:
                    self.buf += os.read(self.fd, 65536)
                except OSError:
                    break
                if until:
                    txt = _clean(self.buf[start:])
                    m = re.search(until, txt, re.S) or re.search(until, re.sub(r"[ \t]+", "", txt), re.S)
                    if m:
                        return m.group(0)
        return None

    def recent(self, n=600):
        return _clean(self.buf)[-n:]

    def start(self):
        """Start Claude on /login; return the sign-in link."""
        import fcntl
        import pty
        import termios
        argv = launcher_argv()
        if not argv:
            raise RuntimeError(unavailable())
        SIGNIN_DIR.mkdir(parents=True, exist_ok=True)
        (SIGNIN_DIR / "prompt.md").write_text("/login\n", encoding="utf-8")
        master, slave = pty.openpty()
        fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack("HHHH", 50, 1000, 0, 0))
        env = dict(os.environ, COLUMNS="1000", LINES="50", TERM="xterm-256color")
        self.proc = subprocess.Popen(
            [*argv, str(SIGNIN_DIR), "--prompt-file", str(SIGNIN_DIR / "prompt.md")],
            stdin=slave, stdout=slave, stderr=slave, env=env, start_new_session=True,
            cwd=str(SIGNIN_DIR))
        os.close(slave)
        self.fd = master
        self.log("Starting Claude (about 20 seconds)…")
        end = time.time() + 150
        while True:
            hit = self._read(max(5, end - time.time()),
                             r"(?i)select ?login ?method|login ?method|choose ?the ?text ?style|press ?enter")
            if not hit:
                raise RuntimeError("Claude did not reach its sign-in screen:\n" + self.recent())
            if "method" in hit.lower():
                break
            self._read(1)
            os.write(self.fd, b"\r")
            if time.time() > end:
                raise RuntimeError("Claude did not reach its sign-in screen:\n" + self.recent())
        self.log("Choosing your Claude account…")
        os.write(self.fd, b"\r")
        link = self._read(40, r"https://\S*oauth/authorize\?[^\s]+")
        if not link:
            raise RuntimeError("No sign-in link appeared:\n" + self.recent())
        return link

    def _session_creds(self, since):
        """The running session's new sign-in file, written the moment Claude
        accepts the code (the launcher copies it to CREDS when the session ends)."""
        for f in (LAUNCHER_DATA / "run").glob("*/config/.credentials.json"):
            try:
                if f.stat().st_mtime >= since and f.stat().st_size > 0:
                    return f
            except OSError:
                pass
        return None

    def finish(self, code):
        """Give Claude the code, wait until it is accepted, end the session so the
        launcher saves the sign-in, and judge by the saved sign-in."""
        before = signin_expiry()
        t0 = time.time() - 1
        # The code, then Enter as a separate keypress: text arriving with its Enter
        # in one piece reads as a paste and is never submitted.
        self._keys(code.strip().encode(), 1.0)
        self._keys(b"\r", 0.5)
        self.log("Checking the code with Claude…")
        accepted, bad, pressed = None, None, 1
        end = time.time() + 90
        while time.time() < end and self.proc.poll() is None:
            hit = self._read(1.5, r"(?i)invalid code|invalid_grant|oauth error|failed to|"
                                  r"login successful|logged in")
            if self._session_creds(t0):
                accepted = True
                break
            if hit and re.search(r"(?i)invalid|oauth error|failed", hit):
                bad = hit
                break
            # still on the code prompt after a while: Enter once more
            if pressed < 3 and time.time() - t0 > 12 * pressed:
                pressed += 1
                self._keys(b"\r", 0.3)
        screen = self.recent(400)
        if accepted:
            self.log("Signed in.  Saving the sign-in…")
            self._read(2)
            self._keys(b"\r", 0.5)          # "Press Enter to continue", if shown
        self._quit()
        state, text = signin_state()
        if state in ("ok", "renews") and signin_expiry() > before:
            return True, text
        if state == "ok":
            return True, text + " (it was already current)"
        if bad:
            why = ("Claude did not accept the code.  Codes work once and only for a few minutes: "
                   "close this window and start again.")
        elif accepted:
            why = "Claude accepted the code, but the sign-in was not saved."
        else:
            why = "Claude did not confirm the sign-in within 90 seconds."
        return False, why + "\n\nLast thing Claude showed:\n" + screen

    def _keys(self, data, pause=0.6):
        try:
            os.write(self.fd, data)
        except OSError:
            return
        self._read(pause)

    def _wait_exit(self, seconds):
        """Wait for the session to end, reading its output meanwhile: an unread
        pseudo-terminal fills up, and Claude, blocked writing to it, never acts on
        /exit (the slow "Saving the sign-in…" fixed 2026-12-07)."""
        end = time.time() + seconds
        while time.time() < end:
            if self.proc.poll() is not None:
                return True
            self._read(0.5)
        return self.proc.poll() is not None

    def _quit(self):
        """End Claude so the launcher saves the sign-in: /exit, then Ctrl+C twice,
        then SIGTERM to the launcher (which also saves it as it cleans up)."""
        if not self.proc or self.proc.poll() is not None:
            return
        self.log("Closing Claude…")
        self._keys(b"\x1b")                     # out of any menu
        self._keys(b"\x15", 0.3)                # clear the prompt line (Ctrl+U)
        self._keys(b"/exit", 0.8)
        self._keys(b"\r", 0.3)
        if self._wait_exit(10):
            return
        self._keys(b"\x03", 0.8)                # Ctrl+C twice: Claude Code's own quit
        self._keys(b"\x03", 0.3)
        if self._wait_exit(8):
            return
        self.log("Stopping Claude's container…")
        terminate(self.proc)
        self._wait_exit(30)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self._quit()
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None


class ConsoleSession:
    """Windows: the sign-in in a console window of its own (no pseudo-terminal to
    drive it through).  start() opens it; wait() blocks until it closes and says
    whether a newer sign-in was saved."""

    def __init__(self, log=print):
        self.log = log
        self.proc = None
        self.before = 0.0

    def start(self):
        argv = launcher_argv()
        if not argv:
            raise RuntimeError(unavailable())
        # The Start-menu shortcut runs Searle with pythonw, which has no console;
        # the sign-in needs one to show Claude in, so use python.exe.
        console_py = os.path.join(os.path.dirname(argv[0]), "python.exe")
        if os.path.basename(argv[0]).lower() == "pythonw.exe" and os.path.isfile(console_py):
            argv = [console_py, *argv[1:]]
        SIGNIN_DIR.mkdir(parents=True, exist_ok=True)
        (SIGNIN_DIR / "prompt.md").write_text("/login\n", encoding="utf-8")
        self.before = signin_expiry()
        self.proc = subprocess.Popen(
            [*argv, str(SIGNIN_DIR.resolve()), "--prompt-file", str((SIGNIN_DIR / "prompt.md").resolve())],
            cwd=str(SIGNIN_DIR), creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))

    def wait(self):
        self.proc.wait()
        state, text = signin_state()
        if state in ("ok", "renews") and signin_expiry() > self.before:
            return True, text
        if state == "ok":
            return True, text + " (it was already current)"
        return False, ("The sign-in was not saved.  Sign in again, and when the Claude window says "
                       "you are signed in, type /exit and press Enter there (closing the window "
                       "with its X does not save the sign-in).")

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()


CONSOLE = WINDOWS          # sign in through ConsoleSession instead of SigninSession
