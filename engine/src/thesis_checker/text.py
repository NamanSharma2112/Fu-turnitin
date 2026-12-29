"""Text clean-up for matching. The author's own text is never changed."""

from __future__ import annotations

import html
import re
import unicodedata
from dataclasses import dataclass

from rapidfuzz import fuzz

from .models import Person
from .wordlists import EAST_ASIAN_FAMILY_NAMES, PARTICLES

_TAG = re.compile(r"</?[a-zA-Z][^<>]{0,200}>")
_INITIALS = re.compile(r"(?:[^\W\d_a-z]\.?-?){1,3}")
_SUFFIX = re.compile(r",?\s+(?:jr|sr|ii|iii|iv|ph\.?d|md)\.?\s*$", re.I)
_TOKEN = re.compile(r"[^\W_]+(?:['’ʼ][^\W_]+)*")
_LETTERS = str.maketrans(
    {"ß": "ss", "ø": "o", "Ø": "O", "ł": "l", "Ł": "L", "đ": "d", "Đ": "D", "æ": "ae", "Æ": "AE",
     "œ": "oe", "Œ": "OE", "þ": "th", "Þ": "Th", "ð": "d", "Ð": "D", "ı": "i", "’": "", "ʼ": "", "'": "",
     "α": "alpha", "β": "beta", "γ": "gamma", "δ": "delta", "ε": "epsilon", "κ": "kappa", "λ": "lambda", "μ": "mu",
     "φ": "phi", "ϕ": "phi", "σ": "sigma", "τ": "tau", "ω": "omega", "ﬁ": "fi", "ﬂ": "fl", "\u00ad": "", "\u200b": ""}
)  # fmt: skip
_ARABIC_PREFIX = re.compile(r"(?:ab(?:d|o|u|ou)(?:el|al|ul)|el|al)(?=\w{5})")
_UMLAUTS = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "Ä": "Ae", "Ö": "Oe", "Ü": "Ue", "å": "aa", "ø": "oe"})


def plain(text: str) -> str:
    """Remove markup such as <i> and turn entities into characters."""
    return " ".join(_TAG.sub(" ", html.unescape(html.unescape(text))).split())


def fold_word(word: str) -> str:
    """Lower-case a word and drop accents, so that 'Café' and 'cafe' compare equal."""
    decomposed = unicodedata.normalize("NFKD", word.translate(_LETTERS))
    return "".join(c for c in decomposed if not unicodedata.combining(c)).casefold()


@dataclass(frozen=True)
class Token:
    word: str
    start: int
    end: int


def tokens(text: str) -> list[Token]:
    """Folded words with their positions in `text`."""
    found = ((fold_word(m.group()), m.start(), m.end()) for m in _TOKEN.finditer(text))
    return [Token(word, start, end) for word, start, end in found if word]


def fold(text: str) -> str:
    """A whole string reduced to folded words separated by single spaces."""
    return " ".join(token.word for token in tokens(plain(text)))


def count(number: int, noun: str) -> str:
    """1 reference, 2 references"""
    return f"{number:,} {noun}{'' if number == 1 else 's'}"


def similarity(a: str, b: str) -> float:
    """How alike two folded strings are, from 0 to 1."""
    return fuzz.ratio(a, b) / 100


def spell_out(word: str) -> str:
    """With "ue" for "ü": in some databases Kühn is Kuhn, and in others Kuehn."""
    return fold(word.translate(_UMLAUTS))


def family_keys(person: Person) -> set[str]:
    """Spellings under which a person's family name may appear in a reference."""
    keys: set[str] = set()
    for name in (fold(person.family), spell_out(person.family)):
        words = name.split()
        solid = [w for w in words if w not in PARTICLES] or words
        keys.update(w for w in solid if len(w) > 1)
        if len(words) > 1:
            keys.add("".join(words))
    keys |= {_ARABIC_PREFIX.sub("", key, count=1) for key in keys}  # Aboelmaaty, El-Maaty
    # "Álvaro Marchesi Ullastres" is cited as Marchesi, and a database doesn't say which part is the family name.
    keys |= {fold(w) for w in person.given.split()[1:] if len(w) >= 4 and w.isalpha()}
    # Databases often store East Asian names with the family name first, as in "KIM Dae-wook".
    if (first := fold(person.given)) in EAST_ASIAN_FAMILY_NAMES:
        keys.add(first)
    return keys


def same_name(key: str, word: str) -> bool:
    """Equal, or close enough to be the same name with a typo or another transliteration."""
    if key == word:
        return True
    if min(len(key), len(word)) < 4 or key[0] != word[0]:
        return False
    return sorted(key) == sorted(word) or (min(len(key), len(word)) >= 5 and fuzz.ratio(key, word) >= 82)


def split_name(name: str) -> Person:
    """Split 'Family, Given' or 'Given Family'. Particles stay with the family name."""
    name = _SUFFIX.sub("", plain(name))
    if "," in name:
        family, given = name.split(",", 1)
        return Person(family=family.strip(), given=given.strip())
    words = name.split()
    if len(words) < 2:
        return Person(family=name)
    if _INITIALS.fullmatch(words[-1]) and not _INITIALS.fullmatch(words[0]):  # Jiang ZD
        return Person(family=" ".join(words[:-1]), given=words[-1])
    cut = len(words) - 1
    while cut > 1 and fold_word(words[cut - 1]) in PARTICLES:
        cut -= 1
    return Person(family=" ".join(words[cut:]), given=" ".join(words[:cut]))
