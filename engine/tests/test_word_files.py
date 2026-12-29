"""Reading Word files: the printed list, the data reference managers leave behind, and files made to do harm."""

from __future__ import annotations

import io
import zipfile

import pytest
import word
from thesis_checker import read
from thesis_checker.models import Document, RefType
from thesis_checker.readers import UnreadableFile, package
from word import csl, docx, field, heading, p, run

LIST = [
    "Barro, R. J. (1990). Government spending in a simple model of endogenous growth. Journal of Political Economy, 98(5), S103–S125.",
    "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47(2), 263–291.",
    "Vygotsky, L. S. (1978). Mind in society: The development of higher psychological processes. Harvard University Press.",
]
BODY = p("Growth depends on spending (Barro, 1990). Kahneman and Tversky (1979) disagree, as does Vygotsky (1978).")


def open_(*paragraphs: str, **options: object) -> Document:
    return read(docx(*paragraphs, **options), ".docx")  # type: ignore[arg-type]


def raws(document: Document) -> list[str]:
    return [r.raw for r in document.references]


class TestFindingTheList:
    @pytest.mark.parametrize(
        "title",
        [
            "References",
            "BIBLIOGRAPHY",
            "7. References",
            "Literaturverzeichnis",
            "Works Cited:",
            "Referências bibliográficas",
            "参考文献",
        ],
    )
    def test_under_its_heading(self, title: str) -> None:
        document = open_(heading("Introduction"), BODY, heading(title), *map(p, LIST))
        assert raws(document) == LIST
        assert not document.citation_problems

    def test_a_heading_without_a_heading_style(self) -> None:
        assert raws(open_(BODY, p("REFERENCES"), *map(p, LIST))) == LIST

    def test_the_contents_page_does_not_confuse_it(self) -> None:
        contents = [p("Introduction\t1", style="TOC1"), p("References\t99", style="TOC1")]
        assert raws(open_(*contents, heading("Introduction"), BODY, heading("References"), *map(p, LIST))) == LIST

    def test_it_ends_at_the_next_chapter(self) -> None:
        appendix = [
            heading("Appendix A"),
            p("Interview guide (2019). Questions, prompts, and notes for the first round."),
        ]
        assert raws(open_(BODY, heading("References"), *map(p, LIST), *appendix)) == LIST

    def test_every_chapter_can_have_its_own(self) -> None:
        document = open_(
            heading("One"),
            BODY,
            heading("References", 2),
            p(LIST[0]),
            heading("Two"),
            BODY,
            heading("References", 2),
            *map(p, LIST[1:]),
        )
        assert raws(document) == LIST

    def test_subheadings_inside_the_list_are_left_out(self) -> None:
        assert (
            raws(
                open_(
                    BODY,
                    heading("References"),
                    p("Primary sources"),
                    p(LIST[0]),
                    p("Secondary sources"),
                    *map(p, LIST[1:]),
                )
            )
            == LIST
        )

    def test_no_heading_at_all(self) -> None:
        many = LIST + [
            "Berger, P. L., & Luckmann, T. (1966). The social construction of reality. Garden City: Doubleday.",
            "Rawls, J. (1971). A theory of justice. Cambridge, MA: Harvard University Press.",
        ]
        assert raws(open_(BODY, *map(p, many))) == many

    def test_no_list_at_all_is_explained(self) -> None:
        with pytest.raises(UnreadableFile, match="No reference list was found"):
            open_(heading("Introduction"), p("A short text without any sources."))


class TestSplittingTheList:
    def test_numbers_become_labels(self) -> None:
        document = open_(
            p("As shown [1], [3]."), heading("References"), *(p(f"[{i}] {text}") for i, text in enumerate(LIST, 1))
        )
        assert [r.label for r in document.references] == ["1", "2", "3"]
        assert raws(document) == LIST

    def test_numbers_added_by_word_become_labels(self) -> None:
        document = open_(
            p("As shown [1], [2], [3]."), heading("References"), *(p(text, style="Numbered") for text in LIST)
        )
        assert [r.label for r in document.references] == ["1", "2", "3"]

    def test_line_breaks_can_separate_entries(self) -> None:
        together = "<w:r><w:br/></w:r>".join(run(text) for text in LIST)
        assert raws(open_(BODY, heading("References"), p(together))) == LIST

    def test_an_entry_can_run_over_two_paragraphs(self) -> None:
        assert raws(
            open_(BODY, heading("References"), p(LIST[0]), p("https://doi.org/10.1086/261726"), *map(p, LIST[1:]))
        )[0].endswith("261726")

    @pytest.mark.parametrize(
        "entry",
        [
            "hooks, b. (1994). Teaching to transgress: Education as the practice of freedom. Routledge.",
            "hooks, bell. Teaching to Transgress: Education as the Practice of Freedom. New York: Routledge, 1994.",
            "hooks, b (1994) Teaching to Transgress: Education as the Practice of Freedom. New York: Routledge",
            "boyd, danah m. 2014. It's Complicated: The Social Lives of Networked Teens. Yale University Press.",
            "boyd, d. m., & Ellison, N. B. (2007). Social network sites. Journal of Computer-Mediated Communication, 13.",
            "deFruyt, F. & Mervielde, I. (1998). Personality and interests. European Journal of Personality, 10(5).",
            "deSmit,M.H. and van Duin,J. (1994) Control of translation by mRNA secondary structure. J. Mol. Biol., 244.",
            "d'Errico, Francesco. The Invisible Frontier. Evolutionary Anthropology 12 (2003): 188–202.",
            "al-Khalili, Jim. Quantum: A Guide for the Perplexed. London: Weidenfeld & Nicolson, 2003.",
            "van Dijk, T. A. (2008). Discourse and power. Basingstoke, UK: Palgrave Macmillan.",
        ],
    )
    def test_some_names_have_no_capital(self, entry: str) -> None:
        assert raws(open_(BODY, heading("References"), *map(p, [LIST[0], entry, *LIST[1:]]))) == [
            LIST[0],
            entry,
            *LIST[1:],
        ]

    def test_initials_mark_a_name_even_without_a_full_stop_before_it(self) -> None:
        before = "Goffman, E. (1959) The Presentation of Self in Everyday Life. New York: Anchor"
        entry = "hooks, b. (1994) Teaching to Transgress. New York: Routledge"
        assert raws(open_(BODY, heading("References"), *map(p, [before, entry, *LIST[1:]]))) == [
            before,
            entry,
            *LIST[1:],
        ]

    @pytest.mark.parametrize(
        ("start", "rest"),
        [
            ("Orton, J. (1966). The approach in small", "groups, revisited. The Disabled Reader, 2(3), 235–255, 1966."),
            ("Smith, A. The growth of small", "economies, J. Econ. Growth 12 (2001) 407–443, Kluwer."),
            ("Smith, A. (2001). Growth, crises, and", "small economies, their costs, and taxes. J Econ, 2001;12:4–5."),
            (
                "Lerner, A. (1944). The Economics of Control.",
                "reprinted in N. Kaldor (1978) Essays on Theory. London: Sage.",
            ),
            ("Smith, A. (2001). A theory of small", "towns, a review. Journal of Growth, 2001, 12(3), 4–5."),
        ],
    )
    def test_the_rest_of_a_broken_entry_is_not_a_name(self, start: str, rest: str) -> None:
        assert raws(open_(BODY, heading("References"), *map(p, [start, rest, *LIST]))) == [f"{start} {rest}", *LIST]

    def test_a_dash_repeats_the_author(self) -> None:
        document = open_(
            BODY,
            heading("References"),
            p(LIST[0]),
            p(
                "———. (1991). Economic growth in a cross section of countries. Quarterly Journal of Economics, 106, 407–443."
            ),
        )
        assert document.references[1].raw.startswith("Barro, R. J. (1991). Economic growth")

    def test_the_address_behind_a_link_is_used(self) -> None:
        link = f'<w:hyperlink r:id="rId50">{run("[CrossRef]")}</w:hyperlink>'
        document = open_(
            BODY, heading("References"), p(LIST[0] + " ", link), links={"rId50": "https://doi.org/10.1086/261726"}
        )
        assert document.references[0].doi == "10.1086/261726"


BARRO = csl(
    "Government spending in a simple model of endogenous growth", "Barro, Robert J.", year=1990, DOI="10.1086/261726"
)
MADE_BY = {
    "Zotero": word.zotero("(Barro, 1990)", BARRO),
    "Mendeley Desktop": word.mendeley_desktop("(Barro, 1990)", BARRO),
    "Mendeley Cite": word.mendeley_cite("(Barro, 1990)", BARRO),
    "EndNote": word.endnote("(Barro, 1990)", str(BARRO["title"]), "Barro, Robert J.", year=1990),
    "EndNote, long form": word.endnote_hidden("(Barro, 1990)", str(BARRO["title"]), "Barro, Robert J.", year=1990),
}


class TestReferenceManagers:
    @pytest.mark.parametrize("name", MADE_BY)
    def test_their_data_is_used_instead_of_guessing(self, name: str) -> None:
        document = open_(p("Growth depends on spending ", MADE_BY[name], "."), heading("References"), p(LIST[0]))
        (reference,) = document.references
        assert reference.raw == LIST[0]
        assert reference.title == BARRO["title"]
        assert [str(a) for a in reference.authors] == ["Robert J. Barro"]
        assert (reference.year, reference.type) == (1990, RefType.ARTICLE)
        (citation,) = document.citations
        assert (citation.text, citation.reference_ids) == ("(Barro, 1990)", [reference.id])
        assert not document.citation_problems

    def test_words_own_references_tab(self) -> None:
        cited = field(" CITATION Vyg78 \\l 1033 ", "(Vygotsky, 1978)")
        document = open_(
            p("Language shapes thought ", cited, "."),
            heading("Bibliography"),
            p(LIST[2]),
            sources=word.word_source("Vyg78", "Mind in society", "Vygotsky", "L. S.", 1978),
        )
        (reference,) = document.references
        assert (reference.title, reference.year) == ("Mind in society", 1978)

    def test_a_document_without_a_printed_list(self) -> None:
        document = open_(p("Growth depends on spending ", MADE_BY["Zotero"], "."))
        assert document.references[0].title == BARRO["title"]
        assert any("reference manager" in note for note in document.notes)

    def test_a_cited_work_missing_from_the_printed_list(self) -> None:
        document = open_(
            p("Growth ", MADE_BY["Zotero"], ". Thought (Vygotsky, 1978)."), heading("References"), p(LIST[2])
        )
        assert [(x.kind, "Barro" in x.text) for x in document.citation_problems] == [("not_listed", True)]
        assert len(document.references) == 2

    def test_several_works_in_one_citation(self) -> None:
        other = csl("Mind in society", "Vygotsky, L. S.", year=1978)
        document = open_(
            p("Both ", word.zotero("(Barro, 1990; Vygotsky, 1978)", BARRO, other), "."),
            heading("References"),
            p(LIST[0]),
            p(LIST[2]),
        )
        assert document.citations[0].reference_ids == ["r1", "r2"]

    def test_damaged_data_is_counted_not_fatal(self) -> None:
        broken = field(" ADDIN ZOTERO_ITEM CSL_CITATION {broken", "(Barro, 1990)")
        document = open_(p("Growth ", broken, "."), heading("References"), *map(p, LIST))
        assert any("1 citations" in note or "couldn't be read" in note for note in document.notes)
        assert raws(document) == LIST

    def test_characters_that_cannot_be_saved_are_taken_out(self) -> None:
        """JSON can hold half of an emoji, or a zero. No database takes those, and they can't be sent anywhere."""
        work = csl("Bees \ud83d and\x00 flowers", "Maltz\ud83d, Ann", year=2000)
        document = open_(p("Bees like flowers ", word.zotero("(Maltz, 2000)", work), "."))
        assert document.references[0].title == "Bees and flowers"
        assert "\\u0000" not in document.model_dump_json()

    def test_a_generated_list_needs_no_heading(self) -> None:
        listing = (
            f'<w:p><w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText> ADDIN ZOTERO_BIBL </w:instrText></w:r>'
            f'<w:r><w:fldChar w:fldCharType="separate"/></w:r>{run(LIST[0])}</w:p>{p(LIST[2])}'
            '<w:p><w:r><w:fldChar w:fldCharType="end"/></w:r></w:p>'
        )
        assert raws(open_(p("Growth ", MADE_BY["Zotero"], ". Thought (Vygotsky, 1978)."), listing)) == [
            LIST[0],
            LIST[2],
        ]


class TestWhatIsRead:
    def test_footnotes_count_as_text(self) -> None:
        document = open_(
            p("Some text."), heading("References"), *map(p, LIST[:1]), footnotes=p("See Barro (1990) for details.")
        )
        assert [c.names for c in document.citations] == [["Barro"]]

    def test_deleted_and_hidden_text_is_ignored(self) -> None:
        deleted = "<w:del><w:r><w:delText>(Nobody, 1901)</w:delText></w:r></w:del>"
        hidden = run("(Ghost, 1902)", "<w:vanish/>")
        document = open_(p("Growth (Barro, 1990). ", deleted, hidden), heading("References"), p(LIST[0]))
        assert [c.names for c in document.citations] == [["Barro"]]

    def test_the_text_of_the_thesis_is_not_kept(self) -> None:
        document = open_(
            p(
                "The secret recipe is described at length in this paragraph, which goes on and on for some time before anyone is cited (Barro, 1990)."
            ),
            heading("References"),
            p(LIST[0]),
        )
        assert "secret recipe" not in document.model_dump_json()


class TestHarmfulFiles:
    def test_not_a_zip(self) -> None:
        with pytest.raises(UnreadableFile, match="save it as .docx"):
            read(b"\xd0\xcf\x11\xe0 an old .doc file", ".docx")

    def test_another_kind_of_zip(self) -> None:
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("hello.txt", "hello")
        with pytest.raises(UnreadableFile, match="isn't a Word document"):
            read(buffer.getvalue(), ".docx")

    def test_a_damaged_document(self) -> None:
        with pytest.raises(UnreadableFile, match="damaged"):
            open_(p("text"), **{"word/document.xml": b"<w:document><unclosed>"})

    def test_outside_files_are_never_opened(self, tmp_path: object) -> None:
        attack = b'<!DOCTYPE x [<!ENTITY secret SYSTEM "file:///etc/passwd">]><document><body><p><r><t>&secret;</t></r></p></body></document>'
        with pytest.raises(UnreadableFile, match="DTD"):
            open_(p("text"), **{"word/document.xml": attack})

    def test_a_small_file_that_unpacks_to_a_huge_one(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(package, "MAX_PART", 1_000_000)
        with pytest.raises(UnreadableFile, match="too large"):
            open_(p("text"), **{"word/document.xml": b" " * 5_000_000})

    def test_very_deep_nesting(self) -> None:
        with pytest.raises(UnreadableFile):
            open_(p("text"), **{"word/document.xml": b"<a>" * 50_000 + b"</a>" * 50_000})
