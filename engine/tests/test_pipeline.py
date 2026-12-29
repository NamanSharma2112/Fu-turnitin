"""The whole check, from references to results, against stand-ins for the outside services."""

from __future__ import annotations

import httpx
import pytest
from conftest import Clock
from fakes import CROSSREF, DATACITE, OPENALEX, REGISTRY, FakeServices, Work
from thesis_checker import Reference, ReferenceResult, Settings, Status, check_references, pipeline, read
from thesis_checker.readers.fields import find_arxiv, find_doi
from thesis_checker.services import Sent

PROSPECT = Work("Prospect Theory: An Analysis of Decision under Risk", [("Daniel", "Kahneman"), ("Amos", "Tversky")], 1979,
                doi="10.2307/1914185", venue="Econometrica", volume="47", pages="263-291")  # fmt: skip
RESNET = Work("Deep Residual Learning for Image Recognition", [("Kaiming", "He"), ("Xiangyu", "Zhang"), ("Shaoqing", "Ren"), ("Jian", "Sun")], 2016,
              doi="10.1109/cvpr.2016.90", venue="2016 IEEE Conference on Computer Vision (CVPR)", pages="770-778", type="conference-paper")  # fmt: skip
WITHDRAWN = Work("Ileal lymphoid nodular hyperplasia in children", [("Andrew", "Wakefield")], 1998, doi="10.1016/s0140-6736(97)11096-0",
                 venue="The Lancet", volume="351", pages="637-641", retracted=True)  # fmt: skip
WORKS = [PROSPECT, RESNET, WITHDRAWN]
APPEARED = Work("Strictly anomaly mediated supersymmetry breaking", [("Mark", "Hindmarsh"), ("D. R. Timothy", "Jones")], 2013,
                doi="10.1103/physrevd.87.075022", arxiv="1203.6838", venue="Physical Review D", volume="87")  # fmt: skip

GOOD = "Kahneman, D., & Tversky, A. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47(2), 263–291."
MADE_UP = "Okonkwo, S., & Varga, P. (2021). Adaptive reference integrity scoring for doctoral manuscripts. Journal of Scholarly Assurance, 12, 44–61."


def refs(*texts: str) -> list[Reference]:
    return [Reference(id=f"r{i}", raw=t, doi=find_doi(t), arxiv=find_arxiv(t)) for i, t in enumerate(texts, 1)]


async def check(services: FakeServices, *texts: str, key: str | None = None) -> list[ReferenceResult]:
    return await check_references(refs(*texts), Settings(openalex_key=key), transport=services.transport)


def broken(status: int = 503) -> object:
    return lambda: httpx.Response(status)


class TestResults:
    async def test_a_genuine_reference_is_verified(self) -> None:
        (result,) = await check(FakeServices(WORKS), GOOD)
        assert result.status is Status.VERIFIED
        assert result.match is not None and result.match.doi == PROSPECT.doi
        assert result.differences == [] and result.notes == []

    async def test_an_invented_reference_is_never_verified(self) -> None:
        """Search engines always return something. That must not count as finding it."""
        services = FakeServices(WORKS)
        (result,) = await check(services, MADE_UP)
        assert result.status is Status.UNVERIFIED
        assert result.match is None and result.closest is None
        assert set(result.searched) == {"OpenAlex", "Crossref", "DataCite"}

    async def test_made_up_authors_on_a_real_paper(self) -> None:
        text = "Okonkwo, S., & Varga, P. (1979). Prospect theory: An analysis of decision under risk. Econometrica, 47, 263–291."
        (result,) = await check(FakeServices(WORKS), text)
        assert result.status is Status.DIFFERS
        assert [d.field for d in result.differences] == ["authors"]

    async def test_made_up_authors_on_a_real_title_show_the_real_paper(self) -> None:
        text = "Okonkwo, S., & Varga, P. (2018). Deep residual learning for image recognition. African Journal of Imaging, 3, 1–9."
        (result,) = await check(FakeServices(WORKS), text)
        assert result.status is Status.UNVERIFIED
        assert result.closest is not None and result.closest.doi == RESNET.doi

    async def test_a_short_title_by_the_same_author_is_shown(self) -> None:
        essay = Work("How to be a Moral Realist", [("R. N.", "Boyd")], 2002)
        text = (
            "Boyd R (1988) How to be a moral realist. In: Sayre-McCord G (ed) Moral realism. Cornell University Press."
        )
        (result,) = await check(FakeServices([essay]), text)
        assert result.status is Status.UNVERIFIED
        assert result.closest is not None and result.closest.title == essay.title
        other = Work("How to be a Moral Realist", [("Ann", "Okafor")], 2002)
        (result,) = await check(FakeServices([other]), text)
        assert result.closest is None

    async def test_a_retracted_paper(self) -> None:
        text = "Wakefield, A. (1998). Ileal lymphoid nodular hyperplasia in children. The Lancet, 351, 637–641."
        (result,) = await check(FakeServices(WORKS), text)
        assert result.status is Status.RETRACTED

    async def test_a_misspelt_title_is_still_found(self) -> None:
        text = "Kahneman, D., & Tversky, A. (1979). Prospekt theory: An anallysis of decission under risc. Econometrica, 47, 263–291."
        (result,) = await check(FakeServices(WORKS), text)
        assert result.match is not None and result.match.doi == PROSPECT.doi

    async def test_a_misprint_in_the_first_words_is_no_obstacle(self) -> None:
        thesis = Work("Trade routes of the southern Sahara before the first world war", [("Bola", "Okafor")], 2015)
        text = "Okafor, B. (2015). Trade ruotes of the southern Sahara before the first world war. PhD thesis."
        (result,) = await check(FakeServices([thesis]), text)
        assert result.status is Status.VERIFIED

    async def test_works_that_openalex_hides_by_default_are_found_too(self) -> None:
        thesis = Work(
            "Trade routes of the southern Sahara", [("Bola", "Okafor")], 2015, hidden=True, held_by=(OPENALEX,)
        )
        text = "Okafor, B. (2015). Trade routes of the southern Sahara. PhD thesis."
        (result,) = await check(FakeServices([thesis]), text)
        assert result.status is Status.VERIFIED

    async def test_a_title_that_many_works_share(self) -> None:
        """Only ten of them come back at a time, so the year has to narrow them down."""
        others = [Work("Principles of economics", [("Ann", f"Lee{n}")], 1990 + n) for n in range(20)]
        wanted = Work("Principles of economics", [("Alfred", "Marshall")], 1961, type="book")
        text = "Marshall, A. (1961). Principles of economics. London: Macmillan."
        (result,) = await check(FakeServices([*others, wanted]), text)
        assert result.status is Status.VERIFIED

    async def test_a_french_article_stays_with_its_noun(self) -> None:
        """OpenAlex takes "d'enseignement" for one word, so half of it finds nothing."""
        words = pipeline.search_words(
            refs("Roy, P. (1970). Théorie du système d’enseignement français. Paris: Minuit.")[0]
        )
        assert words == ["theorie", "du", "systeme", "d'enseignement", "francais"]

    async def test_a_reference_without_a_title_is_found_by_its_pages(self) -> None:
        (result,) = await check(FakeServices(WORKS), "Kahneman, D., Tversky, A., Econometrica 47 (1979) 263.")
        assert result.status is Status.VERIFIED

    async def test_the_cited_version_wins_over_the_preprint(self) -> None:
        preprint = Work(
            RESNET.title, RESNET.authors, 2015, doi="10.48550/arxiv.1512.03385", venue="arXiv", type="preprint"
        )
        text = (
            "He, K., Zhang, X., Ren, S., & Sun, J. (2012). Deep residual learning for image recognition. CVPR, 770–778."
        )
        (result,) = await check(FakeServices([preprint, *WORKS]), text)
        assert [(d.field, d.found) for d in result.differences] == [("year", "2016")]

    async def test_results_come_back_in_the_order_given(self) -> None:
        results = await check(FakeServices(WORKS), MADE_UP, GOOD, MADE_UP)
        assert [r.reference.id for r in results] == ["r1", "r2", "r3"]

    async def test_nothing_to_check(self) -> None:
        assert await check(FakeServices()) == []


class TestDois:
    async def test_a_doi_that_belongs_to_another_paper(self) -> None:
        (result,) = await check(FakeServices(WORKS), f"{GOOD} https://doi.org/{RESNET.doi}")
        assert result.status is Status.DIFFERS
        assert [d.field for d in result.differences] == ["doi"]
        assert "Deep Residual Learning" in result.differences[0].found
        assert result.match is not None and result.match.doi == PROSPECT.doi

    async def test_a_doi_that_was_never_registered(self) -> None:
        (result,) = await check(FakeServices(WORKS), f"{MADE_UP} https://doi.org/10.9999/made.up")
        assert result.status is Status.UNVERIFIED
        assert "isn't registered" in result.differences[0].found

    async def test_a_registered_doi_that_no_database_has_is_not_called_wrong(self) -> None:
        services = FakeServices(WORKS, registered={"10.9999/rare"})
        (result,) = await check(services, f"{MADE_UP} https://doi.org/10.9999/rare")
        assert result.status is Status.UNVERIFIED and result.differences == []

    async def test_a_doi_is_not_called_unregistered_when_doi_org_is_down(self) -> None:
        services = FakeServices(WORKS, broken={REGISTRY: broken()})  # type: ignore[dict-item]
        (result,) = await check(services, f"{MADE_UP} https://doi.org/10.9999/made.up")
        assert result.differences == []

    async def test_a_doi_only_datacite_knows(self) -> None:
        thesis = Work(
            "Trade routes of the southern Sahara",
            [("Bola", "Okafor")],
            2015,
            doi="10.5281/zenodo.7",
            type="Dissertation",
            held_by=(DATACITE,),
        )
        (result,) = await check(
            FakeServices([thesis]),
            "Okafor, B. (2015). Trade routes of the southern Sahara. PhD thesis. doi:10.5281/zenodo.7",
        )
        assert result.status is Status.VERIFIED

    async def test_an_arxiv_number_is_looked_up_as_a_doi(self) -> None:
        paper = Work(
            "Attention Is All You Need",
            [("Ashish", "Vaswani")],
            2017,
            doi="10.48550/arxiv.1706.03762",
            venue="arXiv",
            type="preprint",
        )
        services = FakeServices([paper])
        (result,) = await check(services, "Vaswani, A. Attention is all you need. arXiv:1706.03762 (2017).")
        assert result.status is Status.VERIFIED
        assert len(services.requests) == 1

    @pytest.mark.parametrize(
        "text",
        [
            "M. Hindmarsh and D. R. T. Jones, arXiv:1203.6838 [hep-ph];",
            "Hindmarsh, M., & Jones, D. (2012). Strictly anomaly mediated supersymmetry breaking. arXiv:1203.6838.",
        ],
    )
    async def test_a_preprint_that_has_since_appeared(self, text: str) -> None:
        """OpenAlex then lists it under the journal's DOI."""
        services = FakeServices([APPEARED])
        (result,) = await check(services, text)
        assert result.status is Status.VERIFIED and result.differences == []
        assert {r.url.host for r in services.requests} == {OPENALEX} and len(services.requests) == 2

    async def test_a_preprint_that_changed_its_title_when_it_appeared(self) -> None:
        old = Work("Supersymmetry broken by anomalies alone", APPEARED.authors, 2012, doi="10.48550/arxiv.1203.6838",
                   type="Preprint", held_by=(DATACITE,))  # fmt: skip
        text = "Hindmarsh, M., & Jones, D. (2012). Supersymmetry broken by anomalies alone. arXiv:1203.6838."
        (result,) = await check(FakeServices([APPEARED, old]), text)
        assert result.status is Status.VERIFIED and result.differences == []

    async def test_an_arxiv_number_that_belongs_to_another_paper(self) -> None:
        (result,) = await check(FakeServices([*WORKS, APPEARED]), f"{MADE_UP} arXiv:1203.6838")
        assert result.status is Status.UNVERIFIED
        (wrong,) = result.differences
        assert (wrong.field, wrong.printed) == ("arxiv", "1203.6838")
        assert "Strictly anomaly" in wrong.found and wrong.belongs_to and wrong.belongs_to.doi == APPEARED.doi

    async def test_an_arxiv_number_that_does_not_exist(self) -> None:
        (result,) = await check(FakeServices(WORKS), f"{GOOD} arXiv:9999.99999")
        assert result.status is Status.DIFFERS
        assert [(d.field, d.found) for d in result.differences] == [("arxiv", "arXiv has no such number")]

    async def test_a_doi_and_an_arxiv_number_are_judged_separately(self) -> None:
        text = f"{GOOD} https://doi.org/10.9999/made.up arXiv:1203.6838"
        (result,) = await check(FakeServices([*WORKS, APPEARED]), text)
        assert [d.field for d in result.differences] == ["doi", "arxiv"]

    async def test_a_number_that_nobody_could_look_up_is_not_called_missing(self) -> None:
        """Only DataCite has some of them, so without its answer the check isn't finished."""
        services = FakeServices(WORKS, registered={"10.5281/zenodo.7"}, broken={DATACITE: broken()})  # type: ignore[dict-item]
        asked, not_asked = await check(services, f"{MADE_UP} doi:10.5281/zenodo.7", MADE_UP)
        assert asked.status is Status.NOT_CHECKED and any("DataCite" in note for note in asked.notes)
        assert not_asked.status is Status.UNVERIFIED


class TestServicesDown:
    async def test_not_checked_when_the_broadest_database_is_down(self) -> None:
        services = FakeServices(WORKS, broken={OPENALEX: broken()})  # type: ignore[dict-item]
        found, unknown = await check(services, GOOD, MADE_UP)
        assert found.status is Status.VERIFIED  # Crossref had it
        assert unknown.status is Status.NOT_CHECKED
        assert any("OpenAlex" in note for note in unknown.notes)

    async def test_the_search_takes_over_when_the_free_lookup_is_down(self) -> None:
        services = FakeServices(WORKS, broken={f"{OPENALEX}/autocomplete/works": broken()})  # type: ignore[dict-item]
        text = "He, K., Zhang, X., Ren, S., & Sun, J. (2016). Deep residual learning for image recognition."
        (result,) = await check(services, text)
        assert result.status is Status.VERIFIED and result.searched == ["OpenAlex"] and result.notes == []
        assert any("title.search" in str(r.url) for r in services.requests)

    async def test_everything_down(self) -> None:
        services = FakeServices(WORKS, broken=dict.fromkeys((OPENALEX, CROSSREF, DATACITE, REGISTRY), broken()))  # type: ignore[arg-type]
        results = await check(services, GOOD, MADE_UP, f"{GOOD} https://doi.org/{PROSPECT.doi}")
        assert {r.status for r in results} == {Status.NOT_CHECKED}

    async def test_a_minor_service_being_down_is_only_mentioned(self) -> None:
        services = FakeServices(WORKS, broken={DATACITE: broken()})  # type: ignore[dict-item]
        (result,) = await check(services, MADE_UP)
        assert result.status is Status.UNVERIFIED
        assert any("DataCite" in note for note in result.notes)

    async def test_the_free_allowance_running_out(self) -> None:
        spent = lambda: httpx.Response(429, json={"reason": "daily_budget"})  # noqa: E731
        (result,) = await check(FakeServices(WORKS, broken={OPENALEX: spent}), MADE_UP)
        assert result.status is Status.NOT_CHECKED
        assert "usage limit" in result.notes[0]


class TestManners:
    async def test_two_hundred_references_take_few_searches(self) -> None:
        works = [
            Work(f"The history of subject {word} in modern times", [("Ann", "Lee")], 2001, doi=f"10.1000/{word}")
            for word in _words(200)
        ]
        services = FakeServices(works)
        results = await check(services, *(f"Lee, A. (2001). {w.title}. Oslo." for w in works))
        assert {r.status for r in results} == {Status.VERIFIED}
        # One free lookup each, and then everything about a hundred works at a time.
        assert [r.url.path for r in services.requests].count("/autocomplete/works") == 200
        assert len(services.requests) == 202

    async def test_the_slow_searches_stop_after_a_while(self, clock: Clock) -> None:
        services = FakeServices(WORKS)
        texts = [f"Nobody, N. (2001). {word} {word}ism and the {word} question. Lagos." for word in _words(120)]
        started = clock.now
        results = await check(services, *texts)
        assert len(services.asked(CROSSREF)) < 120
        assert clock.now - started < 300
        assert {r.status for r in results} == {Status.UNVERIFIED}
        assert "Crossref" in results[0].searched

    async def test_nobody_is_cut_short_when_openalex_is_down(self) -> None:
        services = FakeServices(WORKS, broken={OPENALEX: broken()})  # type: ignore[dict-item]
        texts = [f"Nobody, N. (2001). {word} {word}ism and the {word} question. Lagos." for word in _words(120)]
        await check(services, *texts)
        assert len(services.asked(CROSSREF)) == 120

    async def test_with_a_key_whole_lists_are_checked_at_once(self) -> None:
        services = FakeServices(WORKS)
        (result,) = await check(services, GOOD, key="secret")
        assert result.status is Status.VERIFIED
        assert [r.url.path for r in services.requests] == ["/references/check"]

    async def test_progress_only_goes_forward(self) -> None:
        seen: list[tuple[int, int]] = []
        await check_references(
            refs(GOOD, MADE_UP, GOOD),
            on_progress=lambda done, total: seen.append((done, total)),
            transport=FakeServices(WORKS).transport,
        )
        assert [done for done, _ in seen] == sorted(done for done, _ in seen)
        assert seen[-1] == (3, 3)
        assert {total for _, total in seen} == {3}


class TestPrivacy:
    async def test_only_the_references_leave_the_machine(self) -> None:
        import word

        secret = "The confidential finding of this thesis is that turtles prefer the northern shore"
        file = word.docx(
            word.heading("My unpublished thesis"),
            word.p(f"{secret} (Kahneman & Tversky, 1979; Okonkwo & Varga, 2021)."),
            word.heading("References"),
            word.p(GOOD),
            word.p(MADE_UP),
        )
        log: list[Sent] = []
        services = FakeServices(WORKS)
        document = read(file, ".docx")
        await check_references(document.references, on_send=log.append, transport=services.transport)

        sent = services.everything_sent().casefold()
        for private in ("confidential", "turtles", "northern shore", "unpublished"):
            assert private not in sent
        assert {r.url.host for r in services.requests} <= {OPENALEX, CROSSREF, DATACITE, REGISTRY}
        assert {r.url.scheme for r in services.requests} == {"https"}
        assert log and all(entry.content for entry in log)

    async def test_the_contact_address_goes_only_to_those_who_ask_for_it(self) -> None:
        services = FakeServices(WORKS)
        settings = Settings(contact="library@example.org")
        await check_references(refs(MADE_UP, f"{GOOD} doi:10.9999/x"), settings, transport=services.transport)
        told = {r.url.host for r in services.requests if "library" in f"{r.url} {dict(r.headers)}"}
        assert {r.url.host for r in services.requests} == {OPENALEX, CROSSREF, DATACITE, REGISTRY}
        assert told == {CROSSREF, DATACITE}

    async def test_no_request_is_missing_from_the_log(self) -> None:
        log: list[Sent] = []
        services = FakeServices(WORKS)
        await check_references(
            refs(GOOD, MADE_UP, f"{GOOD} doi:10.9999/x"), on_send=log.append, transport=services.transport
        )
        names = {OPENALEX: "OpenAlex", CROSSREF: "Crossref", DATACITE: "DataCite", REGISTRY: "doi.org"}
        assert {names[r.url.host] for r in services.requests} == {entry.service for entry in log}
        assert len(log) >= len(services.requests)


def _words(count: int) -> list[str]:
    """Made-up words that don't look like one another."""
    starts, ends = (
        "ba ce di fo gu ha je ki lo mu na pe ri so tu".split(),
        "rand slim tork vex zub quil dorf nyst".split(),
    )
    middles = ["", "la", "mo"]
    return [a + b + c for a in starts for b in middles for c in ends][:count]


@pytest.fixture(autouse=True)
def _short_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pipeline, "LAST_SEARCHES", 60.0)
