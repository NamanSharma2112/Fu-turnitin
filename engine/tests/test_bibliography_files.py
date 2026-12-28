"""Reading .bib and .ris files, including the untidy ones people really have."""

from __future__ import annotations

import pytest
from thesis_checker import read
from thesis_checker.models import Document, Person, RefType
from thesis_checker.readers import UnreadableFile
from thesis_checker.readers.bibtex import delatex
from thesis_checker.readers.fields import find_arxiv, find_doi, find_year


def bib(text: str) -> Document:
    return read(text.encode(), ".bib")


def ris(text: str) -> Document:
    return read(text.encode(), ".ris")


class TestIdentifiers:
    @pytest.mark.parametrize(
        ("text", "doi"),
        [
            ("https://doi.org/10.1000/ABC.", "10.1000/abc"),
            ("(doi: 10.1000/abc)", "10.1000/abc"),
            ("doi:10.1016/S0140-6736(97)11096-0.", "10.1016/s0140-6736(97)11096-0"),
            ("https://doi.org/10.1002%2Fabc.123", "10.1002/abc.123"),
            ("Pages 10.1 to 10.9", None),
            # an older kind, with angle brackets inside
            ("10.1002/(SICI)1097-0258(1998)17:8<873::AID-SIM779>3.0.CO;2-I.", "10.1002/(sici)1097-0258(1998)17:8<873::aid-sim779>3.0.co;2-i"),
            ("https://doi.org/10.1002/(SICI)1097-0258(1998)17:8%3C873::AID-SIM779%3E3.0.CO;2-I", "10.1002/(sici)1097-0258(1998)17:8<873::aid-sim779>3.0.co;2-i"),
            ("<https://doi.org/10.1000/abc>", "10.1000/abc"),
            # broken at the end of a line, and printed twice with nothing in between
            ("doi:10.4194/1303-2712- v12_4_21", "10.4194/1303-2712-v12_4_21"),
            ("https://doi.org/10.1000/abc.12https://doi.org/10.1000/abc.12", "10.1000/abc.12"),
            ("https://doi.org/10.1000/abc.1210.1000/abc.12", "10.1000/abc.12"),
        ],
    )  # fmt: skip
    def test_doi(self, text: str, doi: str | None) -> None:
        assert find_doi(text) == doi

    @pytest.mark.parametrize(
        ("text", "arxiv"),
        [
            ("arXiv:1706.03762v5", "1706.03762"),
            ("https://arxiv.org/pdf/1706.03762", "1706.03762"),
            ("hep-ph/0307376", "hep-ph/0307376"),
            ("Policy report 1706.03762", None),
        ],
    )
    def test_arxiv(self, text: str, arxiv: str | None) -> None:
        assert find_arxiv(text) == arxiv

    @pytest.mark.parametrize(
        ("text", "year"), [("2019-05-01", 2019), ("c. 1850", 1850), ("n.d.", None), ("12019", None)]
    )
    def test_year(self, text: str, year: int | None) -> None:
        assert find_year(text) == year


class TestBibtex:
    def test_an_ordinary_entry(self) -> None:
        document = bib(
            """@article{kahneman1979,
              author  = {Kahneman, Daniel and Tversky, Amos},
              title   = {Prospect Theory: {An} Analysis of Decision under Risk},
              journal = "Econometrica",
              year    = 1979, volume = {47}, number = {2}, pages = {263--291},
              doi     = {10.2307/1914185}
            }"""
        )
        (reference,) = document.references
        assert reference.label == "kahneman1979"
        assert reference.type is RefType.ARTICLE
        assert reference.title == "Prospect Theory: An Analysis of Decision under Risk"
        assert reference.authors == [Person(family="Kahneman", given="Daniel"), Person(family="Tversky", given="Amos")]
        assert (reference.year, reference.venue, reference.doi) == (1979, "Econometrica", "10.2307/1914185")
        assert reference.raw == (
            "Kahneman, Daniel; Tversky, Amos (1979). Prospect Theory: An Analysis of Decision under Risk. "
            "Econometrica, 47(2), 263-291. https://doi.org/10.2307/1914185"
        )

    @pytest.mark.parametrize(
        ("source", "expected"),
        [
            (r"M{\"u}ller", "Müller"),
            (r"M\"{u}ller", "Müller"),
            (r"Garc{\'\i}a", "García"),
            (r"{\v{S}}koda \c{C}elik", "Škoda Çelik"),
            (r"{\O}ystein S{\o}rensen", "Øystein Sørensen"),
            (r"Research \& Development", "Research & Development"),
            (r"The \emph{Origin} of \textbf{Species}", "The Origin of Species"),
            (r"$\alpha$-synuclein", "α-synuclein"),
            ("pages 1--5 --- a ``note''", "pages 1–5 — a “note”"),
        ],
    )
    def test_latex_becomes_plain_text(self, source: str, expected: str) -> None:
        assert delatex(source) == expected

    def test_names_in_every_form(self) -> None:
        entry = "@book{a, title={T one}, author={van der Berg, Jr., Anna and Ludwig van Beethoven and {World Health Organization} and others}}"
        (reference,) = bib(entry).references
        assert [str(a) for a in reference.authors] == [
            "Anna van der Berg",
            "Ludwig van Beethoven",
            "World Health Organization",
        ]
        assert reference.more_authors

    def test_abbreviations_are_filled_in(self) -> None:
        (reference,) = bib(
            '@string{ecta = "Econometrica"}\n@article{a, title={T one}, author={Lee, Ann}, journal=ecta # { Letters}, month=jan}'
        ).references
        assert reference.venue == "Econometrica Letters"

    def test_comments_and_preambles_are_not_references(self) -> None:
        text = "@comment{x, title={No}}\n@preamble{ {\\newcommand{\\x}{y}} }\nStray text.\n@misc{a, title={Yes indeed}, author={Lee, Ann}}"
        assert [r.title for r in bib(text).references] == ["Yes indeed"]

    def test_a_missing_bracket_costs_one_entry_not_the_file(self) -> None:
        text = "@article{broken, title={Never closed, author={Lee, Ann}\n@article{fine, title={All good}, author={Lee, Ann}}\n"
        document = bib(text)
        assert [r.title for r in document.references] == ["All good"]
        assert any("line 1" in note for note in document.notes)

    def test_duplicate_keys_are_mentioned(self) -> None:
        entry = "@misc{same, title={Title %d}, author={Lee, Ann}}\n"
        assert any("same" in note for note in bib(entry % 1 + entry % 2).notes)

    def test_arxiv_papers_are_recognised(self) -> None:
        (reference,) = bib(
            "@article{a, title={Attention}, author={Vaswani, Ashish}, journal={arXiv preprint arXiv:1706.03762}, year={2017}}"
        ).references
        assert (reference.type, reference.arxiv) == (RefType.PREPRINT, "1706.03762")

    def test_a_web_page(self) -> None:
        (reference,) = bib(
            r"@misc{a, title={Data}, author={{World Bank}}, howpublished={\url{https://data.example.org/a_b}}}"
        ).references
        assert reference.type is RefType.WEB
        assert "https://data.example.org/a_b" in reference.raw

    @pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig", "cp1252", "utf-16"])
    def test_encodings(self, encoding: str) -> None:
        text = "@book{a, title={Über Flüsse}, author={Müller, Jörg}}"
        assert read(text.encode(encoding), ".bib").references[0].title == "Über Flüsse"

    @pytest.mark.parametrize("data", [b"", b"Just some text", b"@comment{nothing here}"])
    def test_a_file_without_references_says_so(self, data: bytes) -> None:
        with pytest.raises(UnreadableFile, match="No references"):
            read(data, ".bib")

    def test_a_program_is_not_a_bibliography(self) -> None:
        with pytest.raises(UnreadableFile):
            read(b"\x7fELF\x00\x00\x00", ".bib")

    def test_thousands_of_open_brackets_do_no_harm(self) -> None:
        with pytest.raises(UnreadableFile):
            bib("@article{a, title=" + "{" * 100_000)


class TestRis:
    def test_an_ordinary_entry(self) -> None:
        document = ris(
            "TY  - JOUR\nID  - k79\nAU  - Kahneman, Daniel\nAU  - Tversky, Amos\nTI  - Prospect Theory\nT2  - Econometrica\n"
            "PY  - 1979/03\nVL  - 47\nIS  - 2\nSP  - 263\nEP  - 291\nDO  - 10.2307/1914185\nER  - \n"
        )
        (reference,) = document.references
        assert (reference.label, reference.type, reference.year) == ("k79", RefType.ARTICLE, 1979)
        assert [a.family for a in reference.authors] == ["Kahneman", "Tversky"]
        assert (reference.venue, reference.doi) == ("Econometrica", "10.2307/1914185")
        assert "47(2), 263-291" in reference.raw

    def test_several_entries_with_windows_line_ends(self) -> None:
        text = "TY  - BOOK\r\nA1  - Lee, Ann\r\nT1  - First\r\nY1  - 2001//\r\nER  - \r\n\r\nTY  - THES\r\nAU  - Roe, Jo\r\nTI  - Second\r\nER  -\r\n"
        assert [(r.title, r.type) for r in ris(text).references] == [
            ("First", RefType.BOOK),
            ("Second", RefType.THESIS),
        ]

    def test_a_missing_end_mark_is_no_problem(self) -> None:
        text = "TY  - BOOK\nAU  - Lee, Ann\nTI  - First\nTY  - BOOK\nAU  - Roe, Jo\nTI  - Second\n"
        assert [r.title for r in ris(text).references] == ["First", "Second"]

    def test_long_values_run_on(self) -> None:
        (reference,) = ris("TY  - BOOK\nAU  - Lee, Ann\nTI  - A very long title that\n  goes on\nER  - \n").references
        assert reference.title == "A very long title that goes on"

    def test_a_file_without_references_says_so(self) -> None:
        with pytest.raises(UnreadableFile, match="No references"):
            ris("Nothing to see")


def test_other_file_types_are_refused() -> None:
    with pytest.raises(UnreadableFile, match="docx, .bib or .ris"):
        read(b"%PDF-1.7", ".pdf")


def test_the_ending_can_be_in_capitals() -> None:
    assert read(b"@misc{a, title={Yes indeed}, author={Lee, Ann}}", ".BIB").references
