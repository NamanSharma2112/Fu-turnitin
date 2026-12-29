"""Finds the likeliest title in a printed reference. Good enough to search with, but never proof of anything."""

from __future__ import annotations

import re

from .models import Reference
from .printed import content, join_broken_words, separate_years
from .text import fold, plain
from .uncapitalised import with_capitals
from .wordlists import ARXIV_NUMBER, ARXIV_SUBJECT, PARTICLES

_NOT_IN_TITLE = re.compile(  # where to find the work, and who else wrote it
    r"(?:https?://|www\.)\S+|\bdoi\s*:?\s*10\.\S+|\barxiv\s+preprint\b|\barxiv\s*:\s*\S+"
    rf"|(?:\bpreprint\s+)?\b{ARXIV_NUMBER}\b|\[\s*{ARXIV_SUBJECT}(?:\.[a-z-]+)?\s*\]"
    r"|\band references therein\b|[\[(][^\])]{2,60}\bcollaborations?[\])]",
    re.I,
)
_QUOTED = re.compile(  # a quotation inside a sentence isn't the title, and one before a volume number is the journal
    r"(?:^|(?<=[^\w\s])\s*|(?<=\d)\s+)"
    r"(?:[“\"„«]\s*(.{8,300}?)\s*[”\"“»]|[‘'](?=\w)(.{12,300}?)(?<=[\w?!.,])[’'](?!\w))"
    r"(?!,?\s*(?:\d|[Nn]r\b|[Nn]o\b|[Vv]ol\b))"
)
_DATE = re.compile(
    r"[(\[]?\b(?:1[5-9]|20)\d\d[a-z]?(?:\s?[-–/]\s?\d{2,4})?"
    r"(?:,?\s+[A-Z][a-z]+\.?(?:\s+\d{1,2}(?:\s?[-–]\s?\d{1,2})?)?(?=[)\]]))?[.,]?[)\]]?\s*(?:[.,:;]*\s+(?=\S)|\.(?=[^\W\d_a-z]))"
    r"|[(\[](?:n\.\s?d\.|s\.\s?f\.|o\.\s?J\.|in press|forthcoming)[)\]]\s*[.,:;]?\s+",
    re.I,
)
_PUBLISHER = (
    r"(?:Press|Presses|Publications?|Publish\w+|Verlag|Books|Universit\w+|Universidade?|Editions?|Éditions?|Editora|"
    r"Editorial|Ediciones|Routledge|Springer|Wiley|Sage|Elsevier|McGraw|Penguin|Macmillan|Palgrave|Academic|"
    r"Ph\.?\s?D|(?:doctoral|master\S*)\s(?:thesis|dissertation)|Dissertation|Thesis|(?:Working|Discussion)\sPaper)"
)
_ENDS = re.compile(
    r"(?<!\b[A-Z])(?:\.|[?!],?)[\"”’]?\s+(?=[^\W\d_a-z]|\d|[\[(])"  # a new sentence, but not after an initial
    r"|(?<=[a-zß-ÿ])\.(?=[A-Z][a-z]+\s)"  # a full stop with its space missing
    r"|\s*[,.;]?\s+(?:[Ii]n|IN|[Ww]|[Dd]ans|[Ee]m|[Ee]n)\s*:\s|[.,]\s+[Ii]n\s+(?=[A-Z])"  # "in: Proceedings of ..."
    rf"|\s*[(\[](?=[^)\]]*(?:{_PUBLISHER}|Eds?\b|Hrsg|Unpublished|Report|Vol|No\.|\d{{4}}|\d\s?(?:st|nd|rd|th)\b|ed\.))"
    rf"|[,.;]\s+(?=[^,.;()]{{0,45}}\b{_PUBLISHER}\b)"
    r"|,\s+(?=(?:[^\W\d_a-z][\w&]*\.?,?\s+){1,8}(?:\(?\d|[Vv]ol|[Nn]o\b|[Nn]r\b|v\.|n\.|[Bb]d))",  # "Land Economics 63"
)
_FIRST_STOP = re.compile(r"(?<!\b[A-Z])\.\s+(?=[^\W\d_a-z])")
_WEB_WORDS = re.compile(r"(?:retrieved|available|accessed|disponible|disponível|verfügbar|abgerufen|consulté)\b", re.I)
_WORD = re.compile(r"[^\W\d_][\w'’-]*")
_JOINERS = {"and", "und", "et", "al", "y", "e", "en", "och", "og"}
_COLON = re.compile(r"^.{3,500}?\b(?:[A-Z]{1,3}\.?|al\.?|[Ee]ds?\.?\)?)\s?:\s+")  # "Kuntzer J, Eggle D: The Roche ..."
_SMALL = {"of", "for", "the", "on", "in", "to", "at", "de", "des", "du", "für", "pour", "para", "per", "do", "da"}


def guess_title(reference: Reference) -> str:
    if reference.title:
        return reference.title
    text = " ".join(separate_years(_NOT_IN_TITLE.sub(" ", join_broken_words(plain(reference.raw)))).split())
    text = with_capitals(text)
    if (quoted := _QUOTED.search(text)) and len(content(fold(_first(quoted)).split())) >= 2:
        return _first(quoted).strip(" ,.;")
    start = _after_names(text)
    if start is not None:
        end = _ENDS.search(text, start + 3)
        title = text[start : end.start() if end else None].strip(" ,;:.")
        if _WEB_WORDS.match(title):  # a web page: "World Bank data (2017). Retrieved from ..."
            title = text[:start].split("(")[0].strip(" ,;:.")
        words = content(fold(title).split())
        if len(words) >= 2 and not all(w.isdigit() for w in words):
            return title
    return _best_piece(text)


def _first(match: re.Match[str]) -> str:
    return next(g for g in match.groups() if g)


def _after_names(text: str) -> int | None:
    """Where the names end and the title begins."""
    date = _DATE.search(text)
    if date and _are_names(text[: date.start()]) and (date.start() or date.group()[0] in "(["):
        return date.end()
    if (colon := _COLON.match(text)) and _are_names(colon.group()[:-2].rstrip(" :")):
        return colon.end()
    if (stop := _FIRST_STOP.search(text)) and _are_names(text[: stop.start()]):
        return stop.end()
    # With no date there, the first ordinary word is part of the title, which began at the last comma or full stop.
    for word in _WORD.finditer(text):
        if word.group()[0].islower() and re.split("[-’']", word.group())[0] not in _JOINERS | PARTICLES:
            before = [m.end() for m in re.finditer(r"[.,:;)]\s+|\bal[.:]\s+", text[: word.start()])]
            return before[-1] if before else 0
    return None


def _are_names(text: str) -> bool:
    if re.search(r"\d|:", text):
        return False
    words = _WORD.findall(text)
    lower = [w for w in words if w[0].islower() and len(w) > 1]
    ordinary = [w for w in lower if re.split("[-’']", w)[0] not in _JOINERS | _SMALL | PARTICLES]
    small = [w for w in lower if w in _SMALL - PARTICLES]
    return len(ordinary) <= (1 if len(words) <= 3 else 0) and len(small) <= 3


_PIECES = re.compile(
    r"[.?!]\s+|[“”\"„«»|]|:\s+(?=[^\W\d_a-z])|[(\[]?\b(?:1[5-9]|20)\d\d[a-z]?\b[)\]]?[.,:;]?|\s[-–—]\s"
)


def _best_piece(text: str) -> str:
    """When the layout isn't clear: the piece with the most long words and the fewest initials and numbers.

    Nothing, if no piece has clearly more of the first than of the others. Then there probably is no title.
    """

    def score(piece: str) -> float:
        words = re.findall(r"[^\W_]+", piece)
        long_words = sum(len(w) >= 4 and not w.isdigit() for w in words)
        initials = sum(len(w) <= 2 and w.isupper() for w in words)
        return long_words - 1.5 * initials - sum(w.isdigit() for w in words) - piece.count(",") - piece.count("&") / 2

    best = max((p.strip(" ,;:.") for p in _PIECES.split(text)), key=score, default="")
    return best if score(best) > 1 else ""
