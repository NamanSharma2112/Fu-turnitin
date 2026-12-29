"""When a record is the work a reference means, and which details count as wrong.

These are the rules that decide what the author is told, so each case is a reference as somebody might print it.
"""

from __future__ import annotations

import pytest
from thesis_checker.compare import Printed, Verdict, compare
from thesis_checker.models import Person, Record, Reference, RefType


def record(title: str, *names: str, year: int | None = None, **details: object) -> Record:
    authors = [Person(family=n.split(", ")[0], given=n.partition(", ")[2]) for n in names]
    return Record(service="Test", title=title, authors=authors, years=[year] if year else [], **details)  # type: ignore[arg-type]


PROSPECT = record(
    "Prospect Theory: An Analysis of Decision under Risk",
    "Kahneman, Daniel",
    "Tversky, Amos",
    year=1979,
    venue="Econometrica",
    volume="47",
    first_page="263",
    last_page="291",
    type=RefType.ARTICLE,
)
RESNET = record(
    "Deep Residual Learning for Image Recognition",
    "He, Kaiming",
    "Zhang, Xiangyu",
    "Ren, Shaoqing",
    "Sun, Jian",
    year=2016,
    venue="2016 IEEE Conference on Computer Vision and Pattern Recognition (CVPR)",
    first_page="770",
    last_page="778",
    type=RefType.CONFERENCE,
)
SLOW = record(
    "Thinking, Fast and Slow", "Kahneman, Daniel", year=2011, venue="Farrar, Straus and Giroux", type=RefType.BOOK
)


def check(raw: str, against: Record, **fields: object) -> Verdict:
    return compare(Printed(Reference(id="r1", raw=raw, **fields)), against)  # type: ignore[arg-type]


def wrong(verdict: Verdict) -> list[str]:
    assert verdict.same_work
    return [d.field for d in verdict.differences]


@pytest.mark.parametrize(
    "raw",
    [
        # the common styles
        "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47(2), 263–291.",
        "Kahneman D, Tversky A. Prospect theory: an analysis of decision under risk. Econometrica. 1979;47(2):263-91.",
        "D. Kahneman and A. Tversky, “Prospect theory: An analysis of decision under risk,” Econometrica, vol. 47, pp. 263–291, 1979.",
        "Kahneman, Daniel, and Amos Tversky. 1979. “Prospect Theory: An Analysis of Decision under Risk.” Econometrica 47: 263-91.",
        "KAHNEMAN, D.; TVERSKY, A. Prospect theory: an analysis of decision under risk. Econometrica, v. 47, p. 263-291, 1979.",
        # shortened
        "Kahneman, D. et al. (1979) Prospect theory. Econometrica 47, 263-291",
        "Kahneman, D., Tversky, A., 1979. Prospect theory: an analysis of decision under risk.",
        # damaged on the way out of a PDF
        "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analy- sis of deci-sion under risk. Econometrica, 47, 263.",
        "Kahneman, D., & Tversky, A. (1979). Prospect the ory: An analysis of decision under risk. Econometrica, 47, 263.",
        # small slips that don't stop anybody from finding it
        "Kahneman, D., & Tversky, A. (1979). Prospect theory: Analysis of decisions under risk. Econometrica, 47, 263-291.",
        "Kahnemann, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291.",
    ],
)
def test_a_correct_reference_in_any_style_is_verified(raw: str) -> None:
    assert check(raw, PROSPECT).agrees


@pytest.mark.parametrize(
    ("raw", "field"),
    [
        ("Kahneman, D., & Tversky, A. (1997). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291.", "year"),
        ("Kahneman, D., & Thaler, R. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291.", "authors"),
        ("Okafor, B., & Lindqvist, P. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291.", "authors"),
        ("Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of memory under stress. Econometrica, 47, 263-291.", "title"),
        ("Kahneman, D., & Tversky, A. (1979). Prospect theory: A model of consumer choice. Econometrica, 47, 263-291.", "title"),
    ],
)  # fmt: skip
def test_a_wrong_detail_is_pointed_out(raw: str, field: str) -> None:
    assert wrong(check(raw, PROSPECT)) == [field]


def test_a_difference_shows_both_sides() -> None:
    raw = (
        "Kahneman, D., & Thaler, R. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263."
    )
    difference = check(raw, PROSPECT).differences[0]
    assert "Thaler" in difference.printed
    assert difference.found == "Daniel Kahneman, Amos Tversky"


@pytest.mark.parametrize(
    "raw",
    [
        # An invented title that begins like a real one
        "He, K., Zhang, X., Ren, S., & Sun, J. (2016). Deep residual learning for crop insurance pricing in Kenya. Agricultural Finance, 3.",
        # The right title with nobody's name to compare, and nothing else that points to it
        "Deep residual learning for image recognition. 2009. Unpublished notes.",
        # Made-up authors, and neither the journal nor the pages of the real one
        "Okafor, B. (2016). Deep residual learning for image recognition. African Journal of Imaging, 12, 1-9.",
        # Nothing in common
        "Okafor, B. (2016). Trade routes of the southern Sahara. Lagos: University Press.",
    ],
)
def test_a_lookalike_is_not_the_same_work(raw: str) -> None:
    assert not check(raw, RESNET).same_work


def test_sharing_a_page_number_and_a_surname_is_only_chance() -> None:
    paper = record("Growth of wheat seedlings under drought", "Alvarez, Marta", "Sueldo, Rita", year=1996,
                   venue="Cereal Research Communications", volume="24", first_page="101", last_page="107")  # fmt: skip
    other = record("A survey of harbour cranes", "Alvarez, Julio", "Okafor, Bola", year=1996,
                   venue="Port Engineering", volume="24", first_page="101", last_page="119")  # fmt: skip
    raw = "Alvarez MI, Sueldo RJ. 1996. Growth of wheat seedlings under drought. Cereal Res Commun 24:101-107."
    assert check(raw, paper).agrees
    assert not check(raw, other).same_work


def test_nothing_is_verified_when_the_record_has_no_authors() -> None:
    nameless = record(
        "Prospect Theory: An Analysis of Decision under Risk",
        year=1979,
        venue="Econometrica",
        volume="47",
        first_page="263",
    )
    raw = "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291."
    assert not check(raw, nameless).same_work


def test_a_short_title_alone_does_not_identify_a_work() -> None:
    raw = "Brown, T. (1998). Introduction. Oxford: Blackwell."
    assert not check(raw, record("Introduction", "Brown, Mary", year=2004)).same_work


class TestYears:
    def test_one_year_apart_is_only_worth_a_remark(self) -> None:
        verdict = check(
            "Kahneman D, Tversky A. Prospect theory: an analysis of decision under risk. Econometrica. 1980;47:263.",
            PROSPECT,
        )
        assert verdict.agrees
        assert any("1979" in note for note in verdict.notes)

    def test_books_are_reissued(self) -> None:
        verdict = check("Kahneman, D. (2015). Thinking, fast and slow. New York: Farrar, Straus and Giroux.", SLOW)
        assert not verdict.differences
        assert any("2011" in note and "edition" in note for note in verdict.notes)

    def test_a_preprint_by_number_alone(self) -> None:
        paper = record(
            "Optical Analogue of Transparency in Graphene",
            "Gao, L.",
            "Zhu, T.",
            "Li, Y. J.",
            year=2016,
            doi="10.48550/arxiv.1604.01908",
        )
        verdict = check("L. Gao, T. Zhu, Y. J. Li, arXiv preprint arXiv:1604.01908 (2016).", paper, arxiv="1604.01908")
        assert verdict.agrees
        assert verdict.notes == ["No title is printed. This is “Optical Analogue of Transparency in Graphene”."]
        verdict = check("L. Gao, T. Zhu, Y. J. Li 2015 Preprint arXiv:1604.01908.", paper, arxiv="1604.01908")
        assert verdict.agrees and not any("Preprint" in note for note in verdict.notes)

    def test_software_has_versions(self) -> None:
        r = record(
            "R: A Language and Environment for Statistical Computing", "R Core Team", year=2000, type=RefType.DATASET
        )
        verdict = check("R Core Team. 2012. R: a language and environment for statistical computing", r)
        assert not verdict.differences
        assert any("2000" in note and "version" in note for note in verdict.notes)

    def test_a_year_inside_the_title_is_not_the_date(self) -> None:
        deaths = record(
            "Deaths: Final Data for 2010",
            "Murphy, Sherry L.",
            "Xu, Jiaquan",
            "Kochanek, Kenneth D.",
            year=2013,
            venue="National Vital Statistics Reports",
            volume="61",
            type=RefType.ARTICLE,
        )
        good = (
            "Murphy SL, Xu J, Kochanek KD. Deaths: final data for 2010. National Vital Statistics Reports 2013;61(4)."
        )
        bad = "Murphy SL, Xu J, Kochanek KD. Deaths: final data for 2010. National Vital Statistics Reports 2006;61(4)."
        assert check(good, deaths).agrees
        assert wrong(check(bad, deaths)) == ["year"]

    def test_page_numbers_are_not_years(self) -> None:
        paper = record(
            "On the origin of small towns",
            "Lee, Ann",
            year=1994,
            venue="Urban History",
            volume="8",
            first_page="1987",
            type=RefType.ARTICLE,
        )
        assert check("Lee, A. (1994). On the origin of small towns. Urban History, 8, 1987-1999.", paper).agrees

    def test_the_printed_version_counts_before_an_earlier_one(self) -> None:
        preprint = record(
            RESNET.title,
            *[f"{a.family}, {a.given}" for a in RESNET.authors],
            year=2015,
            venue="arXiv",
            type=RefType.PREPRINT,
        )
        raw = (
            "He, K., Zhang, X., Ren, S., & Sun, J. (2013). Deep residual learning for image recognition. CVPR, 770-778."
        )
        published, early = check(raw, RESNET), check(raw, preprint)
        assert not early.differences  # taken alone, a preprint can be older or newer than what is cited
        assert wrong(published) == ["year"]
        assert published.rank > early.rank

    def test_an_agreeing_version_counts_before_a_differing_one(self) -> None:
        reprint = record(
            PROSPECT.title,
            "Kahneman, Daniel",
            "Tversky, Amos",
            year=2013,
            venue="World Scientific Handbook",
            type=RefType.CHAPTER,
        )
        raw = "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk."
        assert check(raw, PROSPECT).rank > check(raw, reprint).rank


class TestNames:
    def test_leaving_out_authors_is_only_worth_a_remark(self) -> None:
        verdict = check(
            "He, K. (2016). Deep residual learning for image recognition. CVPR, 770-778.",
            RESNET,
            title="Deep residual learning for image recognition",
            authors=[Person(family="He", given="K.")],
            year=2016,
        )
        assert verdict.agrees
        assert any("4 authors" in note for note in verdict.notes)

    @pytest.mark.parametrize("raw", [
        "Müller, Jörg & Søndergaard, Åse (2005). Rivers of the high north. Hydrology Letters 9, 44-61.",
        "Mueller J, Sondergaard A. Rivers of the high north. Hydrology Letters 2005;9:44-61.",
        "J. Muller, Å. Søndergaard, Rivers of the high north, Hydrology Letters 9 (2005) 44–61.",
    ])  # fmt: skip
    def test_accents_can_be_printed_in_several_ways(self, raw: str) -> None:
        rivers = record(
            "Rivers of the High North",
            "Müller, Jörg",
            "Søndergaard, Åse",
            year=2005,
            venue="Hydrology Letters",
            volume="9",
            first_page="44",
            type=RefType.ARTICLE,
        )
        assert check(raw, rivers).agrees

    def test_organisations_can_be_printed_as_acronyms(self) -> None:
        guideline = record(
            "Guidelines for the Treatment of Malaria", "World Health Organization", year=2015, type=RefType.BOOK
        )
        assert check("WHO. Guidelines for the treatment of malaria. Geneva: WHO, 2015.", guideline).agrees

    def test_a_record_with_a_single_author_may_be_incomplete(self) -> None:
        partial = record("Mapping the Harbour Quarter of Bergen", "Dahl, Kari", year=1999, type=RefType.BOOK)
        verdict = check(
            "Dahl, K. & Moen, T. (1999). Mapping the harbour quarter of Bergen. Oslo: Fagbokforlaget.", partial
        )
        assert verdict.agrees
        assert any("Moen" in note for note in verdict.notes)

    def test_books_are_often_recorded_without_all_their_authors(self) -> None:
        raw = "Dahl, K., Moen, T., & Lie, S. (1999). Mapping the harbour quarter of Bergen. Town Studies 7, 12-40."
        book = record("Mapping the Harbour Quarter of Bergen", "Dahl, Kari", "Moen, Tor", year=1999, type=RefType.BOOK)
        assert check(raw, book).agrees
        assert any("Lie" in note for note in check(raw, book).notes)
        # A publisher's own record of an article is complete, so there a further name is an error.
        article = book.model_copy(update={"type": RefType.ARTICLE, "doi": "10.1000/harbour", "venue": "Town Studies"})
        assert wrong(check(raw, article)) == ["authors"]

    @pytest.mark.parametrize("raw", [
        "Dahl, Kari and Tor R, Moen. 1999. Mapping the harbour quarter of Bergen. Town Studies 7, 12-40.",
        "Dahl, Kari y Moen, Tor R. (1999): Mapping the harbour quarter of Bergen. Town Studies 7, 12-40.",
    ])  # fmt: skip
    def test_a_first_name_with_an_initial_is_not_another_author(self, raw: str) -> None:
        paper = record("Mapping the Harbour Quarter of Bergen", "Dahl, Kari", "Moen, Tor R.", year=1999,
                       venue="Town Studies", volume="7", first_page="12", doi="10.1000/h", type=RefType.ARTICLE)  # fmt: skip
        assert check(raw, paper).agrees

    @pytest.mark.parametrize(
        ("raw", "names"),
        [
            ("hooks, b. (1994). Teaching to transgress. Growth 7, 12-40.", ["Hooks, Bell"]),
            ("hooks, bell. Teaching to Transgress. Growth 7 (1994): 12-40.", ["hooks, bell"]),
            ("Marwick, A. E., & boyd, d. (1994). Teaching to transgress. Growth 7, 12.", ["Marwick, A.", "Boyd, Danah"]),
            ("d'Errico, F., & Backwell, L. (1994). Teaching to transgress. Growth 7, 12.", ["d'Errico, F.", "Backwell, L."]),
            ("Vanhaeren M, d'Errico F. Teaching to transgress. Growth 1994;7:12.", ["Vanhaeren, M.", "d'Errico, F."]),
        ],
    )  # fmt: skip
    def test_some_names_have_no_capital(self, raw: str, names: list[str]) -> None:
        paper = record("Teaching to Transgress", *names, year=1994, venue="Growth", volume="7", first_page="12",
                       doi="10.1000/t", type=RefType.ARTICLE)  # fmt: skip
        assert check(raw, paper).agrees
        for name in names:
            others = [("Okafor, Ingrid" if other == name else other) for other in names]
            paper = record("Teaching to Transgress", *others, year=1994, venue="Growth", volume="7", first_page="12",
                           doi="10.1000/t", type=RefType.ARTICLE)  # fmt: skip
            assert not check(raw, paper).agrees

    def test_a_surname_is_not_mistaken_for_a_first_name(self) -> None:
        paper = record("Mapping the Harbour Quarter of Bergen", "Dahl, T. Kari", "Lie, Siv", "Moen, Tor", year=1999,
                       venue="Town Studies", volume="7", first_page="12", doi="10.1000/h", type=RefType.ARTICLE)  # fmt: skip
        raw = "Dahl TK, Takahashi N, Moen T (1999) Mapping the harbour quarter of Bergen. Town Studies 7:12-40."
        assert wrong(check(raw, paper)) == ["authors"]

    def test_the_journal_is_not_an_author(self) -> None:
        paper = record("Folding of short strands", "Dahl, Kari", "Moen, Tor", year=2003, venue="ChemBioChem",
                       volume="4", first_page="936", doi="10.1000/f", type=RefType.ARTICLE)  # fmt: skip
        assert check("K. Dahl, T. Moen, Chembiochem 2003, 4, 936-962.", paper).agrees

    @pytest.mark.parametrize(
        ("printed", "recorded"),
        [("Kühn", "Kuehn"), ("Kuehn", "Kühn"), ("Kuhn", "Kühn"), ("Löw", "Loew"), ("Bär", "Baer"), ("Røe", "Roee")],
    )
    def test_databases_write_umlauts_in_two_ways(self, printed: str, recorded: str) -> None:
        paper = record("Die Struktur des Unterrichts in der Grundschule", f"{recorded}, Thea", "Arndt, Uwe", year=2001)
        verdict = check(f"{printed}, T., & Arndt, U. (2001). Die Struktur des Unterrichts in der Grundschule.", paper)
        assert verdict.agrees and not verdict.notes

    def test_arabic_names_are_spelt_with_and_without_their_article(self) -> None:
        paper = record("Backfat and the fertility of ewes", "Aboelmaaty, Amal", "Dahl, Kari", year=2012,
                       venue="Small Ruminant Research", volume="105", first_page="148", type=RefType.ARTICLE)  # fmt: skip
        raw = (
            "El-Maaty, A. and Dahl, K. 2012. Backfat and the fertility of ewes. Small Ruminant Research, 105: 148-153."
        )
        assert check(raw, paper).agrees


class TestTitles:
    def test_two_official_papers_can_begin_alike(self) -> None:
        paper = record("Communication from the Commission to the Parliament and the Council. Harbours and their neighbours",
                       "European Commission", year=2012)  # fmt: skip
        raw = (
            "European Commission, 2013. Communication from the Commission to the Parliament, the Council, the Social "
            "Committee and the Committee of the Regions: Small firms action plan. Brussels."
        )
        assert not check(raw, paper).same_work
        raw = (
            "European Commission, 2012. Communication from the Commission to the Parliament and the Council. Brussels."
        )
        assert check(raw, paper).same_work

    def test_a_missing_subtitle_is_fine(self) -> None:
        paper = record("Which vines can resist? Reflections from the Panorama project", "Dahl, Kari", "Moen, Tor", year=2015,
                       venue="HAL")  # fmt: skip
        assert check(
            "Dahl K., et Moen T., Which vines can resist ?, Wine Makers' Review, 2015 (in French)", paper
        ).agrees

    def test_a_translated_title_is_not_an_error(self) -> None:
        translated = record(
            "Effects of light on the growth of young oak trees",
            "Weber, Klaus",
            year=1988,
            venue="Forstarchiv",
            volume="59",
            first_page="101",
            type=RefType.ARTICLE,
        )
        verdict = check(
            "Weber, K. (1988): Der Einfluss des Lichts auf das Wachstum junger Eichen. Forstarchiv 59, 101-107.",
            translated,
        )
        assert verdict.agrees
        assert any("another language" in note for note in verdict.notes)

    def test_opposites_are_not_typing_errors(self) -> None:
        paper = record(
            "Outcomes of hypotension during routine surgery",
            "Lee, Ann",
            year=2010,
            venue="Anaesthesia",
            volume="65",
            first_page="12",
            type=RefType.ARTICLE,
        )
        raw = "Lee A. Outcomes of hypertension during routine surgery. Anaesthesia 2010;65:12-19."
        assert wrong(check(raw, paper)) == ["title"]

    def test_greek_letters_and_numbers_have_many_spellings(self) -> None:
        paper = record(
            "NF-κB activation by interleukin-1β in two cell lines",
            "Lee, Ann",
            year=2003,
            venue="Cell Signalling",
            volume="15",
            first_page="1",
            type=RefType.ARTICLE,
        )
        assert check(
            "Lee A. NF-kappaB activation by interleukin-1 beta in 2 cell lines. Cell Signalling 2003;15:1-9.", paper
        ).agrees

    def test_a_retraction_mark_is_not_part_of_the_title(self) -> None:
        retracted = PROSPECT.model_copy(update={"title": "RETRACTED: " + PROSPECT.title, "retracted": True})
        raw = "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263-291."
        assert check(raw, retracted).agrees

    def test_some_styles_print_no_title_at_all(self) -> None:
        verdict = check("Kahneman, D., Tversky, A., Econometrica 47 (1979) 263.", PROSPECT)
        assert verdict.agrees
        assert any("No title is printed" in note for note in verdict.notes)

    def test_an_abbreviated_journal_is_not_the_title(self) -> None:
        paper = record("Liquefaction of coal by hydrogenation", "Dahl, Kari", year=2006, volume="51", first_page="741",
                       venue="Preprints of Papers of the Fuel Chemistry Division")  # fmt: skip
        verdict = check("Dahl K. 2006. Prep. Pap. Am. Chem. Soc. Div. Fuel Chem. 51, 741", paper)
        assert verdict.agrees
        # But two words changed in a short title are still noticed.
        raw = "Dahl K. 2006. Liquefaction of glass by reduction. Prep. Pap. Am. Chem. Soc. Div. Fuel Chem. 51, 741"
        assert wrong(check(raw, paper)) == ["title"]

    @pytest.mark.parametrize("raw", [
        "Lee A (2000) Asymptomatic carriage and srum levels of antibody. Clinical Letters 342:390-397",  # a slip
        "Lee, A., Asymptomatic carriage and serum levels of antibody2000: Clinical Letters.",  # a space is missing
    ])  # fmt: skip
    def test_slips_of_the_keyboard_are_no_difference(self, raw: str) -> None:
        paper = record("Asymptomatic carriage and serum levels of antibody", "Lee, Ann", year=2000,
                       venue="Clinical Letters", volume="342", first_page="390", type=RefType.ARTICLE)  # fmt: skip
        assert check(raw, paper).agrees
