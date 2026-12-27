"""What a typed word finds, for every search field: accents, mistyped words and whole questions.

Nothing here draws or asks anything. Texts are compared as fold() returns them, on both sides.
"""
from __future__ import annotations

import unicodedata

# Letters of their own that no accent makes, and what people type for them without that keyboard.
PLAIN = str.maketrans({"ø": "o", "ł": "l", "đ": "d", "ð": "d", "ı": "i", "æ": "ae", "œ": "oe", "þ": "th", "’": "'"})
# What a question has around its subject: "how do I take a screenshot" means "take screenshot".
FILLER = frozenset("a all an and are between can change did do does find for from get go how i in into is it make me my no not of on open please set "
                   "show something still the this to too turn use want what when where which why with work working works you your".split())


def fold(text: str) -> str:
    """Return a text as searches compare it: no capitals and no accents, and ß is ss."""
    if text.isascii():
        return text.lower()
    apart = unicodedata.normalize("NFKD", text.casefold()).translate(PLAIN)
    return "".join(c for c in apart if not unicodedata.combining(c)) or text


def words(query: str) -> list[str]:
    return fold(query).split()


def subject(typed: list[str]) -> list[str]:
    """Return the words of a question that say what it is about, or [] if that is all of them or none."""
    left = [s for w in typed if (s := w.strip("?!.,'\"")) and s not in FILLER]
    return left if left != typed else []


def mistyped(word: str, name: str) -> bool:
    """Return whether a word is the beginning of a name with a slip in it: a letter wrong, missing,
    too many, or two the wrong way round. Two slips are allowed from eight letters on, none below
    four. The last letter of a short word has to be right, or "cale" would find "calculator", and
    the first one, or "night" would find "right".
    """
    n = len(word)
    if n < 4 or len(name) < n - 2:
        return False
    if n < 6 and (word[0] != name[0] or word[-1] not in name[n - 2:n + 1]):
        return False
    slips = 2 if n >= 8 else 1
    # A letter that the name doesn't have at all is a slip. This is 5 times quicker for most names.
    return len(set(word).difference(name)) <= slips and _slips(word, name, slips)


def _slips(a: str, b: str, left: int) -> bool:
    i = 0
    while i < len(a) and i < len(b) and a[i] == b[i]:
        i += 1
    if i == len(a):
        return True
    if not left:
        return False
    a, b = a[i:], b[i:]
    return (_slips(a[1:], b[1:], left - 1) or _slips(a[1:], b, left - 1) or _slips(a, b[1:], left - 1)
            or (a[1:2] == b[:1] != "" and a[:1] == b[1:2] and _slips(a[2:], b[2:], left - 1)))


def far(word: str, name: str) -> int:
    """Return how far a word is from the beginning of a name: 0 is it, 3 is another word.

    A slip is seldom in the first letter: "sreen" means screen and not green.
    """
    return 0 if name.startswith(word) else 3 if not mistyped(word, name) else 1 if word[0] == name[0] else 2


def sieve(items: list, typed: list[str], text) -> tuple[list, list[str]]:
    """Return the items whose text has every typed word, and the words that were looked for.

    If there are none: those that a question is about, and then those with a word mistyped.
    """
    if not typed:
        return list(items), []
    for these in filter(None, (typed, subject(typed))):
        if hits := [it for it in items if all(w in text(it) for w in these)]:
            return hits, these
    for these in filter(None, (typed, subject(typed))):
        if hits := [it for it in items if all(w in text(it) or any(mistyped(w, t) for t in text(it).split()) for w in these)]:
            return hits, these
    return [], typed


def score(w: str, name: str, parts: list, keys: list, exe: str, desc: str) -> float | None:
    """Return how well one typed word fits an entry, or None if it doesn't. All of it is folded.

    From best to worst: the name, other terms for it (keywords, generic name, program), the
    description, a mistyped name, and the letters in this order ("frfx").
    """
    if name == w:
        return 100
    if name.startswith(w):
        return 90
    if any(p.startswith(w) for p in parts):
        return 80
    if w in keys:
        return 55                                  # "lock" is the power menu's before it is in "Clocks"
    if any(w in k.split() for k in keys):
        return 53                                  # "word" in "Microsoft Word", before "Passwords"
    if len(w) > 3 and w in name:
        return 52
    if any(k.startswith(w) for k in keys):
        return 50
    if exe.startswith(w):
        return 48
    if len(w) > 1 and "".join(p[0] for p in parts).startswith(w):
        return 45                                  # initials: "vsc" for Visual Studio Code
    if any(w in k for k in [name, *keys]) or w in exe:
        return 35                                  # also "hot" in "screenshot"
    if far(w, name) == 1:
        return 29                                  # before "edit": "exit" is a keyword of a shortcut (30)
    if any(far(w, p) == 1 for p in parts):
        return 28
    if w in desc:
        return 25
    if any(far(w, k) == 1 for k in keys):
        return 20
    if len(w) > 2 and w[0] == name[:1]:
        at = 0
        for ch in w:
            at = name.find(ch, at) + 1
            if not at:
                return None
        return 15
    return None

