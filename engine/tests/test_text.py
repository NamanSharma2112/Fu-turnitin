import pytest
from thesis_checker.guess import guess_title
from thesis_checker.models import Person, Reference
from thesis_checker.text import family_keys, fold, plain, same_name, split_name


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Café <i>Müller</i> &amp; Søn", "cafe muller son"),
        ("NF-κB", "nf kappab"),
        ("O’Brien's", "obriens"),
        ("ﬁeld work", "field work"),
        ("Straße", "strasse"),
    ],
)
def test_fold(text: str, expected: str) -> None:
    assert fold(text) == expected


@pytest.mark.parametrize(
    "names",
    [
        "hooks, b. (1994). ",
        "hooks, bell. ",
        "boyd, danah m. (1994). ",
        "boyd, danah, and Nicole Ellison. 1994. ",
        "boyd, d. m., & Ellison, N. B. (1994). ",
        "Marwick, A. E., & boyd, d. (1994). ",
        "Meirink, J. F., d'Amelio, M. T. S., Gatti, L. V., and Krol, M.: ",
        "deSmit,M.H. and van Duin,J. (1994) ",
    ],
)
def test_the_title_is_found_after_names_without_a_capital(names: str) -> None:
    title = "Teaching to transgress: Education as the practice of freedom"
    assert guess_title(Reference(id="r1", raw=f"{names}{title}. New York: Routledge.")) == title


@pytest.mark.parametrize(
    ("raw", "title"),
    [
        ("M. Hindmarsh and D. R. T. Jones, arXiv:1203.6838 [hep-ph];", ""),
        ("E. Aprile [XENON1T Collaboration], arXiv:1206.6288 [astro-ph.IM].", ""),
        ("S. Godfrey, P. Kalyniak, and A. Tomkins, hep-ph/0511335.", ""),
        ("Capozziello S, Carloni S and Troisi A 2003 Preprint astro-ph/0303041", ""),
        ("L. Gao, T. Zhu, M. Liu, arXiv preprint arXiv:1604.01908 (2016).", ""),
        ("A. H. Hoang, hep-ph/0307376 and references therein.", ""),
        ("M. Jezabek, Top quark physics, Nucl. Phys. 37B (1994) 197 [ hep-ph/9406411 ].", "Top quark physics"),
    ],
)
def test_an_arxiv_number_is_not_a_title(raw: str, title: str) -> None:
    assert guess_title(Reference(id="r1", raw=raw)) == title


def test_plain_keeps_a_lone_less_than_sign() -> None:
    assert plain("Effects at p < 0.05 and q > 2") == "Effects at p < 0.05 and q > 2"


@pytest.mark.parametrize(
    ("name", "family", "given"),
    [
        ("Smith, John A.", "Smith", "John A."),
        ("John A. Smith", "Smith", "John A."),
        ("Ludwig van Beethoven", "van Beethoven", "Ludwig"),
        ("Jiang ZD", "Jiang", "ZD"),
        ("Martin Luther King, Jr.", "King", "Martin Luther"),
        ("UNESCO", "UNESCO", ""),
    ],
)
def test_split_name(name: str, family: str, given: str) -> None:
    assert split_name(name) == Person(family=family, given=given)


@pytest.mark.parametrize(
    ("person", "printed"),
    [
        (Person(family="Müller", given="Jan"), "mueller"),
        (Person(family="van der Berg", given="Anna"), "berg"),
        (Person(family="Abu-Saad", given="Ismael"), "abusaad"),
        (Person(family="Dae-wook", given="KIM"), "kim"),  # stored back to front
        (Person(family="Ullastres", given="Álvaro Marchesi"), "marchesi"),  # two family names
    ],
)
def test_family_keys_cover_the_ways_a_name_is_printed(person: Person, printed: str) -> None:
    assert printed in family_keys(person)


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("lazer", "lazar", False),
        ("tversky", "tverski", True),
        ("bogdonoff", "boydonaff", False),
        ("smith", "smyth", False),
        ("lee", "li", False),
        ("chen", "chan", False),
        ("johnson", "robinson", False),
    ],
)
def test_same_name(one: str, other: str, same: bool) -> None:
    assert same_name(one, other) is same
