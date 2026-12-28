"""Reading the volume and page numbers out of a printed reference."""

from __future__ import annotations

import pytest
from thesis_checker.models import Reference
from thesis_checker.place import Place, find_places
from thesis_checker.printed import Printed


def places(text: str, title: str | None = None) -> list[Place]:
    return find_places(Printed(Reference(id="r1", raw=text, title=title)))


@pytest.mark.parametrize(
    ("text", "volume", "page"),
    [
        ("Kahneman, D. (1979). Prospect theory. Econometrica, 47(2), 263–291.", "47", "263"),
        ("Kahneman D. Prospect theory. Econometrica. 1979;47(2):263-91.", "47", "263"),
        ("D. Kahneman, “Prospect theory,” Econometrica, vol. 47, no. 2, pp. 263–291, 1979.", "47", "263"),
        ("Kahneman, D. Prospect theory. Econometrica 47, no. 2 (1979): 263-291.", "47", "263"),
        ("Kahneman, D. Prospect theory. Econometrica, Vol. 47, No. 2 (Mar., 1979), pp. 263-291", "47", "263"),
        ("KAHNEMAN, D. Prospect theory. Econometrica, v. 47, n. 2, p. 263-291, 1979.", "47", "263"),
        ("Kahneman, D. Prospect theory. In: Econometrica 47 (1979), S. 263–291.", "47", "263"),
        ("Kahneman D, Prospect theory, Econometrica 47/2, 1979, 263-291", "47", "263"),
        ("Barro, R. (1990). Endogenous growth. Journal of Political Economy, 98(5), S103–S125.", "98", "S103"),
        ("Abadi, M. (2015). TensorFlow. PLoS ONE 10, e0123456.", "10", "e0123456"),
        ("V. T. Rajan, Discrete Comput. Geom. 12 (1994) 189.", "12", "189"),
    ],
)
def test_volume_and_first_page(text: str, volume: str, page: str) -> None:
    assert places(text)[0] == Place(page, volume=volume)


def test_page_range_alone() -> None:
    text = "He, K. (2016). Deep residual learning. In Proceedings of CVPR (pp. 770–778). IEEE."
    assert places(text) == [Place("770", last_page="778")]


def test_a_shortened_last_page_is_completed() -> None:
    assert Place("263", last_page="291") in places("Kahneman D. Prospect theory. Econometrica. 1979;47:263-91.")


@pytest.mark.parametrize(
    "text",
    [
        "Vygotsky, L. S. (1978). Mind in society. Harvard University Press.",
        "Smith, J. (2001). The war of 1914-1918. London.",
        "World Bank. (2020). World development report 2020. Washington, DC.",
        "Statista. (2021). Users. https://example.org/2021/12/345-678",
    ],
)
def test_no_place(text: str) -> None:
    assert places(text) == []


def test_numbers_in_the_title_are_left_out() -> None:
    title = "Route 66, 120-150 miles from Tulsa"
    assert places(f"Lee, A. (2001). {title}. Oslo.", title) == []
