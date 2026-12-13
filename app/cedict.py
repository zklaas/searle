"""CC-CEDICT: the room's dictionary (lexical meaning) and segmenter.

Both simplified and traditional forms are indexed, so either script can be
pasted, and so can a mix of the two in one word (國会 finds 國會 / 国会): a
form not found as written is looked up again with each character simplified.
A word the list knows only as a proper name, made entirely of shapes the
rulebook treats as grammar words, is read as those grammar words: 中都 is
"in … all" (中 + 都), not the city Zhongdu.  Segmentation is deterministic dynamic programming over dictionary
words: the most probable reading wins, each word costing -log of its
frequency in jieba's dictionary (人 | 权利 'people's rights', not 人权 | 利).
Without that file: fewest words wins; ties go to the reading that leaves fewer
lone characters that are not grammar words, then to the longer first word.
"""
import gzip
import os
import re
from dataclasses import dataclass, field

HERE = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(os.path.dirname(HERE), "data")
CEDICT_PATH = os.path.join(DATA, "cedict.txt.gz")
FREQ_PATH = os.path.join(DATA, "jieba-dict.txt.gz")   # word counts (jieba, MIT)

# Bump when segmentation changes: rooms built with another version rebuild.
SEGMENTER_VERSION = 4
VERB_COPY_BONUS = 20.0   # makes the verb-copying reading (AB | A | 得) win

_LINE = re.compile(r"^(\S+) (\S+) \[([^\]]*)\] /(.*)/\s*$")
HAN = re.compile(r"[㐀-䶿一-鿿豈-﫿\U00020000-\U0002ffff〇]")
SENTENCE_END = "。！？!?；;…"   # ends a clause (position checks)
SENTENCE_STOP = "。！？!?…"     # ends a sentence: a semicolon only joins clauses
CONTINUES = "，,、：:；;—－"    # a line ending in one of these goes on to the next line
PUNCT = set("，。！？、；：“”‘’（）《》〈〉【】「」『』…—～·,.!?;:()[]\"' \t\r\n")

# CC-CEDICT words that, if kept whole, would hide a particle doing its own
# job ("V了" is never one lexeme).  The segmenter splits these.
SPLIT = {"了吗", "了呢", "了吧", "的吗", "的呢", "着呢", "过了", "了的", "得很", "好了", "来了", "走了", "到了", "吃了",
         "不知"}   # 不知道 is not in CC-CEDICT: 不|知道, not 不知|道


# The everyday reading of frequent polyphonic characters (sense counts in
# CC-CEDICT would otherwise put rarer readings first).
PREFERRED = {
    "了": "le5", "着": "zhe5", "著": "zhe5", "长": "chang2", "長": "chang2",
    "还": "hai2", "還": "hai2", "都": "dou1", "和": "he2", "只": "zhi3",
    "重": "zhong4", "便": "bian4", "差": "cha4", "觉": "jue2", "覺": "jue2",
    "乐": "le4", "樂": "le4", "教": "jiao4", "少": "shao3", "种": "zhong3",
    "種": "zhong3", "中": "zhong1", "要": "yao4", "会": "hui4", "會": "hui4",
    "当": "dang1", "當": "dang1", "处": "chu4", "處": "chu4", "空": "kong1",
    "为": "wei4", "為": "wei4", "得": "de2", "地": "di4", "的": "de5",
    "上": "shang4", "过": "guo4", "過": "guo4", "看": "kan4", "好": "hao3",
    "行": "xing2", "说": "shuo1", "說": "shuo1", "什": "shen2", "么": "me5",
    "麼": "me5", "那": "na4", "哪": "na3", "大": "da4", "调": "diao4",
}


@dataclass
class Entry:
    trad: str
    simp: str
    pinyin: str          # numbered, as in CC-CEDICT
    senses: list

    @property
    def proper(self):
        return self.pinyin[:1].isupper()


@dataclass
class Segment:
    text: str
    start: int           # character offset in the analysed string
    end: int
    entries: list = field(default_factory=list)
    name_for: str = ""   # set when a title after it (和尚, 老师) made it one name

    @property
    def is_han(self):
        return bool(HAN.search(self.text))

    @property
    def is_punct(self):
        return all(ch in PUNCT for ch in self.text)

    def _ordered(self):
        """Common readings first: the usual reading of a frequent polyphone,
        then not a proper noun, then most senses."""
        pref = PREFERRED.get(self.text)
        return sorted(self.entries, key=lambda e: (e.pinyin.lower() != pref, e.proper, -len(e.senses)))

    def readings(self):
        """Distinct numbered readings, common words before proper nouns."""
        seen, out = set(), []
        for e in self._ordered():
            if e.pinyin.lower() not in seen:
                seen.add(e.pinyin.lower())
                out.append(e.pinyin)
        return out

    def senses(self, limit=None):
        out = []
        for e in self._ordered():
            for s in e.senses:
                if s.startswith("CL:") or s.startswith("variant of") or s.startswith("old variant"):
                    continue
                out.append((e.pinyin, s))
        return out[:limit] if limit else out


class Cedict:
    def __init__(self, path=CEDICT_PATH):
        self.words = {}
        self.t2s = {}        # traditional character -> simplified, from one-character entries
        self._grammar = None  # one-character grammar shapes, from the rulebook
        self._freq = None     # simplified word -> -log probability (jieba counts)
        self.maxlen = 1
        self._load(path)

    def _load(self, path):
        opener = gzip.open if path.endswith(".gz") else open
        with opener(path, "rt", encoding="utf-8") as fh:
            for line in fh:
                if line.startswith("#"):
                    continue
                m = _LINE.match(line)
                if not m:
                    continue
                trad, simp, py, defs = m.groups()
                e = Entry(trad, simp, py, defs.split("/"))
                self.words.setdefault(simp, []).append(e)
                if trad != simp:
                    self.words.setdefault(trad, []).append(e)
                self.maxlen = max(self.maxlen, len(simp))
                if len(trad) == 1 and trad != simp and len(simp) == 1:
                    self.t2s.setdefault(trad, simp)
        self.maxlen = min(self.maxlen, 12)

    def simplified(self, word):
        return "".join(self.t2s.get(ch, ch) for ch in word)

    def _key(self, word):
        """The form to index by: as written, else with each character simplified
        (a word written partly in each script)."""
        if word in self.words:
            return word
        s = self.simplified(word)
        return s if s in self.words else None

    def lookup(self, word):
        k = self._key(word)
        return self.words.get(k, []) if k else []

    def mixed_script(self, word):
        """True when the word is found only by simplifying some of its characters."""
        return word not in self.words and self._key(word) is not None

    def grammar_shapes(self):
        """Characters the rulebook files as grammar words: adverbs, conjunctions,
        negators, prepositions, particles and question words, plus the place
        words that close a 在… frame."""
        if self._grammar is None:
            from . import rulebook as rb        # rulebook imports this module
            kinds = {"adverb", "conjunction", "negator", "preposition", "structural",
                     "aspect", "modal", "question"}
            g = {f for c in rb.CARDS for f in c.zh if len(f) == 1 and c.category in kinds}
            for w, lab in rb.load_lexicon():
                if len(w) == 1 and rb.category_of(lab) in kinds:
                    g.add(w)
            # place words that close a frame (在…中, 在…上); not the compass points,
            # which make real names (台北, 南非)
            g |= set("中上下里裡内內外")
            self._grammar = {self.simplified(ch) for ch in g}
        return self._grammar

    def name_of_grammar_shapes(self, word):
        """A proper name (only) whose every character is a grammar word: in
        running text it is almost always those grammar words side by side."""
        if len(word) < 2:
            return False
        ents = self.lookup(word)
        if not ents or not all(e.proper for e in ents):
            return False
        g = self.grammar_shapes()
        return all(self.simplified(ch) in g for ch in word)

    def has(self, word):
        k = self._key(word)
        return k is not None and word not in SPLIT and k not in SPLIT

    def segment(self, text, legacy=False):
        """Split text into Segments covering every character.  legacy=True
        segments as version 1 did (only to reuse vectors cached under it)."""
        segs = []
        i, n = 0, len(text)
        run_start = None
        while i < n:
            ch = text[i]
            if HAN.match(ch):
                if run_start is None:
                    run_start = i
                i += 1
                continue
            if run_start is not None:
                segs.extend(self._segment_han(text, run_start, i, legacy))
                run_start = None
            if ch.isspace():
                i += 1
                continue
            j = i + 1
            if ch.isalnum():
                while j < n and text[j].isalnum() and not HAN.match(text[j]):
                    j += 1
            segs.append(Segment(text[i:j], i, j, self.lookup(text[i:j])))
            i = j
        if run_start is not None:
            segs.extend(self._segment_han(text, run_start, n, legacy))
        return segs if legacy else self._join_names(segs)

    NOT_NAME_TAGS = {"v", "vn", "vd", "d", "ad", "p", "c", "r", "u", "y", "f", "m", "q"}

    def _name_like(self, name):
        """Could these characters be one name?  jieba knows them as a word,
        or they start with a surname that is not also a verb, adverb…"""
        self.word_costs()                     # loads jieba's tags with its counts
        tags = getattr(self, "_tags", {})
        s = self.simplified(name)
        if s in tags:
            return True
        first = s[0]
        surname = any(x.startswith("surname") for e in self.lookup(first) for x in e.senses)
        # after the surname, nothing the rulebook knows as a word of its own
        return (surname and tags.get(first, "nr") not in self.NOT_NAME_TAGS
                and not any(ch in self._lexicon_forms for ch in s[1:]))

    def _join_names(self, segs):
        """A title (和尚, 老师, 先生…) says the shapes straight before it are one
        name.  Lone characters there (赵 | 州 before 和尚) are joined into one
        name tile when they look like a name (see _name_like)."""
        from . import rulebook as rb
        titles = {self.simplified(t) for t in rb.title_forms()}
        if not hasattr(self, "_lexicon_forms"):
            self._lexicon_forms = {self.simplified(w) for w, _l in rb.load_lexicon()}
        g = self.grammar_shapes()
        out = []
        for seg in segs:
            if self.simplified(seg.text) in titles and out:
                run = []
                for prev in reversed(out):
                    nxt = run[0] if run else seg
                    if (len(prev.text) == 1 and prev.is_han and prev.end == nxt.start
                            and self.simplified(prev.text) not in g):
                        run.insert(0, prev)
                        if len(run) == 3:
                            break
                    else:
                        break
                # longest candidate first: a word jieba knows (临济), or one
                # starting with a surname (赵州); never a verb (见李)
                for k in range(len(run), 1, -1):
                    part = run[-k:]
                    name = "".join(r.text for r in part)
                    if self._name_like(name):
                        del out[-k:]
                        out.append(Segment(name, part[0].start, part[-1].end, self.lookup(name), seg.text))
                        break
            out.append(seg)
        return out

    def word_costs(self):
        """-log P(word) from jieba's counts, keyed by simplified form; None if
        the frequency file is missing (then segmentation counts words)."""
        if self._freq is None:
            import math
            counts = {}
            self._tags = {}
            try:
                with gzip.open(FREQ_PATH, "rt", encoding="utf-8") as fh:
                    for line in fh:
                        p = line.split(" ")
                        if len(p) >= 2 and p[1].strip().isdigit():
                            counts[p[0]] = counts.get(p[0], 0) + int(p[1])
                            if len(p) >= 3:
                                self._tags.setdefault(p[0], p[2].strip())
            except OSError:
                self._freq = {}
                return None
            total = sum(counts.values()) or 1
            self._freq = {w: math.log(total / c) for w, c in counts.items() if c > 0}
            self._freq_floor = math.log(total)          # a word seen once
        return self._freq or None

    def _cost(self, w, costs):
        """A word's cost: -log of its frequency, by its simplified form; a word
        jieba never saw costs as much as one seen once."""
        c = costs.get(w)
        if c is None:
            c = costs.get(self.simplified(w), self._freq_floor)
        return c

    def _segment_han(self, text, a, b, legacy=False):
        n = b - a
        costs = None if legacy else self.word_costs()
        if costs:
            # the most probable reading: least total -log P over its words
            INF = float("inf")
            best = [INF] * (n + 1)
            best[n] = 0.0
            choice = [1] * (n + 1)
            for i in range(n - 1, -1, -1):
                for L in range(min(self.maxlen, n - i), 0, -1):
                    w = text[a + i:a + i + L]
                    if L > 1 and (not self.has(w) or self.name_of_grammar_shapes(w)):
                        continue
                    cost = best[i + L] + self._cost(w, costs)
                    # verb copying (重动句): in 唱歌唱得 'sings well', the verb
                    # repeats before 得, so the pair before it is verb + object
                    if L == 2 and text[a + i + 2:a + i + 4] == w[0] + "得" and i + 4 <= n:
                        cost -= VERB_COPY_BONUS
                    if cost < best[i] - 1e-9:
                        best[i] = cost
                        choice[i] = L
            out, i = [], 0
            while i < n:
                L = choice[i]
                w = text[a + i:a + i + L]
                out.append(Segment(w, a + i, a + i + L, self.lookup(w)))
                i += L
            return out
        INF = 10 ** 9
        g = set() if legacy else self.grammar_shapes()
        # (word count, stray single characters that are not grammar words);
        # ties then go to the longer first word
        best = [(INF, INF)] * (n + 1)
        best[n] = (0, 0)
        choice = [1] * (n + 1)
        for i in range(n - 1, -1, -1):
            for L in range(min(self.maxlen, n - i), 0, -1):
                w = text[a + i:a + i + L]
                if L > 1 and (not self.has(w) or (not legacy and self.name_of_grammar_shapes(w))):
                    continue
                stray = 1 if L == 1 and not legacy and self.simplified(w) not in g else 0
                cost = (best[i + L][0] + 1, best[i + L][1] + stray)
                if cost < best[i]:
                    best[i] = cost
                    choice[i] = L
        out, i = [], 0
        while i < n:
            L = choice[i]
            w = text[a + i:a + i + L]
            out.append(Segment(w, a + i, a + i + L, self.lookup(w)))
            i += L
        return out


def split_sentences(text):
    """Return [(start, end)] spans of sentences in text."""
    spans, start = [], 0
    i = 0
    while i < len(text):
        ch = text[i]
        if ch == "\n":
            # a line break ends the sentence unless the line ends mid-sentence
            # (on a comma, colon, semicolon…): verse and wrapped lines run on
            k = i - 1
            while k >= start and text[k] in " \t\r":
                k -= 1
            if k >= start and text[k] in CONTINUES:
                i += 1
                continue
        if ch in SENTENCE_STOP or ch == "\n":
            j = i + 1
            while j < len(text) and text[j] in "”’」』）)\"'" + SENTENCE_STOP:
                j += 1
            if text[start:j].strip():
                spans.append((start, j))
            start = j
            i = j
            continue
        i += 1
    if text[start:].strip():
        spans.append((start, len(text)))
    # trim whitespace
    out = []
    for s, e in spans:
        while s < e and text[s].isspace():
            s += 1
        while e > s and text[e - 1].isspace():
            e -= 1
        if e > s:
            out.append((s, e))
    return out


_shared = None


def shared():
    global _shared
    if _shared is None:
        _shared = Cedict()
    return _shared
