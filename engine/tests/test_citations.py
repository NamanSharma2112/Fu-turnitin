"""Matching the citations in the text with the reference list."""

from __future__ import annotations

from dataclasses import dataclass, field

import pytest
from thesis_checker.citations import cross_check, find_citations, find_repeated_works
from thesis_checker.models import Citation, CitationProblem, Record, Reference, ReferenceResult, Status

BARRO = "Barro, R. J. (1990). Government spending in a simple model of endogenous growth. Journal of Political Economy, 98, S103–S125."
PROSPECT = "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263–291."
MIND = "Vygotsky, L. S. (1978). Mind in society. Harvard University Press."
WHO = "World Health Organization. (2015). Guidelines for the treatment of malaria. Geneva."


@dataclass
class Block:
    text: str
    raised: list[tuple[int, int]] = field(default_factory=list)
    linked: list[tuple[int, int]] = field(default_factory=list)


def listed(*texts: str, numbered: bool = False) -> list[Reference]:
    return [Reference(id=f"r{i}", raw=text, label=str(i) if numbered else "") for i, text in enumerate(texts, 1)]


def check(text: str, *texts: str, numbered: bool = False) -> tuple[list[Citation], list[CitationProblem], list[str]]:
    references = listed(*texts, numbered=numbered)
    citations = find_citations([Block(text)], references, numbered)
    problems, notes = cross_check(references, citations, [Block(text)], numbered)
    return citations, problems, notes


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Spending matters (Barro, 1990).", [("Barro", "1990")]),
        ("Barro (1990) shows this.", [("Barro", "1990")]),
        ("Both (Barro, 1990; Kahneman & Tversky, 1979) agree.", [("Barro", "1990"), ("Kahneman", "1979")]),
        ("Kahneman and Tversky (1979, p. 264) agree.", [("Kahneman", "1979")]),
        ("As Kahneman et al. (1979a, 1979b) show.", [("Kahneman", "1979a"), ("Kahneman", "1979b")]),
        ("It holds (see e.g. Barro 1990: 104).", [("Barro", "1990")]),
        ("Barro’s (1990) model.", [("Barro", "1990")]),
        ("Early work (van der Berg, 1985) says so.", [("Berg", "1985")]),
        ("The World Health Organization (2015) advises.", [("World", "2015")]),
        ("However, Barro (1990) disagrees.", [("Barro", "1990")]),
    ],
)
def test_finds_names_and_years(text: str, expected: list[tuple[str, str]]) -> None:
    found = find_citations([Block(text)], [], numbered=False)
    assert [(c.names[0], c.year) for c in found] == expected


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("Teaching is freedom (hooks, 1994, p. 12).", ["hooks"]),
        ("For hooks (1994), teaching is freedom.", ["hooks"]),
        ("In hooks’s (1994) view, teaching is freedom.", ["hooks"]),
        ("As boyd and Ellison (2007) say.", ["boyd", "Ellison"]),
        ("Sites differ (see boyd & Ellison, 2007).", ["boyd", "Ellison"]),
        ("Audiences collapse (Marwick & boyd, 2011).", ["Marwick", "boyd"]),
        ("Beads are old (d’Errico et al., 2005).", ["d’Errico"]),
        ("The rules of hooks in fishing (section 1994) are strict.", None),
        ("The rules of fishing (1994) are strict.", None),
    ],
)
def test_names_without_a_capital_count_if_the_list_has_them(text: str, names: list[str] | None) -> None:
    references = listed(
        "boyd, d. m., & Ellison, N. B. (2007). Social network sites: Definition, history, and scholarship. JCMC, 13.",
        "d'Errico, F., Henshilwood, C., Vanhaeren, M., & van Niekerk, K. (2005). Nassarius beads. J. Hum. Evol., 48.",
        "hooks, bell. Teaching to Transgress: Education as the Practice of Freedom. New York: Routledge, 1994.",
        "Marwick, A. E., & boyd, d. (2011). I tweet honestly, I tweet passionately. New Media & Society, 13, 114–133.",
    )
    found = find_citations([Block(text)], references, numbered=False)
    assert [c.names for c in found] == ([names] if names else [])
    assert find_citations([Block(text)], [], numbered=False) == [] or names not in ([["hooks"]], [["d’Errico"]])


@pytest.mark.parametrize(
    "text",
    [
        "The war (1914-1918) ended.",
        "In March (2019) it rained.",
        "See Table 3 (2019 data).",
        "Growth was slow (about 2% in 1990).",
        "A sample (n = 1990).",
    ],
)
def test_leaves_other_brackets_alone(text: str) -> None:
    assert find_citations([Block(text)], [], numbered=False) == []


@pytest.mark.parametrize(
    ("text", "numbers"),
    [
        ("as shown [3]", [[3]]),
        ("as shown [1, 3-5]", [[1, 3, 4, 5]]),
        ("as shown [1]–[3]", [[1, 2, 3]]),
        ("as shown [2, p. 14]", [[2]]),
        ("on the interval [0, 1]", []),
        ("in the array a[i]", []),
    ],
)
def test_finds_numbers(text: str, numbers: list[list[int]]) -> None:
    assert [c.numbers for c in find_citations([Block(text)], [], numbered=True)] == numbers


def test_finds_raised_numbers_but_not_exponents() -> None:
    block = Block("as shown2 over an area of 10 m99", raised=[(8, 9), (30, 32)])
    assert [c.numbers for c in find_citations([block], listed(BARRO, MIND), numbered=True)] == [[2]]


def test_a_complete_list_has_no_problems() -> None:
    text = "Spending matters (Barro, 1990). Kahneman and Tversky (1979) differ. The WHO (2015) advises. So does Vygotsky (1978)."
    citations, problems, notes = check(text, BARRO, PROSPECT, WHO, MIND)
    assert problems == [] and notes == []
    assert [c.reference_ids for c in citations] == [["r1"], ["r2"], ["r3"], ["r4"]]


@pytest.mark.parametrize(("cited", "printed"), [("Löw", "Loew"), ("Loew", "Löw"), ("Low", "Löw")])
def test_a_name_may_be_written_out_in_one_place_only(cited: str, printed: str) -> None:
    entry = f"{printed}, A. (2001). Die Struktur des Unterrichts. Zeitschrift für Didaktik, 4, 5–19."
    citations, problems, _ = check(f"Teaching has a shape ({cited}, 2001). Vygotsky (1978) agrees.", entry, MIND)
    assert problems == []
    assert citations[0].reference_ids == ["r1"]


def test_cited_but_not_listed() -> None:
    _, problems, _ = check("Spending matters (Barro, 1990; Lindqvist, 2004). Vygotsky (1978) too.", BARRO, MIND)
    (problem,) = problems
    assert problem.kind == "not_listed" and "Lindqvist" in problem.text
    assert "Spending matters" in problem.context


def test_the_wrong_year_in_the_text_names_the_right_one() -> None:
    _, problems, _ = check("Spending matters (Barro, 1995). Vygotsky (1978) too. And Barro (1990).", BARRO, MIND)
    (problem,) = problems
    assert "the list has 1990 for this author" in problem.text


def test_listed_but_never_cited() -> None:
    _, problems, _ = check("Spending matters (Barro, 1990). Vygotsky (1978) too.", BARRO, MIND, PROSPECT)
    assert [(p.kind, p.reference_ids) for p in problems] == [("never_cited", ["r3"])]


def test_a_missing_number() -> None:
    _, problems, _ = check("As shown [1], [2], [7].", BARRO, MIND, numbered=True)
    (problem,) = problems
    assert problem.kind == "not_listed" and "no number 7" in problem.text


def test_an_unknown_style_gives_one_note_and_no_false_alarms() -> None:
    _, problems, notes = check(
        "Spending matters. Nobody is cited in any way this program knows.", BARRO, MIND, PROSPECT
    )
    assert problems == []
    assert len(notes) == 1


def test_when_most_of_the_list_seems_unused_the_reading_is_at_fault() -> None:
    _, problems, notes = check("Spending matters (Barro, 1990).", BARRO, MIND, PROSPECT, WHO)
    assert problems == []
    assert "reliably" in notes[0]


@pytest.mark.parametrize(
    "again",
    [
        "Barro, R.J. (1990) Government spending in a simple model of endogenous growth. Journal of Political Economy 98, S103-S125.",
        BARRO,
    ],
)
def test_duplicates(again: str) -> None:
    _, problems, _ = check("Spending matters (Barro, 1990). Vygotsky (1978) too.", BARRO, MIND, again)
    assert [(p.kind, p.reference_ids) for p in problems] == [("duplicate", ["r1", "r3"])]


def test_reports_that_differ_only_in_a_number_are_not_duplicates() -> None:
    one = "World Bank. (2015). Working paper no. 7. Poverty and shared prosperity in rural regions. Washington."
    two = "World Bank. (2015). Working paper no. 8. Poverty and shared prosperity in rural regions. Washington."
    _, problems, _ = check("Poverty fell (World Bank, 2015).", one, two)
    assert problems == []


def test_the_same_work_in_two_styles_is_found_after_the_check() -> None:
    work = Record(service="Test", title="Mind in society", url="https://doi.org/10.1000/mind")
    texts = [
        MIND,
        "Vygotsky LS. Mind in Society: The Development of Higher Mental Processes. Cambridge: Harvard UP; 1978.",
        BARRO,
    ]
    results = [
        ReferenceResult(
            reference=reference, status=Status.VERIFIED, match=work if "Vygotsky" in reference.raw else None
        )
        for reference in listed(*texts)
    ]
    assert [(p.kind, p.reference_ids) for p in find_repeated_works(results)] == [("duplicate", ["r1", "r2"])]


def test_two_editions_of_a_book_are_not_duplicates() -> None:
    work = Record(service="Test", title="Mind in society", url="https://doi.org/10.1000/mind")
    results = [
        ReferenceResult(reference=r, status=Status.VERIFIED, match=work)
        for r in listed(MIND, MIND.replace("1978", "1997"))
    ]
    assert find_repeated_works(results) == []


def test_two_parts_of_one_study_are_not_duplicates() -> None:
    one = "Lee, A. (2001). Rivers of the north. Part 1: Sources. Hydrology, 5, 1–20."
    two = "Lee, A. (2002). Rivers of the north. Part 2: Mouths. Hydrology, 6, 1–20."
    _, problems, _ = check("Rivers (Lee, 2001, 2002).", one, two)
    assert problems == []


def test_a_long_thesis_is_checked_quickly() -> None:
    texts = [
        f"Author{chr(97 + i % 26)}{chr(97 + i // 26)}, A. ({1950 + i % 70}). A study of subject number {i}. Journal, {i}, 1–9."
        for i in range(400)
    ]
    body = " ".join(
        f"This matters (Author{chr(97 + i % 26)}{chr(97 + i // 26)}, {1950 + i % 70})." + " word" * 200
        for i in range(400)
    )
    _, problems, notes = check(body, *texts)
    assert problems == [] and notes == []
