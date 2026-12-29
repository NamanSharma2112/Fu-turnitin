"""Reads .bib files, including the untidy ones people really have."""

from __future__ import annotations

import re
import unicodedata

from ..models import Document, Person, Reference, RefType
from ..text import plain, split_name
from .decode import decode
from .errors import UnreadableFile
from .fields import Fields, find_year

_TYPES = {
    "article": RefType.ARTICLE, "periodical": RefType.ARTICLE, "suppperiodical": RefType.ARTICLE,
    "book": RefType.BOOK, "mvbook": RefType.BOOK, "collection": RefType.BOOK, "proceedings": RefType.BOOK,
    "booklet": RefType.BOOK, "manual": RefType.BOOK, "reference": RefType.BOOK,
    "inbook": RefType.CHAPTER, "incollection": RefType.CHAPTER, "bookinbook": RefType.CHAPTER,
    "inreference": RefType.CHAPTER, "inproceedings": RefType.CONFERENCE, "conference": RefType.CONFERENCE,
    "phdthesis": RefType.THESIS, "mastersthesis": RefType.THESIS, "thesis": RefType.THESIS,
    "techreport": RefType.REPORT, "report": RefType.REPORT, "dataset": RefType.DATASET,
    "online": RefType.WEB, "electronic": RefType.WEB, "www": RefType.WEB, "software": RefType.SOFTWARE,
}  # fmt: skip
_NOT_REFERENCES = {"comment", "preamble", "string", "set", "xdata", "control"}
_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_ENTRY = re.compile(r"@\s*([A-Za-z]+)\s*([{(])")

_ACCENTS = {"`": "\u0300", "'": "\u0301", "^": "\u0302", "~": "\u0303", '"': "\u0308", "=": "\u0304", ".": "\u0307",
            "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a", "d": "\u0323",
            "b": "\u0331"}  # fmt: skip
_SYMBOLS = {"ss": "ß", "o": "ø", "O": "Ø", "l": "ł", "L": "Ł", "aa": "å", "AA": "Å", "ae": "æ", "AE": "Æ", "oe": "œ",
            "OE": "Œ", "i": "i", "j": "j", "dh": "ð", "DH": "Ð", "th": "þ", "TH": "Þ", "dj": "đ", "DJ": "Đ",
            "textendash": "–", "textemdash": "—", "textquoteright": "’", "textquoteleft": "‘",
            "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "kappa": "κ", "lambda": "λ",
            "mu": "μ", "pi": "π", "sigma": "σ", "tau": "τ", "omega": "ω", "Delta": "Δ", "Omega": "Ω",
            "times": "×", "ldots": "…", "dots": "…", "textsuperscript": "", "textsubscript": ""}  # fmt: skip
_ACCENT = re.compile(r"""\\([`'^~"=.])\s*(?:\{\s*(\\[ij]|[^\W\d_])\s*\}|(\\[ij](?![A-Za-z])|[^\W\d_]))""")
_LETTER_ACCENT = re.compile(r"\\([uvHckrdb])(?:\s*\{\s*(\\[ij]|[^\W\d_])\s*\}|\s+([^\W\d_]))")
_COMMAND = re.compile(r"\\([A-Za-z]+)\*?\s?")


def read_bibtex(data: bytes) -> Document:
    text = decode(data)
    references: list[Reference] = []
    notes: list[str] = []
    macros = {m: m for m in _MONTHS}
    seen_keys: set[str] = set()
    at = 0
    while match := _ENTRY.search(text, at):
        kind = match.group(1).lower()
        line = text.count("\n", 0, match.start()) + 1
        body, at = _body(text, match.end(), "}" if match.group(2) == "{" else ")")
        if body is None:
            notes.append(f"The entry on line {line} isn’t closed properly and was skipped.")
            continue
        if kind == "string":
            macros |= _fields(body, macros)
        if kind in _NOT_REFERENCES:
            continue
        key, _, rest = body.partition(",")
        key = key.strip()
        if "=" in key:  # the key was left out
            key, rest = "", body
        fields = _fields(rest, macros)
        if not fields.get("title") and not fields.get("author"):
            notes.append(f"The entry on line {line} has no title or author and was skipped.")
            continue
        if key and key.lower() in seen_keys:
            notes.append(f"The key “{key}” is used more than once (line {line}).")
        seen_keys.add(key.lower())
        references.append(_convert(kind, key, fields).reference(f"r{len(references) + 1}"))
    if not references:
        raise UnreadableFile("No references were found in this .bib file.")
    return Document(kind="bib", references=references, notes=notes)


def _body(text: str, start: int, closer: str) -> tuple[str | None, int]:
    """The text up to the matching bracket, and where to carry on reading."""
    depth, i = 0, start
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if depth == 0 and c == closer:
            return text[start:i], i + 1
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        elif c == "@" and text[i - 1] == "\n" and _ENTRY.match(text, i):
            break  # a new entry starts, so a bracket is missing in this one
        i += 1
    return None, i


def _fields(text: str, macros: dict[str, str]) -> dict[str, str]:
    """`name = value` pairs. Values can be {braced}, "quoted", bare, or joined with #."""
    fields: dict[str, str] = {}
    pattern = re.compile(r"([A-Za-z][\w+:.-]*)\s*=\s*")
    at = 0
    while match := pattern.search(text, at):
        value, at = _value(text, match.end(), macros)
        fields.setdefault(match.group(1).lower(), value.strip())
    return fields


def _value(text: str, i: int, macros: dict[str, str]) -> tuple[str, int]:
    parts: list[str] = []
    while i < len(text):
        while i < len(text) and text[i].isspace():
            i += 1
        if i >= len(text):
            break
        if text[i] == "{":
            end = _closing(text, i + 1, "}")
            parts.append(text[i + 1 : end])
            i = end + 1
        elif text[i] == '"':
            end = _closing(text, i + 1, '"')
            parts.append(text[i + 1 : end])
            i = end + 1
        else:
            bare = re.compile(r"[^\s,#}]*").match(text, i)
            word = bare.group() if bare else ""
            parts.append(macros.get(word.lower(), word))
            i += len(word)
        joined = re.compile(r"\s*#").match(text, i)
        if not joined:
            break
        i = joined.end()
    return "".join(parts), i


def _closing(text: str, i: int, closer: str) -> int:
    depth = 0
    while i < len(text):
        c = text[i]
        if c == "\\":
            i += 1
        elif depth == 0 and c == closer:
            return i
        elif c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
        i += 1
    return len(text)


def _convert(kind: str, key: str, f: dict[str, str]) -> Fields:
    title = delatex(f.get("title", ""))
    if subtitle := delatex(f.get("subtitle", "")):
        title = f"{title}: {subtitle}"
    authors, more = names(f.get("author") or f.get("editor") or "")
    venue = next((f[k] for k in ("journaltitle", "journal", "booktitle", "maintitle", "series") if f.get(k)), "")
    eprint = f.get("eprint", "")
    archive = (f.get("archiveprefix") or f.get("eprinttype") or "").lower()
    url = f.get("url") or f.get("howpublished", "")
    is_arxiv = "arxiv" in " ".join((archive, venue.lower(), url.lower()))
    if is_arxiv and eprint:
        url = url if "arxiv" in url.lower() else f"https://arxiv.org/abs/{eprint}"
    type_ = _TYPES.get(kind, RefType.OTHER)
    if is_arxiv and type_ in (RefType.OTHER, RefType.ARTICLE, RefType.WEB):
        type_ = RefType.PREPRINT
    elif type_ is RefType.OTHER and url:
        type_ = RefType.WEB
    return Fields(
        label=key,
        type=type_,
        title=title,
        authors=authors,
        more_authors=more,
        year=find_year(f.get("year") or f.get("date") or ""),
        venue=delatex(venue),
        volume=delatex(f.get("volume", "")),
        issue=delatex(f.get("number") or f.get("issue") or ""),
        pages=re.sub(r"\s*-+\s*", "-", delatex(f.get("pages") or f.get("eid") or "").replace("–", "-")),
        publisher=delatex(f.get("publisher") or f.get("school") or f.get("institution") or f.get("organization") or ""),
        doi=f.get("doi", "").replace("\\_", "_").replace("{", "").replace("}", ""),
        url=re.sub(r"\\url\s*|[{}]", "", url).replace("\\_", "_").strip(),
    )


def names(value: str) -> tuple[list[Person], bool]:
    """Authors from 'von Last, Jr, First and First Last and {An Organisation} and others'."""
    found: list[Person] = []
    more = False
    for part in _split_and(value):
        if part.lower() == "others" or part.lower().rstrip(".") == "et al":
            more = True
        elif part.startswith("{") and part.endswith("}") and _closing(part, 1, "}") == len(part) - 1:
            found.append(Person(family=delatex(part)))
        else:
            pieces = [delatex(p) for p in _split_top(part, ",")]
            if len(pieces) > 1:
                found.append(Person(family=pieces[0], given=pieces[-1]))
            else:
                found.append(split_name(pieces[0]))
    return [p for p in found if p.family], more


def _split_and(value: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for match in re.finditer(r"[{}]|\s+and\s+", value, re.I):
        if match.group() == "{":
            depth += 1
        elif match.group() == "}":
            depth -= 1
        elif depth == 0:
            parts.append(value[start : match.start()])
            start = match.end()
    parts.append(value[start:])
    return [" ".join(p.split()) for p in parts if p.strip()]


def _split_top(value: str, separator: str) -> list[str]:
    parts, depth, start = [], 0, 0
    for i, c in enumerate(value):
        depth += (c == "{") - (c == "}")
        if c == separator and depth == 0:
            parts.append(value[start:i])
            start = i + 1
    parts.append(value[start:])
    return [p.strip() for p in parts]


def delatex(value: str) -> str:
    """LaTeX to plain text: accents, symbols, and commands such as \\emph."""

    def accent(match: re.Match[str]) -> str:
        letter = (match.group(2) or match.group(3)).lstrip("\\")
        return unicodedata.normalize("NFC", letter + _ACCENTS[match.group(1)])

    if "\\" in value:
        value = re.sub(r"\\([&%$#_{}])", r"\1", value.replace("\\\\", " "))
        value = _LETTER_ACCENT.sub(accent, _ACCENT.sub(accent, value))
        value = _COMMAND.sub(lambda m: _SYMBOLS.get(m.group(1), ""), value)
    value = re.sub(r"(?<!\\)[{}$]", "", value).replace("~", " ")
    value = value.replace("---", "—").replace("--", "–").replace("``", "“").replace("''", "”")
    return plain(value)
