"""The room: rulebook + dictionary + vectors -> evidence -> English.

Evidence for which instruction a symbol gives comes from two neighbourhoods:

* the CONTEXT map: contextual vectors of the labelled symbols in the worked
  examples (data/exemplars.txt).  A symbol in the user's text is placed among
  them; its neighbours vote for a use (aspect.perfective, modal.change, ...).
  This is what separates verb-了 from sentence-final 了.
* the LEXICON map: each symbol of data/lexicon.txt on its own.  Neighbours
  here say what *kind* of symbol it is, ignoring the sentence.  The symbol's
  own entry is left out, so the verdict comes from neighbours, not identity.

Votes are weighted by UMAP's own fuzzy-membership strength: for the k nearest
neighbours (cosine distance d), w = exp(-(d - rho) / sigma), with rho and
sigma calibrated exactly as UMAP does (umap.umap_.smooth_knn_dist).  The 2-D
pictures are UMAP embeddings of the same vectors.
"""
import hashlib
import os
import pickle
from dataclasses import dataclass, field

import numpy as np

from . import rulebook as rb
from .cedict import DATA, split_sentences

from .paths import DATA_DIR

CACHE_DIR = str(DATA_DIR)
K = 15


def pid_alive(pid):
    """Is process pid still running?  (On Windows os.kill(pid, 0) would END it.)"""
    if os.name == "nt":
        import ctypes
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)          # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k.GetExitCodeProcess(h, ctypes.byref(code))
        k.CloseHandle(h)
        return bool(ok) and code.value == 259          # STILL_ACTIVE
    try:
        os.kill(pid, 0)
    except (ProcessLookupError, PermissionError):     # another user's process: not a Searle build
        return False
    return True


def _unit(m):
    n = np.linalg.norm(m, axis=-1, keepdims=True)
    return m / np.maximum(n, 1e-8)


def membership(dists, k=K):
    """UMAP fuzzy membership strengths for one point's sorted kNN distances."""
    from umap.umap_ import smooth_knn_dist
    d = np.asarray(dists, np.float32)[None, :]
    sigmas, rhos = smooth_knn_dist(d, float(len(dists)))
    w = np.exp(-np.maximum(d[0] - rhos[0], 0.0) / max(sigmas[0], 1e-6))
    return w


@dataclass
class Space:
    """Labelled reference vectors, centred and normalised, with a UMAP."""
    forms: list
    labels: list
    notes: list              # sentence for exemplars, gloss for lexicon
    raw: np.ndarray
    mean: np.ndarray = None
    unit: np.ndarray = None
    pca: np.ndarray = None   # (dims, 50) projection
    umap: object = None
    xy: np.ndarray = None

    def prepare(self):
        self.mean = self.raw.mean(axis=0)
        self.unit = _unit(self.raw - self.mean)

    def query_unit(self, vecs):
        return _unit(np.atleast_2d(vecs) - self.mean)

    def neighbours(self, vec, k=K, exclude_form=None):
        """[(index, cosine, weight)] for the k nearest references."""
        q = self.query_unit(vec)[0]
        cos = self.unit @ q
        if exclude_form is not None:
            cos = np.where(np.array(self.forms) == exclude_form, -2.0, cos)
        idx = np.argsort(-cos)[:k]
        w = membership(1.0 - cos[idx], k)
        return [(int(i), float(cos[i]), float(wi)) for i, wi in zip(idx, w)]

    def vote(self, nbrs, fine=True):
        tally = {}
        for i, _c, w in nbrs:
            lab = self.labels[i] if fine else rb.category_of(self.labels[i])
            tally[lab] = tally.get(lab, 0.0) + w
        total = sum(tally.values()) or 1.0
        return sorted(((lab, v / total) for lab, v in tally.items()), key=lambda t: -t[1])

    def fit_map(self, seed=7):
        import umap
        x = self.unit
        u, s, vt = np.linalg.svd(x, full_matrices=False)
        self.pca = vt[:50].T
        z = x @ self.pca
        self.umap = umap.UMAP(n_neighbors=K, min_dist=0.15, metric="cosine",
                              random_state=seed, low_memory=True)
        self.xy = self.umap.fit_transform(z)

    def place(self, vecs):
        if self.umap is None or len(vecs) == 0:
            return np.zeros((len(vecs), 2))
        return self.umap.transform(self.query_unit(vecs) @ self.pca)

    def loo_accuracy(self, fine=False):
        """Leave-one-form-out kNN accuracy: how well the map separates kinds."""
        hits = 0
        for i in range(len(self.forms)):
            cos = self.unit @ self.unit[i]
            cos = np.where(np.array(self.forms) == self.forms[i], -2.0, cos)
            idx = np.argsort(-cos)[:K]
            w = membership(1.0 - cos[idx])
            tally = {}
            for j, wj in zip(idx, w):
                lab = self.labels[j] if fine else rb.category_of(self.labels[j])
                tally[lab] = tally.get(lab, 0.0) + wj
            want = self.labels[i] if fine else rb.category_of(self.labels[i])
            hits += max(tally, key=tally.get) == want
        return hits / max(len(self.forms), 1)


# ------------------------------------------------------------------ build
def _data_hash():
    h = hashlib.sha1()
    for name in ("lexicon.txt", "exemplars.txt"):
        with open(os.path.join(DATA, name), "rb") as fh:
            h.update(fh.read())
    from .cedict import SEGMENTER_VERSION
    if SEGMENTER_VERSION > 1:            # rooms built by another segmenter rebuild
        h.update(f"segmenter {SEGMENTER_VERSION}".encode())
    return h.hexdigest()[:10]


def cache_path(engine):
    return cache_path_for(engine.path)


def cache_path_for(model_path):
    base = os.path.splitext(os.path.basename(model_path))[0]
    return os.path.join(CACHE_DIR, f"room-{base}-Lfinal-{_data_hash()}.pkl")


def room_built(model_path):
    return os.path.exists(cache_path_for(model_path))


def exemplar_segments(cedict, text, marks, legacy=False):
    """Segments of an exemplar sentence; each marked span is one symbol."""
    from .cedict import Segment

    def shifted(piece, off):
        segs = cedict.segment(piece, legacy=legacy)
        for s in segs:
            s.start += off
            s.end += off
        return segs

    out, pos = [], 0
    for a, b, _lab in sorted(marks):
        if a > pos:
            out.extend(shifted(text[pos:a], pos))
        out.append(Segment(text[a:b], a, b, cedict.lookup(text[a:b])))
        pos = b
    if pos < len(text):
        out.extend(shifted(text[pos:], pos))
    return out


class Room:
    ENGLISH_PROBES = 120   # English glosses embedded to centre English vectors

    def __init__(self, engine, cedict):
        self.engine = engine
        self.cedict = cedict
        self.writer = None      # None = Tiny Aya writes the English too
        self.lexicon = None     # Space
        self.context = None     # Space
        self.english_mean = None
        self.zh_static_mean = None
        self.stats = {}

    # ---------------------------------------------------------- building
    def load_or_build(self, progress=None, cancel=None):
        path = cache_path(self.engine)
        if os.path.exists(path):
            with open(path, "rb") as fh:
                st = pickle.load(fh)
            self.__dict__.update({k: st[k] for k in
                                  ("lexicon", "context", "english_mean", "stats")})
            self.warm_up()
            return "loaded"
        lock = path + ".building"
        os.makedirs(CACHE_DIR, exist_ok=True)
        if os.path.exists(lock):
            try:
                pid = int(open(lock).read().strip())
                if not pid_alive(pid):
                    raise ProcessLookupError(pid)
                raise RuntimeError(
                    f"This room is already being built by another Searle (process {pid}).  "
                    "Two builds at once would double the memory use: wait for it to finish.")
            except (ValueError, ProcessLookupError, PermissionError):
                pass                     # stale lock
        with open(lock, "w") as fh:
            fh.write(str(os.getpid()))
        try:
            self.build(progress, cancel)
        finally:
            try:
                os.remove(lock)
            except OSError:
                pass
        if cancel and cancel():
            return "cancelled"
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(path + ".tmp", "wb") as fh:
            pickle.dump({"lexicon": self.lexicon, "context": self.context,
                         "english_mean": self.english_mean, "stats": self.stats}, fh)
        os.replace(path + ".tmp", path)
        return "built"

    def build(self, progress=None, cancel=None):
        say = progress or (lambda *a: None)
        eng = self.engine
        lex = rb.load_lexicon()
        exemplars = rb.load_exemplars()
        # Vector store per model: survives edits to the lexicon / worked
        # examples, so a rebuild embeds only what is new.
        partial = os.path.join(CACHE_DIR, "vectors-" + os.path.splitext(eng.name)[0] + ".pkl")
        old_partial = os.path.join(CACHE_DIR, "partial-" + os.path.basename(cache_path(eng)))
        if not os.path.exists(partial) and os.path.exists(old_partial):
            os.replace(old_partial, partial)
        done = {}
        if os.path.exists(partial):
            with open(partial, "rb") as fh:
                done = pickle.load(fh)

        def checkpoint():
            os.makedirs(CACHE_DIR, exist_ok=True)
            with open(partial + ".tmp", "wb") as fh:
                pickle.dump(done, fh)
            os.replace(partial + ".tmp", partial)

        # 1. lexicon: every symbol on its own
        jobs = [w for w, _ in lex if ("lex", w) not in done]
        total = len(lex) + len(exemplars) + self.ENGLISH_PROBES
        n_done = len(lex) - len(jobs)
        for i in range(0, len(jobs), 48):
            if cancel and cancel():
                checkpoint()
                return
            chunk = jobs[i:i + 48]
            for w, v in zip(chunk, eng.item_vectors(chunk)):
                done[("lex", w)] = v
            n_done += len(chunk)
            say(n_done, total, f"Lexicon: {chunk[-1]}")
            if i % 120 == 0:
                checkpoint()
        # 2. exemplars: every labelled symbol in its sentence
        rows = []
        ex_jobs = []
        lexlab = dict(lex)

        def labelled(text, marks, legacy=False):
            mark_at = {(a, b): lab for a, b, lab in marks}
            keep = []
            for s in exemplar_segments(self.cedict, text, marks, legacy):
                if s.is_punct:
                    continue
                lab = mark_at.get((s.start, s.end))
                if lab is None and s.text not in rb.AMBIGUOUS:
                    lab = lexlab.get(s.text)
                if lab:
                    keep.append((s, lab))
            return keep

        # Vectors are keyed by sentence AND its symbols' spans, so a change of
        # segmentation never pairs old vectors with new symbols.  Vectors kept
        # under the sentence alone (segmenter 1) are reused where spans agree.
        def ex_key(t, k):
            return ("ex", t, tuple((s.start, s.end) for s, _ in k))

        for text, marks in exemplars:
            keep = labelled(text, marks)
            if keep:
                ex_jobs.append((text, keep))
                key = ex_key(text, keep)
                old = done.get(("ex", text))
                if key not in done and old is not None and len(old) == len(keep):
                    if ex_key(text, labelled(text, marks, legacy=True)) == key:
                        done[key] = old
        todo = [(t, k) for t, k in ex_jobs if ex_key(t, k) not in done]
        n_done = len(lex) + (len(ex_jobs) - len(todo))
        for i in range(0, len(todo), 6):
            if cancel and cancel():
                checkpoint()
                return
            chunk = todo[i:i + 6]
            vecs = eng.vectors([(t, [(s.start, s.end) for s, _ in k]) for t, k in chunk])
            for (t, k), v in zip(chunk, vecs):
                done[ex_key(t, k)] = v
            n_done += len(chunk)
            say(n_done, total, f"Worked examples: {chunk[-1][0]}")
            checkpoint()
        for t, keep in ex_jobs:
            v = done[ex_key(t, keep)]
            for (s, lab), vec in zip(keep, v):
                rows.append((s.text, lab, t, vec))
        # 3. English probes, to centre English vectors for the cross-lingual matrix
        glosses = []
        for w, _ in lex:
            for e in self.cedict.lookup(w)[:1]:
                g = e.senses[0].split(";")[0].strip()
                if g and not g.startswith("(") and len(g) < 25:
                    glosses.append(g)
            if len(glosses) >= self.ENGLISH_PROBES:
                break
        ejobs = [g for g in glosses if ("en", g) not in done]
        for i in range(0, len(ejobs), 48):
            if cancel and cancel():
                checkpoint()
                return
            chunk = ejobs[i:i + 48]
            for g, v in zip(chunk, eng.item_vectors(chunk)):
                done[("en", g)] = v
            say(len(lex) + len(exemplars) + i + len(chunk), total, f"English probes: {chunk[-1]}")
        checkpoint()
        self.english_mean = np.mean([done[("en", g)] for g in glosses], axis=0)

        say(total, total, "Fitting the UMAP maps (several minutes; no progress to show)")
        gloss = {}
        for w, _ in lex:
            ent = self.cedict.lookup(w)
            gloss[w] = ent[0].senses[0] if ent else ""
        self.lexicon = Space([w for w, _ in lex], [l for _, l in lex],
                             [gloss[w] for w, _ in lex],
                             np.vstack([done[("lex", w)] for w, _ in lex]))
        self.context = Space([r[0] for r in rows], [r[1] for r in rows],
                             [r[2] for r in rows], np.vstack([r[3] for r in rows]))
        for name, sp in (("lexicon", self.lexicon), ("context", self.context)):
            sp.prepare()
            say(total, total, f"Fitting the UMAP {name} map (several minutes; no progress to show)")
            sp.fit_map()
        say(total, total, "Scoring how well the neighbourhoods separate kinds")
        self.stats = {
            "lexicon_items": len(lex), "context_tokens": len(rows),
            "lexicon_loo_category": self.lexicon.loo_accuracy(False),
            "context_loo_use": self.context.loo_accuracy(True),
            "context_loo_category": self.context.loo_accuracy(False),
            "layer": eng.layer_name, "model": eng.name,
        }

    def warm_up(self):
        """Compile UMAP's placement code now, so the first selection does
        not pay for it."""
        for sp in (self.lexicon, self.context):
            try:
                sp.place(sp.raw[:2])
            except Exception:
                pass
        try:
            membership([0.1, 0.2, 0.3])
        except Exception:
            pass

    # ---------------------------------------------------------- analysis
    def analyse(self, full_text, a, b, emit=None, cancel=None, llm=True):
        """Analyse full_text[a:b]; emit(stage, analysis) after each stage."""
        from .analysis import Analysis
        an = Analysis.start(self, full_text, a, b)
        emit = emit or (lambda *x: None)
        emit("lexical", an)
        if cancel and cancel():
            return an
        an.compute_vectors(self)
        emit("instructions", an)
        if not llm or (cancel and cancel()):
            return an
        an.ask_room(self, emit, cancel)
        emit("done", an)
        return an
