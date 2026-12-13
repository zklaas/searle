"""Pinyin (numbered -> tone marks) and Zhuyin / bopomofo conversion.

CC-CEDICT writes readings as numbered pinyin ("ni3 hao3", "lu:4", "r5").
Both transliterations are hidden in Searle unless the user turns them on.
"""
import re

_TONE_MARKS = {
    "a": "āáǎàa", "e": "ēéěèe", "i": "īíǐìi",
    "o": "ōóǒòo", "u": "ūúǔùu", "ü": "ǖǘǚǜü",
}

_SYL = re.compile(r"^([a-zü:]+?)([1-5])$", re.I)


def _mark(syl, tone):
    """Put the tone mark on the right vowel of one syllable (no digit)."""
    low = syl.lower()
    if tone in (5, 0):
        return syl
    if "a" in low:
        idx = low.index("a")
    elif "e" in low:
        idx = low.index("e")
    elif "ou" in low:
        idx = low.index("o")
    else:
        idx = max((i for i, ch in enumerate(low) if ch in "aeiouü"), default=-1)
    if idx < 0:
        return syl  # m2, ng4 etc.
    ch = low[idx]
    marked = _TONE_MARKS[ch][tone - 1]
    if syl[idx].isupper():
        marked = marked.upper()
    return syl[:idx] + marked + syl[idx + 1:]


def pinyin_marks(numbered):
    """'ni3 hao3' -> 'nǐ hǎo'; 'lu:4' -> 'lǜ'."""
    out = []
    for part in numbered.split():
        part = part.replace("u:", "ü").replace("U:", "Ü")
        m = _SYL.match(part)
        if not m:
            out.append(part)
            continue
        out.append(_mark(m.group(1), int(m.group(2))))
    return " ".join(out)


# ---------------------------------------------------------------- bopomofo
_INITIALS = [
    ("zh", "ㄓ"), ("ch", "ㄔ"), ("sh", "ㄕ"),
    ("b", "ㄅ"), ("p", "ㄆ"), ("m", "ㄇ"), ("f", "ㄈ"), ("d", "ㄉ"),
    ("t", "ㄊ"), ("n", "ㄋ"), ("l", "ㄌ"), ("g", "ㄍ"), ("k", "ㄎ"),
    ("h", "ㄏ"), ("j", "ㄐ"), ("q", "ㄑ"), ("x", "ㄒ"), ("r", "ㄖ"),
    ("z", "ㄗ"), ("c", "ㄘ"), ("s", "ㄙ"),
]
_FINALS = {
    "a": "ㄚ", "o": "ㄛ", "e": "ㄜ", "ê": "ㄝ", "ai": "ㄞ", "ei": "ㄟ",
    "ao": "ㄠ", "ou": "ㄡ", "an": "ㄢ", "en": "ㄣ", "ang": "ㄤ",
    "eng": "ㄥ", "ong": "ㄨㄥ", "er": "ㄦ",
    "i": "ㄧ", "ia": "ㄧㄚ", "ie": "ㄧㄝ", "iao": "ㄧㄠ", "iu": "ㄧㄡ",
    "ian": "ㄧㄢ", "in": "ㄧㄣ", "iang": "ㄧㄤ", "ing": "ㄧㄥ",
    "iong": "ㄩㄥ",
    "u": "ㄨ", "ua": "ㄨㄚ", "uo": "ㄨㄛ", "uai": "ㄨㄞ", "ui": "ㄨㄟ",
    "uan": "ㄨㄢ", "un": "ㄨㄣ", "uang": "ㄨㄤ", "ueng": "ㄨㄥ",
    "ü": "ㄩ", "üe": "ㄩㄝ", "üan": "ㄩㄢ", "ün": "ㄩㄣ",
}
_YW = {  # zero-initial spellings
    "yi": "i", "ya": "ia", "ye": "ie", "yao": "iao", "you": "iu",
    "yan": "ian", "yin": "in", "yang": "iang", "ying": "ing",
    "yong": "iong", "yu": "ü", "yue": "üe", "yuan": "üan", "yun": "ün",
    "wu": "u", "wa": "ua", "wo": "uo", "wai": "uai", "wei": "ui",
    "wan": "uan", "wen": "un", "wang": "uang", "weng": "ueng",
}
_TONE_BPMF = {1: "", 2: "ˊ", 3: "ˇ", 4: "ˋ", 5: ""}


def _bpmf_syllable(syl, tone):
    s = syl.lower().replace("u:", "ü").replace("v", "ü")
    if s == "r":                      # erhua suffix
        return "ㄦ"
    if s in ("m", "n", "ng", "hm", "hng"):
        return s
    initial = ""
    if s in _YW:
        final = _YW[s]
    else:
        final = s
        for lat, bp in _INITIALS:
            if s.startswith(lat):
                initial, final = bp, s[len(lat):]
                break
        if initial in ("ㄐ", "ㄑ", "ㄒ") and final.startswith("u"):
            final = "ü" + final[1:]
        if final == "i" and initial in ("ㄓ", "ㄔ", "ㄕ", "ㄖ", "ㄗ", "ㄘ", "ㄙ"):
            final = ""               # zhi chi shi ri zi ci si
    body = initial + _FINALS.get(final, final)
    if tone == 5:
        return "˙" + body
    return body + _TONE_BPMF.get(tone, "")


def bopomofo(numbered):
    """'ni3 hao3' -> 'ㄋㄧˇ ㄏㄠˇ'."""
    out = []
    for part in numbered.split():
        m = _SYL.match(part.replace("u:", "ü"))
        if not m:
            out.append(part)
            continue
        out.append(_bpmf_syllable(m.group(1), int(m.group(2))))
    return " ".join(out)
