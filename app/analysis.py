"""One trip through the room for a selection of text.

Stages:
  1. lexical      dictionary segmentation and every sense (no model needed)
  2. instructions vectors -> neighbourhood votes -> which card fires, what it
                  binds to, cosine matrix, map positions
  3. the room's written answer: Aya applies the fired cards and reports
                  literal gloss, English-order alignment, steps, translation,
                  context; then a Chinese x English cosine matrix.
"""
from dataclasses import dataclass, field

import numpy as np

from . import rulebook as rb
from .cedict import SENTENCE_END, split_sentences

PARTICLE_FAMILIES = ("particle", "function")


@dataclass
class Symbol:
    seg: object                  # cedict.Segment, offsets within an.vec_text
    focus: bool = True           # inside the user's selection
    static_nbrs: list = field(default_factory=list)
    static_vote: list = field(default_factory=list)
    ctx_nbrs: list = field(default_factory=list)
    ctx_vote: list = field(default_factory=list)       # fine labels
    ctx_vote_cat: list = field(default_factory=list)   # categories
    label: str = ""
    card: object = None
    card_scores: list = field(default_factory=list)    # [(card, score)]
    position: dict = field(default_factory=dict)
    position_note: str = ""
    binds_to: tuple = None       # (symbol index, cosine)
    ctx_xy: tuple = None
    lex_xy: tuple = None

    @property
    def text(self):
        return self.seg.text

    @property
    def family(self):
        return rb.family(self.label)

    @property
    def is_instruction(self):
        return self.family in PARTICLE_FAMILIES

    def reading(self):
        if self.card is not None and self.card.reading and self.text in self.card.zh:
            return self.card.reading
        r = self.seg.readings()
        return r[0] if r else ""


@dataclass
class Analysis:
    full_text: str
    sel_start: int
    sel_end: int
    selection: str
    scope: str                   # word | sentence | paragraph
    vec_text: str                # text whose symbols are vectorised
    vec_offset: int              # vec_text's offset in full_text
    sentences: list              # (start, end) within vec_text
    symbols: list                # [Symbol] (punctuation excluded)
    context_before: str = ""
    context_after: str = ""
    sim: np.ndarray = None       # symbols x symbols contextual cosine
    cross: np.ndarray = None     # symbols x English chunks
    english_chunks: list = field(default_factory=list)
    answer: dict = field(default_factory=dict)
    stream_text: str = ""
    error: str = ""
    timings: dict = field(default_factory=dict)
    model: str = ""
    writer: str = ""          # who wrote the English: Tiny Aya or Claude

    # ------------------------------------------------------------ stage 1
    @classmethod
    def start(cls, room, full_text, a, b):
        while a < b and full_text[a].isspace():
            a += 1
        while b > a and full_text[b - 1].isspace():
            b -= 1
        sel = full_text[a:b]
        segs = [s for s in room.cedict.segment(sel) if not s.is_punct]
        sents = split_sentences(sel)
        if len(segs) <= 1:
            scope = "word"
        elif len(sents) > 1:
            scope = "paragraph"
        else:
            scope = "sentence"

        all_sents = split_sentences(full_text)
        if scope == "word":
            host = next(((s, e) for s, e in all_sents if s <= a < e), (a, b))
            vt, off = full_text[host[0]:host[1]], host[0]
        else:
            vt, off = sel, a
        before = after = ""
        # Surrounding sentences are read only for a passage selection; a single
        # sentence is translated on its own, and a word inside its sentence.
        first = next((i for i, (s, e) in enumerate(all_sents) if e > off), None)
        last = next((i for i, (s, e) in enumerate(all_sents) if e >= off + len(vt)), None)
        if first is not None and first > 0:
            before = "".join(full_text[s:e] for s, e in all_sents[max(0, first - 2):first])
        if last is not None:
            after = "".join(full_text[s:e] for s, e in all_sents[last + 1:last + 2])

        symbols = []
        for s in room.cedict.segment(vt):
            if s.is_punct:
                continue
            focus = (off + s.start < b) and (off + s.end > a)
            symbols.append(Symbol(s, focus))
        if scope != "paragraph":
            before = after = ""
        return cls(full_text, a, b, sel, scope, vt, off, split_sentences(vt) or [(0, len(vt))],
                   symbols, before[-300:], after[:200], model=room.engine.name)

    # ------------------------------------------------------------ stage 2
    def compute_vectors(self, room):
        import time
        t0 = time.time()
        self._compute_vectors(room, t0)

    def _compute_vectors(self, room, t0):
        import time
        eng = room.engine
        syms = self.symbols
        if not syms:
            return
        # contextual: each sentence echoed on its own
        C = np.zeros((len(syms), eng.n_embd), np.float32)
        jobs, owners = [], []
        for s0, e0 in self.sentences:
            idx = [i for i, y in enumerate(syms) if y.seg.start >= s0 and y.seg.end <= e0]
            if not idx:
                continue
            jobs.append((self.vec_text[s0:e0],
                         [(syms[i].seg.start - s0, syms[i].seg.end - s0) for i in idx]))
            owners.append(idx)
        for idx, vecs in zip(owners, eng.vectors(jobs, echo=True)):
            C[idx] = vecs
        # static: each symbol alone
        uniq = sorted({y.text for y in syms})
        S_u = dict(zip(uniq, eng.item_vectors(uniq)))
        S = np.vstack([S_u[y.text] for y in syms])

        ctx, lex = room.context, room.lexicon
        for i, y in enumerate(syms):
            y.ctx_nbrs = ctx.neighbours(C[i])
            y.ctx_vote = ctx.vote(y.ctx_nbrs, fine=True)
            y.ctx_vote_cat = ctx.vote(y.ctx_nbrs, fine=False)
            y.static_nbrs = lex.neighbours(S[i], exclude_form=y.text)
            y.static_vote = lex.vote(y.static_nbrs, fine=False)
            self._choose_card(y)

        # positions (needs every symbol's category first)
        for i, y in enumerate(syms):
            self._position(i)

        self.timings["vectors"] = time.time() - t0
        t1 = time.time()
        U = ctx.query_unit(C)
        self.sim = U @ U.T
        for i, y in enumerate(syms):
            if y.is_instruction:
                best, bc = None, -2.0
                for j in range(len(syms)):
                    if j != i and not syms[j].is_instruction and self.sim[i, j] > bc:
                        best, bc = j, float(self.sim[i, j])
                if best is None:
                    for j in range(len(syms)):
                        if j != i and self.sim[i, j] > bc:
                            best, bc = j, float(self.sim[i, j])
                y.binds_to = (best, bc) if best is not None else None
        try:
            cxy = ctx.place(C)
            lxy = lex.place(S)
            for i, y in enumerate(syms):
                y.ctx_xy = tuple(map(float, cxy[i]))
                y.lex_xy = tuple(map(float, lxy[i]))
        except Exception:
            pass
        self._S = S
        self.timings["maps"] = time.time() - t1

    def _choose_card(self, y):
        fine = dict(y.ctx_vote)
        cat_ctx = dict(y.ctx_vote_cat)
        cat_static = dict(y.static_vote)
        combined = {c: 0.65 * cat_ctx.get(c, 0) + 0.35 * cat_static.get(c, 0)
                    for c in set(cat_ctx) | set(cat_static)}
        cat = max(combined, key=combined.get) if combined else "noun"
        cards = rb.cards_for(y.text)
        scored = []
        for c in cards:
            score = fine.get(c.label, 0.0) + 0.5 * combined.get(c.category, 0.0)
            scored.append((c, score))
        scored.sort(key=lambda t: -t[1])
        y.card_scores = scored
        if scored and scored[0][1] >= 0.15:
            y.card = scored[0][0]
            y.label = y.card.label
        else:
            y.card = rb.GENERAL.get(cat)
            y.label = cat

    def _position(self, i):
        syms = self.symbols
        y = syms[i]
        nxt = syms[i + 1] if i + 1 < len(syms) else None
        prv = syms[i - 1] if i > 0 else None
        tail = self.vec_text[y.seg.end:(nxt.seg.start if nxt else len(self.vec_text))]
        final = nxt is None or any(ch in SENTENCE_END for ch in tail) or \
            (nxt is not None and rb.category_of(nxt.label) == "modal" and
             any(ch in SENTENCE_END for ch in self.vec_text[nxt.seg.end:nxt.seg.end + 2]))
        verbish = ("verb", "adjective")
        after_verb = prv is not None and rb.category_of(prv.label) in verbish
        before_verb = nxt is not None and rb.category_of(nxt.label) in verbish + ("aspect",)
        sent_end = next((e for st, e in self.sentences if st <= y.seg.start < e), len(self.vec_text))
        verb_later = any(rb.category_of(z.label) in verbish for z in syms[i + 1:]
                         if z.seg.start < sent_end)
        # a name: joined by a title, a proper noun, or a lone surname character
        after_name = prv is not None and (
            bool(getattr(prv.seg, "name_for", "")) or
            (prv.seg.entries and all(e.proper for e in prv.seg.entries)) or
            (len(prv.text) == 1 and any(s.startswith("surname") for _p, s in prv.seg.senses(None))))
        y.position = {"final": final, "after_verb": after_verb, "before_verb": before_verb,
                      "verb_later": verb_later, "after_name": after_name}
        if y.card is not None and y.card.where:
            ok = y.position.get(y.card.where)
            where = {"final": "at the end of the clause", "after_verb": "after a verb",
                     "before_verb": "before a verb",
                     "verb_later": "with a verb later in the clause",
                     "after_name": "straight after a name"}[y.card.where]
            y.position_note = (f"position check: {where} ✓" if ok else
                               f"position check: card expects it {where}; here it is not ✗")

    # ------------------------------------------------------------ stage 3
    def instructions(self):
        return [y for y in self.symbols if y.focus and y.is_instruction]

    def ask_room(self, room, emit=None, cancel=None):
        import time
        t0 = time.time()
        try:
            self._ask_room(room, emit, cancel)
        finally:
            self.timings["writing"] = time.time() - t0

    def _ask_room(self, room, emit=None, cancel=None):
        # Tiny Aya (room.engine) reads the symbols; the English may be written by
        # Claude instead (room.writer, see claude_writer.py).
        eng = getattr(room, "writer", None) or room.engine
        self.writer = eng.name
        prompt, schema, max_tokens = self._prompt()

        def on_text(t):
            self.stream_text = t
            if emit:
                emit("stream", self)

        try:
            self.answer = eng.generate_json(SYSTEM, prompt, schema, max_tokens,
                                            on_text=on_text, cancel=cancel)
            key = "translation_in_sentence" if self.scope == "word" else "translation"
            if not (cancel and cancel()) and not str(self.answer.get(key, "")).strip():
                if emit:
                    emit("stream", self)
                short = eng.generate_json(
                    SYSTEM, prompt.split("\nTasks:")[0] + "\nTask: write only the final natural English "
                    "translation, applying the instruction cards.",
                    {"type": "object", "properties": {"translation": {"type": "string"}},
                     "required": ["translation"]}, 300, cancel=cancel)
                if short.get("translation"):
                    self.answer[key] = short["translation"]
                    self.answer["_fallback"] = True
        except Exception as exc:          # model errors must not kill the GUI
            self.error = str(exc)
            return
        if self.scope == "sentence" and isinstance(self.answer.get("alignment"), list):
            self._cross_matrix(room)

    def _cross_matrix(self, room):
        chunks = [c for c in self.answer["alignment"]
                  if isinstance(c, dict) and c.get("en", "").strip()]
        self.english_chunks = chunks
        if not chunks or not self.symbols:
            return
        eng = room.engine
        E = eng.item_vectors([c["en"].strip() for c in chunks])
        def unit(m):
            return m / np.maximum(np.linalg.norm(m, axis=1, keepdims=True), 1e-8)
        Z = unit(self._S - room.lexicon.mean)
        Eu = unit(E - room.english_mean)
        self.cross = Z @ Eu.T

    def _prompt(self):
        """The question put to the model: compact cards in, short rules out."""
        syms = self.symbols
        para = self.scope == "paragraph"
        lines = []
        import re as _re
        for y in syms:
            if y.is_instruction and y.card:
                g = rb.tile_caption(y.label) or y.card.name
            else:
                ss = y.seg.senses(2)
                g = "; ".join(_re.sub(r"\([^)]*\)", "", s).split(";")[0].strip() for _p, s in ss) or (
                    "a name" if getattr(y.seg, "name_for", "") else "?")
            lines.append(f"{y.text}={g[:40]}")
        cards = []
        for y in syms:
            if y.focus and y.is_instruction and y.card:
                cards.append(f"- {y.text}: {y.card.name}: {rb.tile_caption(y.label) or y.card.english[:60]}")
        cats = []
        for cat in sorted({rb.category_of(y.label) for y in syms if y.focus}):
            info = rb.CATEGORIES.get(cat)
            if info and info[1] == "content":
                cats.append(f"- {info[0]}: {info[3].split('.  ')[1] if '.  ' in info[3] else info[3]}")
        ctx = ""
        if self.context_before or self.context_after:
            ctx = (f"\nSurrounding text: before: {self.context_before or '-'} | "
                   f"after: {self.context_after or '-'}\n")
        rule_item = {"type": "object", "properties": {
            "symbols": {"type": "string"},
            "rule": {"type": "string"},
            "english": {"type": "string"}},
            "required": ["symbols", "rule", "english"]}

        if self.scope == "word":
            y = next((s for s in syms if s.focus), syms[0])
            senses = "\n".join(f"  {k}. {s}" for k, (_p, s) in enumerate(y.seg.senses(12), 1))
            card = cards[0] if cards else "(none: a content word)"
            prompt = (f"Symbol: {y.text}\nDictionary senses:\n{senses or '  (none)'}\n\n"
                      f"It appears in this sentence: {self.vec_text}\nInstruction card: {card}\n{ctx}\n"
                      "Tasks, each short: (1) how far apart the senses are; (2) the rule that picks one "
                      "sense here, naming the neighbouring symbols that decide it; (3) the English for the "
                      "symbol here; (4) the sentence in English.")
            schema = {"type": "object", "properties": {
                "how_ambiguous": {"type": "string"},
                "rule": {"type": "string"},
                "english": {"type": "string"},
                "translation_in_sentence": {"type": "string"}},
                "required": ["how_ambiguous", "rule", "english", "translation_in_sentence"]}
            return prompt, schema, 350

        head = (f"Chinese: {self.selection}\nSymbols: " + " | ".join(lines)
                + "\nInstruction cards:\n" + ("\n".join(cards) or "- none") + "\n" + ctx)
        rules_task = ("rules: each rule that changes something on the way to English (cards, word "
                      "order, added a/the/is/did): symbol(s), the rule in a few words, the English it "
                      "gave.  No plain look-ups.")
        if self.scope == "sentence":
            prompt = head + (
                "\nTasks:\n"
                "1. translation: natural English.\n"
                f"2. {rules_task}\n"
                "3. alignment: the English in English order, 1-3 words per chunk, with its source "
                "symbol(s), or \"\" if English adds it.\n"
                "4. unwritten: each symbol that gets no English of its own, and why in a few words "
                "(e.g. meaning carried by another word, grammar only, repeated, dropped as redundant).")
            schema = {"type": "object", "properties": {
                "translation": {"type": "string"},
                "rules": {"type": "array", "minItems": 1, "maxItems": 6, "items": rule_item},
                "alignment": {"type": "array", "minItems": 2, "maxItems": 16, "items": {"type": "object", "properties": {
                    "en": {"type": "string"}, "zh": {"type": "string"}},
                    "required": ["en", "zh"]}},
                "unwritten": {"type": "array", "maxItems": 8, "items": {"type": "object", "properties": {
                    "symbols": {"type": "string"}, "why": {"type": "string"}},
                    "required": ["symbols", "why"]}}},
                "required": ["translation", "rules", "alignment"]}
            return prompt, schema, 700
        prompt = head + (
            "\nTasks:\n"
            f"1. {rules_task} (the main ones for the passage, at most 10)\n"
            "2. translation: the whole passage in natural English.\n"
            "3. sentences: for each sentence, a short literal gloss and its English.\n"
            "4. context, each one short sentence: topic; who or what each pronoun or omitted subject "
            "refers to; register and tone; how the sentences link.")
        schema = {"type": "object", "properties": {
            "rules": {"type": "array", "minItems": 1, "maxItems": 10, "items": rule_item},
            "translation": {"type": "string"},
            "sentences": {"type": "array", "items": {"type": "object", "properties": {
                "zh": {"type": "string"}, "literal": {"type": "string"},
                "translation": {"type": "string"}},
                "required": ["zh", "literal", "translation"]}},
            "context": {"type": "object", "properties": {
                "topic": {"type": "string"}, "referents": {"type": "string"},
                "register": {"type": "string"}, "links": {"type": "string"}},
                "required": ["topic", "referents", "register", "links"]}},
            "required": ["rules", "translation", "sentences", "context"]}
        return prompt, schema, 1400


SYSTEM = ("You are in Searle's Chinese Room: you know no Chinese, only a dictionary and "
          "instruction cards.  Apply them, be brief, answer only with JSON in English.")
