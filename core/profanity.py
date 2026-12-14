"""Find offensive words in user text so the UI can blur them.

mask(text) -> (segments, flagged)
    segments: [{"t": "plain text", "b": False}, {"t": "••••", "b": True}, ...]
    Blurred segments carry a same-length placeholder, never the original word,
    so the offensive text is not sent to the browser at all.

How matching works
    * Whole words only ("class", "assistant", "pass" are never flagged for containing "ass").
    * Common disguises are caught: repeated letters (fuuuck), symbols and digits (sh!t, a55),
      separators (f.u.c.k, f-u-c-k), star masking (f*ck) and spaced letters (f u c k).
    * Plain suffixes are allowed (fucking, bitches, shitty).

To change what is blurred, edit WORDS below. No other code needs to change.
"""
import re

# English and common Hinglish abuse. Lower case, plain spelling.
WORDS = {
    "fuck", "shit", "bitch", "bastard", "asshole", "ass", "dick", "dickhead", "cunt", "piss",
    "slut", "whore", "retard", "faggot", "fag", "nigger", "nigga", "twat", "wanker", "prick",
    "bullshit", "motherfucker", "dumbass", "jackass", "douchebag", "douche", "bollocks",
    "slutty", "shitty",
    # Hinglish
    "madarchod", "behenchod", "bhenchod", "benchod", "bhosdike", "bhosdi", "bhosda", "chutiya",
    "chutiye", "chut", "gandu", "gaand", "lund", "randi", "harami", "haramzada", "haramkhor",
    "lavde", "lauda", "kamina", "kamine", "kutiya",
}

PLACEHOLDER = "•"
_SUFFIX = r"(?:s|es|ed|er|ers|ing|in|y|z)?"
_EDGE = ".,;:!?\"'()[]{}<>“”‘’…"   # punctuation stripped from the ends of a word
_LEET = str.maketrans({"@": "a", "$": "s", "0": "o", "1": "i", "!": "i",
                       "3": "e", "4": "a", "5": "s", "7": "t", "+": "t"})
_ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿"), None)


def _word_pattern(word: str) -> str:
    """'fuck' -> 'f+u+c+k+' ; 'ass' -> 'a+s{2,}' so a lone 'as' never matches."""
    parts = []
    for m in re.finditer(r"(.)\1*", word):
        ch, n = m.group(1), len(m.group(0))
        parts.append(f"{re.escape(ch)}{{{n},}}" if n > 1 else f"{re.escape(ch)}+")
    return "".join(parts)


_BAD = re.compile("(?:" + "|".join(_word_pattern(w) for w in sorted(WORDS, key=len, reverse=True)) + ")" + _SUFFIX)


def _normalise(token: str) -> str:
    t = token.lower().translate(_ZERO_WIDTH)
    t = re.sub(r"(?<=\w)[.\-_'’](?=\w)", "", t)      # f.u.c.k  /  f-u-c-k
    return t.translate(_LEET)                         # sh!t, a55, f4g


def _is_bad(core: str) -> bool:
    t = _normalise(core)
    if "*" in t:                                      # f*ck, sh*t
        if len(t.replace("*", "")) < 2 or len(t) > 20:
            return False
        rx = re.compile("".join("[a-z]" if c == "*" else re.escape(c) for c in t))
        return any(rx.fullmatch(w) for w in WORDS)
    return bool(_BAD.fullmatch(t))


def _tokens(text: str):
    """Yield (start, end, core) for each whitespace-separated word, minus edge punctuation."""
    for m in re.finditer(r"\S+", text):
        tok = m.group(0)
        s, e = 0, len(tok)
        while s < e and tok[s] in _EDGE:
            s += 1
        while e > s and tok[e - 1] in _EDGE:
            e -= 1
        if e > s:
            yield m.start() + s, m.start() + e, tok[s:e]


def _bad_ranges(text: str):
    toks = list(_tokens(text))
    ranges = [(s, e) for s, e, core in toks if _is_bad(core)]

    # spaced-out letters: "f u c k"
    single = lambda core: len(core) == 1 and (core.isalnum() or core in "@$")  # noqa: E731
    i = 0
    while i < len(toks):
        if not single(toks[i][2]):
            i += 1
            continue
        j = i
        while j < len(toks) and single(toks[j][2]):
            j += 1
        run = toks[i:j]
        for a in range(len(run)):
            for b in range(a + 3, min(len(run), a + 12) + 1):
                if _is_bad("".join(t[2] for t in run[a:b])):
                    ranges.append((run[a][0], run[b - 1][1]))
        i = j

    ranges.sort()
    merged = []
    for s, e in ranges:
        if merged and s <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], e))
        else:
            merged.append((s, e))
    return merged


def mask(text: str):
    ranges = _bad_ranges(text)
    segments, pos = [], 0
    for s, e in ranges:
        if s > pos:
            segments.append({"t": text[pos:s], "b": False})
        segments.append({"t": PLACEHOLDER * min(e - s, 24), "b": True})
        pos = e
    if pos < len(text):
        segments.append({"t": text[pos:], "b": False})
    return segments, bool(ranges)
