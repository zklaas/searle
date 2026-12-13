"""The room's machinery: one local LLM (Aya) used two ways.

* states(): hidden-state vectors for every token of a text (embedding mode).
  Contextual vectors use "echo" prompting: the text is written twice and the
  vectors are read from the second copy, so every symbol has seen the whole
  sentence even though the model only looks left.
* generate_json(): schema-constrained generation (the room's written output).

A single llama.cpp context does both: llama_set_embeddings() switches it.
Before loading, memory_check() refuses a model that would not fit, so the
VM never runs out of memory.
"""
import ctypes
import glob
import json
import os
import sys
import re
import threading

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS_DIR = os.path.join(os.path.dirname(HERE), "models")

MODEL_PAGE = "https://huggingface.co/CohereLabs/tiny-aya-global-GGUF"
MODEL_FILE = "tiny-aya-global-q4_k_m.gguf"
NO_MODEL_TEXT = (
    "Searle does not include a model. Download Tiny Aya Global (Q4_K_M GGUF, "
    "about 2.1 GB) from Cohere Labs: {url}\n"
    "and put the .gguf file in models/. The model is licensed separately by "
    "Cohere under CC-BY-NC 4.0 and Cohere's acceptable-use policy "
    "(non-commercial use only); it is not covered by Searle's licence. "
    "Without a model, Searle still works as a dictionary.")


def no_model_text(url=MODEL_PAGE):
    return NO_MODEL_TEXT.format(url=url)


N_CTX = 4096          # KV cache for Tiny Aya
N_BATCH = 256         # bounds the per-batch output buffer
RUNTIME_MB = 1500     # KV + compute + output buffers + Qt/UMAP, measured roughly
MARGIN_MB = 500       # left free for the desktop
# Two threads: on a VirtualBox VM, more starves the virtual network card and
# the desktop (dropped connections, frozen VM, 2026-12-06).
DEFAULT_THREADS = int(os.environ.get("SEARLE_THREADS", "2"))

ECHO_JOIN = "\nAgain: "

KNOWN = {
    "tiny-aya-global": "Tiny Aya Global 3.35B (Cohere, CC-BY-NC)",
}


def model_files():
    """[(path, display name, size MB)] for every .gguf in models/, biggest first."""
    out = []
    for p in glob.glob(os.path.join(MODELS_DIR, "*.gguf")):
        base = os.path.basename(p)
        name = base
        for key, label in KNOWN.items():
            if base.lower().startswith(key):
                quant = base[len(key):].strip("-_.").replace(".gguf", "")
                name = f"{label} [{quant}]"
        out.append((p, name, os.path.getsize(p) // (1024 * 1024)))
    out.sort(key=lambda t: -t[2])
    return out


def mem_available_mb():
    """Memory a new program can use now, in MB (0 if it can't be told)."""
    if os.name == "nt":
        import ctypes

        class MEMORYSTATUSEX(ctypes.Structure):
            _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong),
                        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
                        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
                        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
                        ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]
        st = MEMORYSTATUSEX()
        st.dwLength = ctypes.sizeof(st)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(st)):
            return st.ullAvailPhys // (1024 * 1024)
        return 0
    if sys.platform == "darwin":
        return _mac_available_mb()
    with open("/proc/meminfo") as fh:
        for line in fh:
            if line.startswith("MemAvailable:"):
                return int(line.split()[1]) // 1024
    return 0


def _mac_available_mb(vm_stat_text=None):
    """macOS has no MemAvailable: free + inactive + speculative + purgeable pages
    (what the system hands to a new program without swapping), from vm_stat."""
    import re
    import subprocess
    if vm_stat_text is None:
        try:
            vm_stat_text = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=10).stdout
        except (OSError, subprocess.SubprocessError):
            return 0
    m = re.search(r"page size of (\d+) bytes", vm_stat_text)
    page = int(m.group(1)) if m else 4096
    pages = 0
    for key in ("Pages free", "Pages inactive", "Pages speculative", "Pages purgeable"):
        m = re.search(re.escape(key) + r":\s+(\d+)", vm_stat_text)
        if m:
            pages += int(m.group(1))
    return pages * page // (1024 * 1024)


def memory_check(path):
    """(ok, needed MB, available MB) for loading this model now."""
    need = os.path.getsize(path) // (1024 * 1024) + RUNTIME_MB + MARGIN_MB
    have = mem_available_mb()
    return have >= need, need, have


def default_model():
    """The biggest model that fits in memory right now, else None."""
    for path, _name, _mb in model_files():
        if memory_check(path)[0]:
            return path
    return None


def salvage(raw):
    """Recover the complete string fields of a JSON answer that was cut off."""
    out = {}
    for m in re.finditer(r'"(literal|translation|context|how_ambiguous|sense_here|why|'
                         r'translation_in_sentence)"\s*:\s*"((?:[^"\\]|\\.)*)"', raw):
        try:
            out.setdefault(m.group(1), json.loads('"' + m.group(2) + '"'))
        except json.JSONDecodeError:
            pass
    rules = re.findall(r'\{\s*"symbols"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"rule"\s*:\s*"((?:[^"\\]|\\.)*)"'
                       r'\s*,\s*"english"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}', raw)
    if rules:
        out["rules"] = [{"symbols": a, "rule": b, "english": c} for a, b, c in rules]
    pairs = re.findall(r'\{\s*"en"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"zh"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}', raw)
    if pairs:
        out["alignment"] = [{"en": e, "zh": z} for e, z in pairs]
    steps = re.findall(r'\{\s*"symbol"\s*:\s*"((?:[^"\\]|\\.)*)"\s*,\s*"effect"\s*:\s*"((?:[^"\\]|\\.)*)"\s*\}', raw)
    if steps:
        out["steps"] = [{"symbol": a, "effect": b} for a, b in steps]
    return out


class NotEnoughMemory(RuntimeError):
    pass


class Engine:
    def __init__(self, path, threads=None):
        ok, need, have = memory_check(path)
        if not ok:
            raise NotEnoughMemory(
                f"{os.path.basename(path)} needs about {need/1024:.1f} GB free; "
                f"only {have/1024:.1f} GB is available.  Close other programs or "
                "choose a smaller model.")
        import llama_cpp
        self.lc = llama_cpp
        self.path = path
        self.name = os.path.basename(path)
        self.lock = threading.Lock()
        self.llm = llama_cpp.Llama(
            model_path=path, n_ctx=N_CTX, n_batch=N_BATCH, n_ubatch=N_BATCH,
            n_threads=threads or DEFAULT_THREADS,
            embedding=True, pooling_type=llama_cpp.LLAMA_POOLING_TYPE_NONE,
            use_mmap=True, use_mlock=False, verbose=False)
        self.ctx = self.llm._ctx.ctx
        self.n_embd = self.llm.n_embd()
        self.n_layer = llama_cpp.llama_model_n_layer(self.llm._model.model)
        # Final-layer output.  (llama.cpp's per-layer read-out aborts the
        # process for Cohere models, so it is not used.)
        self.layer = None

    # ------------------------------------------------------------ vectors
    @property
    def layer_name(self):
        return f"final layer of {self.n_layer}"

    def _pieces(self, text, spans):
        """Tokenize text symbol by symbol: every span (and every gap between
        spans) is tokenized on its own, so no token straddles two symbols.
        Returns (tokens, [token index list per span])."""
        cuts = sorted({0, len(text)} | {p for ab in spans for p in ab})
        toks, owner = [], {}
        for a, b in zip(cuts, cuts[1:]):
            if a == b:
                continue
            t = self.llm.tokenize(text[a:b].encode("utf-8"), add_bos=False)
            owner[(a, b)] = list(range(len(toks), len(toks) + len(t)))
            toks.extend(t)
        per_span = []
        for a, b in spans:
            idx = []
            for (x, y), ids in owner.items():
                if x >= a and y <= b:
                    idx.extend(ids)
            per_span.append(sorted(idx))
        return toks, per_span

    def _prepare(self, text, spans, echo):
        """Token list for one job and, per span, the token rows to average.

        echo=True: 'TEXT\nAgain: TEXT' and read the second copy, so each
        symbol has seen the whole text.  echo=False: just BOS + TEXT."""
        body, per_span = self._pieces(text, spans)
        if not echo:
            head = [self.llm.token_bos()]
            return head + body, [[len(head) + i for i in ids] for ids in per_span]
        head = [self.llm.token_bos()] + body + self.llm.tokenize(
            ECHO_JOIN.encode("utf-8"), add_bos=False)
        return head + body, [[len(head) + i for i in ids] for ids in per_span]

    def _run(self, groups):
        """Decode packed sequences; return the [n_tok, n_embd] rows."""
        lc = self.lc
        lc.llama_set_embeddings(self.ctx, True)
        self.llm._ctx.kv_cache_clear()
        self.llm._batch.reset()
        used = 0
        for seq, toks in enumerate(groups):
            self.llm._batch.add_sequence(toks, seq, True)
            used += len(toks)
        self.llm._ctx.decode(self.llm._batch)
        ptr = lc.llama_get_embeddings(self.ctx)
        arr = np.ctypeslib.as_array(ptr, shape=(used * self.n_embd,))
        out = arr.reshape(used, self.n_embd).astype(np.float32).copy()
        self.llm._batch.reset()
        self.llm._ctx.kv_cache_clear()
        return out

    def _run_long(self, toks):
        """One sequence longer than a batch: decode it in chunks."""
        lc = self.lc
        lc.llama_set_embeddings(self.ctx, True)
        self.llm._ctx.kv_cache_clear()
        rows = []
        for start in range(0, len(toks), N_BATCH):
            chunk = toks[start:start + N_BATCH]
            self.llm._batch.set_batch(batch=chunk, n_past=start, logits_all=True)
            self.llm._ctx.decode(self.llm._batch)
            ptr = lc.llama_get_embeddings(self.ctx)
            arr = np.ctypeslib.as_array(ptr, shape=(len(chunk) * self.n_embd,))
            rows.append(arr.reshape(len(chunk), self.n_embd).astype(np.float32).copy())
        self.llm._ctx.kv_cache_clear()
        return np.vstack(rows)

    def vectors(self, jobs, echo=True):
        """jobs = [(text, [(start, end), ...])] -> [array (n_spans, n_embd)].

        Short jobs are packed several to a decode (one sequence each)."""
        prepared = [self._prepare(t, sp, echo) for t, sp in jobs]
        results = [None] * len(prepared)
        i = 0
        while i < len(prepared):
            toks, per = prepared[i]
            if len(toks) > N_BATCH:
                if len(toks) > N_CTX:
                    raise ValueError("selection too long: choose a shorter passage")
                with self.lock:
                    rows = self._run_long(toks)
                results[i] = self._pool(rows, per)
                i += 1
                continue
            group, used = [], 0
            while i < len(prepared) and used + len(prepared[i][0]) <= N_BATCH:
                group.append(i)
                used += len(prepared[i][0])
                i += 1
            with self.lock:
                rows = self._run([prepared[k][0] for k in group])
            r = 0
            for k in group:
                n = len(prepared[k][0])
                results[k] = self._pool(rows[r:r + n], prepared[k][1])
                r += n
        return results

    def _pool(self, rows, per_span):
        out = []
        for ids in per_span:
            out.append(rows[ids].mean(axis=0) if ids else np.zeros(self.n_embd, np.float32))
        return np.vstack(out) if out else np.zeros((0, self.n_embd), np.float32)

    def echo_vectors(self, text, spans):
        return self.vectors([(text, spans)], echo=True)[0]

    def item_vectors(self, items):
        """Static vectors: each item on its own, no context."""
        res = self.vectors([(w, [(0, len(w))]) for w in items], echo=False)
        return np.vstack([r[0] for r in res]) if res else np.zeros((0, self.n_embd))

    # -------------------------------------------------------- generation
    def generate_json(self, system, user, schema, max_tokens=900,
                      on_text=None, cancel=None):
        """Chat completion constrained to schema; returns the parsed dict."""
        lc = self.lc
        # never ask for more than the context window can still hold
        try:
            n_prompt = len(self.llm.tokenize((system + "\n" + user).encode("utf-8"), add_bos=True)) + 40
        except Exception:
            n_prompt = 0
        room_left = N_CTX - n_prompt - 16
        if room_left < 120:
            raise ValueError(f"The selection is too long for the model's context window "
                             f"({n_prompt} of {N_CTX} tokens used by the question).  Select less text.")
        max_tokens = min(max_tokens, room_left)
        with self.lock:
            lc.llama_set_embeddings(self.ctx, False)
            self.llm._ctx.kv_cache_clear()
            self.llm.reset()
            try:
                stream = self.llm.create_chat_completion(
                    messages=[{"role": "system", "content": system},
                              {"role": "user", "content": user}],
                    response_format={"type": "json_object", "schema": schema},
                    temperature=0.2, max_tokens=max_tokens, stream=True)
                text = []
                for chunk in stream:
                    if cancel is not None and cancel():
                        break
                    delta = chunk["choices"][0]["delta"].get("content") or ""
                    if delta:
                        text.append(delta)
                        if on_text:
                            on_text("".join(text))
            finally:
                self.llm.reset()
                self.llm._ctx.kv_cache_clear()
                lc.llama_set_embeddings(self.ctx, True)
        raw = "".join(text)
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            out = salvage(raw)
            out["_raw"] = raw
            out["_cut"] = True
            return out

    def close(self):
        try:
            self.llm.close()
        except Exception:
            pass
