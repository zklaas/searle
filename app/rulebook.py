"""The rulebook in the room.

Searle's man in the room has no Chinese, only a book of instructions: "when
you see these shapes in this arrangement, write these other shapes".  Here
the instructions are cards.  Each card belongs to a category (coarse) and a
use (fine), e.g. aspect.perfective for 了 straight after a verb.  Which card
fires for a symbol is decided by evidence (its neighbourhood among labelled
exemplars), not by looking the symbol up: 了 has two cards, 的 three.
"""
import os
import re
from dataclasses import dataclass

from .cedict import DATA

# --------------------------------------------------------------- categories
# key: (English name, family, colour, general instruction)
CATEGORIES = {
    "modal":       ("final / modal particle", "particle", "#d1495b",
                    "Sentence-final.  Sets the mood of the whole clause before it "
                    "(question, suggestion, exclamation, change of state).  Usually "
                    "has no English word of its own: it acts on word order and "
                    "punctuation instead."),
    "aspect":      ("aspect particle", "particle", "#edae49",
                    "Follows (or, for 在/正在, precedes) a verb and tells how the action "
                    "is viewed: completed, ongoing, experienced, starting, continuing.  "
                    "Chinese verbs have no tense; English tense is chosen from this "
                    "marker plus time words."),
    "structural":  ("structural particle", "particle", "#00798c",
                    "Joins words into larger units (modifier + noun, adverb + verb, "
                    "verb + complement) or rearranges roles (把 object-fronting, 被 "
                    "passive).  Tells you which English words go together and in "
                    "what order."),
    "preposition": ("preposition / coverb", "function", "#7b5ea7",
                    "Introduces a phrase that comes BEFORE the verb in Chinese.  In "
                    "English move the phrase after the verb (and its object)."),
    "conjunction": ("conjunction", "function", "#3d5a80",
                    "Links clauses.  Paired conjunctions (因为…所以, 虽然…但是) mark both "
                    "clauses; English keeps only one of the pair."),
    "adverb":      ("adverb", "function", "#6c8ead",
                    "Stands before the verb and changes it (degree, time, scope).  "
                    "English puts it before the main verb or at the clause's end."),
    "negator":     ("negator", "function", "#9e2a2b",
                    "不 negates habits, states and the future; 没(有) negates completed "
                    "events and 有.  Choose English do/does/will not or did/have not "
                    "accordingly."),
    "question":    ("question word", "function", "#c05299",
                    "A wh-word stays where the answer would go (in situ).  English "
                    "moves it to the front and adds do-support."),
    "measure":     ("measure word / classifier", "function", "#8a9a5b",
                    "Number/demonstrative + classifier + noun.  English drops the "
                    "classifier unless it is a real unit (a cup of, a pair of)."),
    "locative":    ("locative (postposition)", "function", "#b08968",
                    "Follows a noun to give place: 桌子上 'table-on'.  English turns it "
                    "into a preposition placed in front: 'on the table'."),
    "time":        ("time word", "content", "#a3b18a",
                    "Time comes before the verb (often first).  English usually moves "
                    "it to the end of the clause, and it helps choose the tense."),
    "pronoun":     ("pronoun / demonstrative", "content", "#5e6472",
                    "Person and pointing words.  No case: 我 is both I and me; choose "
                    "by position."),
    "numeral":     ("numeral", "content", "#84a59d",
                    "Number.  Needs a classifier before a noun."),
    "verb":        ("verb", "content", "#2a9d8f",
                    "Action or state.  No tense, person or number endings: supply them "
                    "in English from aspect particles, time words and context."),
    "adjective":   ("adjective / stative verb", "content", "#e76f51",
                    "Works as a predicate by itself: 他很高 is 'he is tall'.  Insert "
                    "English 'to be'; a lone 很 is often just the link, not 'very'."),
    "noun":        ("noun", "content", "#264653",
                    "Thing or idea.  No articles and no plural ending: supply a/the "
                    "and singular/plural from context."),
}
FAMILY_NAMES = {"particle": "particles", "function": "function words",
                "content": "content words"}


def category_of(label):
    return label.split(".", 1)[0] if label else ""


def colour(label):
    return CATEGORIES.get(category_of(label), ("", "", "#999999", ""))[2]


def family(label):
    return CATEGORIES.get(category_of(label), ("", "", "", ""))[1]


# ------------------------------------------------------------------- cards
@dataclass
class Card:
    zh: tuple            # forms (simplified and traditional) the card covers
    label: str           # category.use
    reading: str         # numbered pinyin for this use
    name: str
    instruction: str     # the procedural rule, in English
    english: str         # how it surfaces in English
    where: str = ""      # "final", "after_verb", "before_verb", "verb_later"

    @property
    def category(self):
        return category_of(self.label)


# Words that work as titles after a name (王老师, 赵州和尚) and as plain nouns.
TITLE_FORMS = ("和尚 禅师 禪師 法师 法師 大师 大師 老师 老師 先生 师父 師父 师傅 師傅 将军 將軍 "
               "教授 博士 医生 醫生 主席 总统 總統 夫人 太太 女士 小姐 经理 經理 同志 方丈 居士")


def title_forms():
    return set(TITLE_FORMS.split())


def _c(zh, label, reading, name, instruction, english, where=""):
    return Card(tuple(zh.split()), label, reading, name, instruction, english, where)


CARDS = [
    # ---------------- final and modal particles (语气助词)
    _c("吗 嗎", "modal.yesno", "ma5", "yes/no question",
       "If 吗 closes a statement, the statement becomes a yes/no question.",
       "Front the auxiliary (do / is / can / have) and end with '?'.  吗 itself is not translated.",
       "final"),
    _c("呢", "modal.followup", "ne5", "follow-up / softened question",
       "After a bare noun phrase, 呢 asks 'what about X?' (or 'where is X?').  "
       "After a wh-question it softens or links it back to what was said.",
       "'What about…?', 'And…?', 'Where's…?'; in a wh-question usually untranslated or '…then?'",
       "final"),
    _c("呢", "modal.ongoing", "ne5", "situation still holds",
       "After a statement (often with 在 / 正在 / 还), 呢 says the situation is still in force.",
       "English progressive or 'still': 他还在睡觉呢 'He's still sleeping'.",
       "final"),
    _c("吧", "modal.suggestion", "ba5", "suggestion / mild command",
       "After an action, 吧 turns the clause into a proposal or a gentle order.",
       "'Let's…', '…, OK?', 'Why don't you…'.",
       "final"),
    _c("吧", "modal.surmise", "ba5", "surmise / seeking confirmation",
       "After a statement, 吧 says 'I suppose this is so' and asks for agreement.",
       "Tag question: '…, right?', 'I suppose…', '…, isn't it?'.",
       "final"),
    _c("啊 呀 哇 哪", "modal.exclaim", "a5", "exclamation / softening",
       "啊 (and its sound-variants 呀 哇 哪) adds feeling: surprise, warmth, insistence.",
       "Mostly '!' or tone of voice; 'Oh', 'how…!'.  No word of its own.",
       "final"),
    _c("啦", "modal.exclaim_change", "la5", "change of state + exclamation",
       "啦 = 了 + 啊: a new situation, announced with feeling.",
       "'…now!', '…already!', '!'",
       "final"),
    _c("嘛", "modal.obvious", "ma5", "obviousness",
       "嘛 presents the clause as obvious or self-evident.",
       "'…, after all', '…, you know', 'of course…'.",
       "final"),
    _c("了", "modal.change", "le5", "change of state (sentence-final 了)",
       "了 at the END of a sentence says the situation is new, has changed, or now holds; "
       "with 太 it marks an exclamation ('too…!').",
       "'now', 'already', 'has become', 'no longer' (with 不); often present perfect.",
       "final"),
    _c("的", "modal.shide", "de5", "是…的 emphasis",
       "With 是 earlier in the clause, a final 的 spotlights the circumstance (time, place, "
       "manner, agent) of an event already known to have happened.",
       "Past tense with stress on the circumstance; 'It was … that …'.",
       "final"),
    _c("罢了 而已", "modal.merely", "ba4 le5", "'merely'",
       "Closing 罢了 / 而已 shrinks the statement: only this, nothing more.",
       "'only', 'just', '…, that's all'.",
       "final"),

    # ---------------- aspect particles (动态助词)
    _c("了", "aspect.perfective", "le5", "perfective (verb-了)",
       "了 straight after a verb marks the action as complete, as one bounded event.",
       "English simple past or present perfect: 我吃了饭 'I ate / have eaten'.",
       "after_verb"),
    _c("着 著", "aspect.durative", "zhe5", "durative / continuing state",
       "着 after a verb holds the action or resulting state in progress; V1着V2 means "
       "'do V2 while/by V1-ing'.",
       "'-ing', 'is …-ed (state)', 'while…': 门开着 'The door is open'.",
       "after_verb"),
    _c("过 過", "aspect.experiential", "guo5", "experiential",
       "过 after a verb says this has happened at least once in the past (as experience).",
       "'have (ever) …-ed', 'once', 'before': 我去过中国 'I have been to China'.",
       "after_verb"),
    _c("正在 在 正", "aspect.progressive", "zheng4 zai4", "progressive",
       "正在 / 在 before a verb (with no place after it) marks the action as in progress now.",
       "'be …-ing'.",
       "before_verb"),
    _c("起来", "aspect.inchoative", "qi3 lai5", "inchoative ('start to')",
       "起来 after a verb or adjective marks the beginning of an action or state.",
       "'start to…', 'begin …-ing', 'get …-er'.",
       "after_verb"),
    _c("下去", "aspect.continuative", "xia4 qu5", "continuative ('go on')",
       "下去 after a verb means the action continues into the future.",
       "'go on …-ing', 'keep …-ing'.",
       "after_verb"),

    # ---------------- structural particles (结构助词)
    _c("的", "structural.attributive", "de5", "attribute marker (X的Y)",
       "X 的 Y: X modifies the noun Y.  Whatever stands before 的 (noun, adjective or whole "
       "clause) is a modifier of what follows.",
       "Possessive 'X's Y', 'Y of X', adjective + noun, or a relative clause moved AFTER the "
       "noun: 我买的书 'the book (that) I bought'.",
       ""),
    _c("的", "structural.nominal", "de5", "nominaliser (X的 = 'the one…')",
       "X 的 with no noun after it stands for a noun: 'the one that is X / belongs to X'.",
       "'the one(s) …', 'mine/yours…', 'those who…'.",
       ""),
    _c("地", "structural.adverbial", "de5", "adverbial marker (X地V)",
       "X 地 V: X describes how V is done.",
       "Adverb, usually after the verb: 慢慢地走 'walk slowly'.",
       "before_verb"),
    _c("得", "structural.complement", "de5", "complement marker (V得C)",
       "V 得 C: C says how well, to what degree, or with what result V happened; "
       "V得/不 + result marks possibility.",
       "Adverb after the verb ('runs fast'), 'so … that …', or 'can / can't…'.",
       "after_verb"),
    _c("之", "structural.literary", "zhi1", "literary 'of'",
       "之 is the classical 的: A 之 B = B of A; in fractions N分之M = M/N.",
       "'of', 'X's'; fractions 'M Nths'.",
       ""),
    _c("所", "structural.suo", "suo3", "所 + verb (object relative)",
       "(Subject) 所 V (的) N: 'the N that (subject) V-s'; 所 marks the verb's object as "
       "the thing referred to.",
       "'what/that which (someone) does'.",
       "verb_later"),
    _c("把", "structural.ba", "ba3", "把 disposal construction",
       "S 把 O V(+result): the object has been moved in front of the verb to show what "
       "was done to it.",
       "Put the object back AFTER the verb: 他把门关上 'He closed the door'.",
       "verb_later"),
    _c("被", "structural.bei", "bei4", "被 passive",
       "A 被 (B) V: A undergoes V, (done by B); often an unwelcome event.",
       "English passive: 'A was V-ed (by B)'.",
       "verb_later"),
    _c("们 們", "structural.plural", "men5", "plural suffix for people",
       "们 after a person noun or pronoun marks a group.",
       "English plural '-s' (teachers) or plural pronoun.",
       ""),
    _c("似的", "structural.likeness", "shi4 de5", "likeness",
       "(像) X 似的: 'as if X', 'like X'.",
       "'like…', 'as if…'.",
       ""),
    _c("连", "structural.even", "lian2", "连…都/也 'even'",
       "连 X 都/也 …: puts X in focus as the least expected case.",
       "'even X …'; 都/也 is then not translated.",
       ""),

    # ---------------- other function words, one card each
    _c("在", "preposition.location", "zai4", "location 'at / in'",
       "在 + place before the verb tells where it happens; after the verb, where something ends up.",
       "'at / in / on + place', moved after the verb.", ""),
    _c("从 從", "preposition.source", "cong2", "source 'from'",
       "从 + place/time: the starting point.", "'from …' (often with 到 'to').", ""),
    _c("对 對", "preposition.towards", "dui4", "'to / towards / for'",
       "对 + person/thing: the target of an attitude or speech.", "'to', 'towards', 'for', 'about'.", ""),
    _c("给 給", "preposition.recipient", "gei3", "recipient 'to / for'",
       "给 + person before the verb: the one who receives or benefits.", "'to …', 'for …', moved after the verb.", ""),
    _c("跟 和 与 與 同", "preposition.comitative", "gen1", "'with'",
       "跟/和 + person before the verb (often with 一起): the companion.", "'with …'.", ""),
    _c("比", "preposition.comparison", "bi3", "comparison 'than'",
       "A 比 B + adjective: A is more ADJ than B.  The adjective never takes 'more' in Chinese.",
       "'A is ADJ-er than B'.", ""),
    _c("向 往 朝", "preposition.direction", "xiang4", "direction 'towards'",
       "向/往/朝 + direction or person: where the movement points.", "'towards', 'to', 'facing'.", ""),
    _c("离 離", "preposition.distance", "li2", "distance 'from'",
       "A 离 B 近/远: distance between A and B.", "'A is near to / far from B'.", ""),
    _c("为 為 为了 為了", "preposition.purpose", "wei4", "purpose / beneficiary",
       "为(了) + aim or person: for whose sake / to what end.", "'for', 'in order to'.", ""),
    _c("关于 關於", "preposition.about", "guan1 yu2", "'about'",
       "关于 + topic.", "'about', 'concerning'.", ""),
    _c("不", "negator.bu", "bu4", "不 negation",
       "不 before a verb or adjective: habits, wishes, states, the future.",
       "'don't / doesn't / isn't / won't'.", "before_verb"),
    _c("没 沒 没有 沒有", "negator.mei", "mei2", "没 negation",
       "没(有) before a verb: the event did not happen (has not happened); alone, 'not have'.",
       "'didn't / haven't'; 'there is no', 'don't have'.", "before_verb"),
    _c("别 別", "negator.bie", "bie2", "prohibitive 'don't'",
       "别 + verb: a negative command.", "'Don't …!'.", "before_verb"),
    # ---------------- titles: a person word after a name, or on its own
    _c(TITLE_FORMS, "noun.title", "", "title after a name",
       "Straight after a name, this word is a title: the shapes before it are one name (a "
       "person's, or the place a person is known by), and name + title is one person.",
       "Title first or dropped: 王老师 'Teacher Wang', 赵州和尚 'the monk of Zhaozhou', "
       "'Master Zhaozhou'.", "after_name"),
    _c(TITLE_FORMS, "noun.person", "", "person word on its own",
       "With no name before it, the word names a kind of person.",
       "A plain noun: 'a monk', 'the teacher'.", ""),
]

CARDS_BY_FORM = {}
for _card in CARDS:
    for _f in _card.zh:
        CARDS_BY_FORM.setdefault(_f, []).append(_card)

GENERAL = {  # one card per category for words without a specific card
    cat: Card((), cat, "", info[0], info[3], "", "") for cat, info in CATEGORIES.items()
}


def cards_for(form):
    return CARDS_BY_FORM.get(form, [])


def card_for(form, label):
    """The specific card for this form and label, else the category card."""
    for c in cards_for(form):
        if c.label == label:
            return c
    cat = category_of(label)
    for c in cards_for(form):
        if c.category == cat:
            return c
    return GENERAL.get(cat)


# ---------------------------------------------------------------- lexicon
LEXICON_PATH = os.path.join(DATA, "lexicon.txt")
EXEMPLAR_PATH = os.path.join(DATA, "exemplars.txt")


def load_lexicon(path=LEXICON_PATH):
    """[(word, label)]: lines are 'label: word word word'."""
    out, seen = [], set()
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            label, words = line.split(":", 1)
            for w in words.split():
                if w not in seen:
                    seen.add(w)
                    out.append((w, label.strip()))
    return out


# Words whose category depends on use: never labelled from the lexicon when
# they appear unmarked in an exemplar sentence.
AMBIGUOUS = set(TITLE_FORMS.split()) | set("""了 的 得 着 著 过 過 在 给 給 对 對 和 跟 用 到 把 被 还 還 就 地 上 下 会 會
要 想 说 說 开 打 家 天 多 少 一 那 哪 正 正在 起来 下去 过去 为 為 同 与 與 向 往 朝 比 离 連 连
是 有 没 没有 呢 吧 啊 之 所 来 去 好 大 小 个 个儿 都 也""".split())

_MARK = re.compile(r"\[([^\]|]+)\|([a-z_.]+)\]")


def parse_exemplar(line):
    """'我吃[了|aspect.perfective]饭。' -> ('我吃了饭。', [(2, 3, 'aspect.perfective')])"""
    text, marks, pos, last = [], [], 0, 0
    for m in _MARK.finditer(line):
        text.append(line[last:m.start()])
        pos += m.start() - last
        word = m.group(1)
        marks.append((pos, pos + len(word), m.group(2)))
        text.append(word)
        pos += len(word)
        last = m.end()
    text.append(line[last:])
    return "".join(text), marks


def load_exemplars(path=EXEMPLAR_PATH):
    out = []
    with open(path, encoding="utf-8") as fh:
        for line in fh:
            line = line.split("#", 1)[0].strip()
            if line:
                out.append(parse_exemplar(line))
    return out


# ------------------------------------------------------------- tile captions
# What an instruction symbol does, short enough to sit under its tile.
TILE = {
    "modal.yesno": "yes/no?", "modal.followup": "what about…?", "modal.ongoing": "still",
    "modal.suggestion": "let's…", "modal.surmise": "…, right?", "modal.exclaim": "!",
    "modal.exclaim_change": "now!", "modal.obvious": "after all", "modal.change": "new state",
    "modal.shide": "it was…that", "modal.merely": "only",
    "aspect.perfective": "done", "aspect.durative": "-ing / state", "aspect.experiential": "have ever",
    "aspect.progressive": "be -ing", "aspect.inchoative": "start to", "aspect.continuative": "go on",
    "structural.attributive": "'s / of / that", "structural.nominal": "the one…",
    "structural.adverbial": "-ly", "structural.complement": "how / so", "structural.literary": "of",
    "structural.suo": "what (one)…", "structural.ba": "object → after verb",
    "structural.bei": "passive: by", "structural.plural": "plural", "structural.likeness": "like",
    "structural.even": "even",
    "noun.title": "title: name before me", "noun.person": "a person",
    "preposition.location": "at / in", "preposition.source": "from", "preposition.towards": "to",
    "preposition.recipient": "to / for", "preposition.comitative": "with", "preposition.comparison": "than",
    "preposition.direction": "towards", "preposition.distance": "from (distance)",
    "preposition.purpose": "for", "preposition.about": "about",
    "negator.bu": "not", "negator.mei": "didn't / no", "negator.bie": "don't!",
    "question": "wh-? (to front)", "measure": "(counter)", "locative": "on / in (goes before)",
    "conjunction": "and / but / so", "adverb": "(adverb)", "preposition": "(preposition)",
    "modal": "(mood)", "aspect": "(aspect)", "structural": "(joins)",
}


def tile_caption(label):
    return TILE.get(label) or TILE.get(category_of(label), "")


# ------------------------------------------------------------ paired words
# Chinese often marks one relation with two words, one at each end of a
# phrase or one in each clause; English says it once.  The second word is not
# extra: the first one requires it.  (forms are simplified; callers simplify)
# (first forms, second forms, pattern, English, why the pair is needed[, max tiles apart])
PAIRS = [
    ("在 从 于 到", "中 上 下 里 内 外 前 后 之间 之中 之上 之下 之内 之外 旁边 附近", "在…中",
     "one English preposition in front (in / on / under / among)",
     "在 opens a place phrase and the place word closes it, saying exactly where: 在…中 'in, among', "
     "在…上 'on'"),
    ("任何 每 所有 全部 一切 大家 各 各个 每个", "都", "任何…都",
     "'any / every / all' once, 都 unsaid",
     "after an any/every/all word, Chinese must put 都 before the verb: it gathers everything named "
     "into the statement"),
    ("无论 不管 不论", "都 也", "无论…都", "'no matter …' / 'whatever …', 都 unsaid",
     "无论 'no matter' must be answered by 都/也 before the verb"),
    ("连", "都 也", "连…都", "'even …', 都 unsaid", "连 'even' must be closed by 都/也 before the verb"),
    ("即使 就算 哪怕", "也", "即使…也", "'even if …', 也 unsaid or 'still'",
     "即使 'even if' is answered by 也 in the main clause"),
    ("因为 由于", "所以 因此", "因为…所以", "English keeps 'because' (or 'so'), not both",
     "Chinese marks both clauses of a cause"),
    ("虽然 尽管 虽", "但是 但 可是 却 然而", "虽然…但是", "English keeps 'although' (or 'but'), not both",
     "Chinese marks both clauses of a contrast"),
    ("如果 要是 假如 假如说 倘若", "就 那么 便", "如果…就", "English keeps 'if'; 'then' is optional",
     "the 'then' clause of an 'if' is marked with 就"),
    ("只要", "就 便", "只要…就", "'as long as …'", "只要 is answered by 就"),
    ("只有", "才", "只有…才", "'only if … (then)'", "只有 'only if' is answered by 才"),
    ("不但 不仅 不只", "而且 也 还 并且", "不但…而且", "'not only … but also'", "both halves are marked"),
    ("一", "就", "一…就", "'as soon as …'", "一 before one verb and 就 before the next mean 'as soon as'", 3),
    ("越", "越", "越…越", "'the more …, the more …'", "the two 越 mark the two sides of the comparison"),
    ("除了", "以外 之外 外", "除了…以外", "'apart from …' in front", "以外 closes the 除了 phrase"),
    ("跟 和 同 与 像", "一样 似的 一般", "跟…一样", "'the same as …' / 'like …'", "一样 closes the comparison"),
    ("当", "时 时候 的时候 之时", "当…时", "'when …' in front", "时 closes the time phrase opened by 当"),
    ("既", "又 也", "既…又", "'both … and …'", "both halves are marked"),
]

# What a word does when it has no partner in sight and no English of its own.
SOLO = {
    "都": "sums up everything named before it ('both', 'all'); English often leaves that unsaid",
    "也": "'also', marked on the verb; English may leave it unsaid or move it",
    "就": "marks what follows as immediate or exactly so ('then', 'just'); English often leaves it unsaid",
    "才": "marks what follows as late or only then ('only then', 'not until')",
    "还": "'still / also', marked on the verb",
}


def find_pairs(forms, max_gap=20):
    """[(i, j, pair)] for paired words in a sentence, forms being its tiles'
    simplified texts in order: the second word j answers the nearest first
    word i before it."""
    out, taken = [], set()
    for j, f in enumerate(forms):
        for pair in PAIRS:
            if f not in pair[1].split():
                continue
            firsts = set(pair[0].split())
            gap = pair[5] if len(pair) > 5 else max_gap
            for i in range(j - 1, max(-1, j - gap - 1), -1):
                if forms[i] in firsts and (i, pair[2]) not in taken:
                    out.append((i, j, pair))
                    taken.add((i, pair[2]))
                    break
            else:
                continue
            break
    return out
