"""How each service is asked, how its answers are read, and what happens when it misbehaves."""

from __future__ import annotations

import json
from collections.abc import Callable

import httpx
import pytest
from conftest import Clock
from fakes import CROSSREF, DATACITE, OPENALEX, REGISTRY, FakeServices, Work
from thesis_checker.models import Person, Reference, RefType
from thesis_checker.services import Caller, Crossref, DataCite, DoiRegistry, OpenAlex, Sent, ServiceDown
from thesis_checker.services import crossref as crossref_service
from thesis_checker.services import datacite as datacite_service
from thesis_checker.services import openalex as openalex_service
from thesis_checker.services.base import doi_link

PROSPECT = Work(
    "Prospect Theory: An Analysis of Decision under Risk",
    [("Daniel", "Kahneman"), ("Amos", "Tversky")],
    1979,
    doi="10.2307/1914185",
    venue="Econometrica",
    volume="47",
    pages="263-291",
)


def client(answer: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.MockTransport(answer))


def caller(answers: list[httpx.Response | Exception], **options: float) -> tuple[Caller, list[httpx.Request]]:
    """A caller whose service gives these answers in turn."""
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        result = answers[min(len(seen), len(answers)) - 1]
        if isinstance(result, Exception):
            raise result
        return result

    settings = {"per_second": 1, "at_once": 1} | options
    return Caller("Test", client(answer), **settings), seen  # type: ignore[arg-type]


async def get(service: Caller) -> httpx.Response | None:
    return await service.request("GET", "https://example.org/", purpose="Test", content=["something"])


class TestCaller:
    async def test_keeps_to_its_pace(self, clock: Clock) -> None:
        service, seen = caller([httpx.Response(200)], per_second=2)
        started = clock.now
        for _ in range(4):
            await get(service)
        assert len(seen) == 4
        assert clock.now - started >= 1.5

    async def test_can_rest_after_a_slow_answer(self, clock: Clock) -> None:
        def slow(_: httpx.Request) -> httpx.Response:
            clock.now += 10
            return httpx.Response(200)

        service = Caller("Test", client(slow), per_second=1, at_once=1, rest=1)
        started = clock.now
        await get(service)
        await get(service)
        assert clock.now - started >= 21

    async def test_slows_down_when_the_service_says_so(self, clock: Clock) -> None:
        limits = {"x-rate-limit-limit": "1", "x-rate-limit-interval": "5s"}
        service, _ = caller([httpx.Response(200, headers=limits)], per_second=10)
        await get(service)
        started = clock.now
        await get(service)
        await get(service)
        assert clock.now - started >= 5

    async def test_waits_and_tries_again_when_refused(self, clock: Clock) -> None:
        service, seen = caller([httpx.Response(429), httpx.Response(429), httpx.Response(200)])
        response = await get(service)
        assert response is not None and response.status_code == 200
        assert len(seen) == 3

    async def test_waits_as_long_as_it_is_told_to(self, clock: Clock) -> None:
        service, _ = caller([httpx.Response(429, headers={"retry-after": "20"}), httpx.Response(200)])
        started = clock.now
        await get(service)
        assert clock.now - started >= 20

    async def test_goes_on_without_a_service_that_asks_for_too_long_a_wait(self) -> None:
        service, seen = caller([httpx.Response(429, headers={"retry-after": "3600"})])
        with pytest.raises(ServiceDown, match="usage limit"):
            await get(service)
        assert len(seen) == 1

    async def test_goes_on_when_the_free_daily_allowance_is_used_up(self) -> None:
        service, seen = caller([httpx.Response(429, json={"reason": "daily_budget"})])
        with pytest.raises(ServiceDown, match="usage limit"):
            await get(service)
        assert len(seen) == 1

    @pytest.mark.parametrize("problem", [httpx.ReadTimeout("slow"), httpx.ConnectError("gone"), httpx.Response(503)])
    async def test_gives_up_after_two_failures_and_never_asks_again(self, problem: httpx.Response | Exception) -> None:
        service, seen = caller([problem])
        for _ in range(3):
            with pytest.raises(ServiceDown):
                await get(service)
        assert len(seen) == 2

    async def test_one_failure_is_forgiven(self) -> None:
        service, _ = caller([httpx.Response(502), httpx.Response(200)])
        assert await get(service) is not None

    async def test_nothing_found_is_an_answer_too(self) -> None:
        service, seen = caller([httpx.Response(404)])
        assert await get(service) is None
        assert len(seen) == 1

    async def test_a_refused_key_is_explained(self) -> None:
        service, _ = caller([httpx.Response(401)])
        with pytest.raises(ServiceDown, match="key"):
            await get(service)


class TestCrossref:
    async def test_looks_up_dois_in_batches(self) -> None:
        services = FakeServices([PROSPECT])
        async with httpx.AsyncClient(transport=services.transport) as http:
            dois = [f"10.1000/{i}" for i in range(60)] + ["10.2307/1914185"]
            found = await Crossref(http).by_doi(dois)
        assert list(found) == ["10.2307/1914185"]
        assert len(services.requests) == 2

    async def test_a_doi_with_a_comma_is_asked_for_alone(self) -> None:
        work = Work("A title", [("A", "Bee")], 2001, doi="10.1000/a,b")
        services = FakeServices([work])
        async with httpx.AsyncClient(transport=services.transport) as http:
            assert list(await Crossref(http).by_doi(["10.1000/a,b"])) == ["10.1000/a,b"]

    async def test_no_contact_address_is_sent_unless_one_is_set(self) -> None:
        services = FakeServices([PROSPECT])
        async with httpx.AsyncClient(transport=services.transport) as http:
            await Crossref(http).search("Prospect theory")
            await Crossref(http, contact="library@example.org").search("Prospect theory")
        without, with_contact = services.requests
        assert "mailto" not in str(without.url)
        assert with_contact.url.params["mailto"] == "library@example.org"

    def test_reads_a_record(self) -> None:
        record = crossref_service.to_record(
            {
                "DOI": "10.1000/ABC",
                "type": "journal-article",
                "title": ["Growth &amp; <i>Change</i>"],
                "subtitle": ["A Study"],
                "original-title": ["Wachstum und Wandel"],
                "author": [{"given": "Ann", "family": "Lee"}, {"name": "The Growth Group"}, {"given": "nobody"}],
                "issued": {"date-parts": [[2004, 5]]},
                "published-print": {"date-parts": [[2005]]},
                "container-title": ["Journal of Change"],
                "volume": "12",
                "page": "101-9",
            }
        )
        assert record is not None
        assert record.title == "Growth & Change: A Study"
        assert record.other_titles == ["Wachstum und Wandel"]
        assert record.authors == [Person(family="Lee", given="Ann"), Person(family="The Growth Group")]
        assert record.years == [2004, 2005]
        assert (record.volume, record.first_page, record.last_page) == ("12", "101", "9")
        assert (record.doi, record.type, record.retracted) == ("10.1000/abc", RefType.ARTICLE, False)

    def test_r_is_data_that_comes_in_versions(self) -> None:
        r = {"type": "database", "title": ["R: A Language and Environment for Statistical Computing"]}
        record = crossref_service.to_record(r | {"author": [{"name": "R Core Team"}], "DOI": "10.32614/r.manuals"})
        assert record is not None and record.type is RefType.DATASET

    @pytest.mark.parametrize("date", [{"date-parts": [[None]]}, {"date-parts": []}, None])
    def test_a_missing_date_is_no_date(self, date: object) -> None:
        record = crossref_service.to_record({"title": ["A title"], "issued": date})
        assert record is not None and record.years == []

    @pytest.mark.parametrize(
        "item",
        [
            {"title": ["RETRACTED: A title"]},
            {"title": ["A title"], "updated-by": [{"type": "retraction"}]},
            {"title": ["A title"], "updated-by": [{"type": "correction"}, {"type": "withdrawal"}]},
        ],
    )
    def test_retractions(self, item: dict[str, object]) -> None:
        record = crossref_service.to_record(item)
        assert record is not None and record.retracted

    def test_a_correction_is_not_a_retraction(self) -> None:
        record = crossref_service.to_record({"title": ["A title"], "updated-by": [{"type": "correction"}]})
        assert record is not None and not record.retracted

    @pytest.mark.parametrize(
        "item",
        [
            {"title": []},
            {"title": ["Retraction: A title"]},
            {"title": ["Correction to: A title"]},
            {"title": ["Book Review: A title"]},
            {"title": ["Econometrica"], "type": "journal"},
            {"title": ["Review for A title"], "type": "peer-review"},
        ],
    )
    def test_notices_and_reviews_are_not_the_work(self, item: dict[str, object]) -> None:
        assert crossref_service.to_record(item) is None


class TestOpenAlex:
    async def test_many_titles_share_one_search(self) -> None:
        other = Work("Attention Is All You Need", [("Ashish", "Vaswani")], 2017)
        services = FakeServices([PROSPECT, other])
        async with httpx.AsyncClient(transport=services.transport) as http:
            found = await OpenAlex(http).search([["prospect", "theory"], ["attention", "all", "need"]])
        assert {r.title for r in found} == {PROSPECT.title, other.title}
        assert len(services.requests) == 1

    async def test_suggests_works_that_have_a_phrase_in_their_title(self) -> None:
        services = FakeServices([PROSPECT])
        async with httpx.AsyncClient(transport=services.transport) as http:
            openalex = OpenAlex(http)
            assert await openalex.suggest("decision under risk") == ([PROSPECT.id], False)
            assert await openalex.suggest("decision under risk", [2001]) == ([], False)
            assert await openalex.suggest("decision under risk", [1980]) == ([PROSPECT.id], False)  # a year apart
            assert {i: r.title for i, r in (await openalex.by_id([PROSPECT.id])).items()} == {
                PROSPECT.id: PROSPECT.title
            }

    async def test_the_key_goes_in_a_header_and_only_if_there_is_one(self) -> None:
        services = FakeServices([PROSPECT])
        async with httpx.AsyncClient(transport=services.transport) as http:
            await OpenAlex(http).by_doi(["10.2307/1914185"])
            await OpenAlex(http, key="secret-key").by_doi(["10.2307/1914185"])
        without, with_key = services.requests
        assert "authorization" not in without.headers
        assert with_key.headers["authorization"] == "Bearer secret-key"
        assert "secret-key" not in str(with_key.url)

    async def test_reference_check_sends_a_hundred_at_a_time(self) -> None:
        services = FakeServices([PROSPECT])
        references = [Reference(id=str(i), raw=f"Nobody {i}. Nothing.") for i in range(100)]
        references.append(Reference(id="real", raw="Kahneman, D., & Tversky, A. (1979). " + PROSPECT.title))
        async with httpx.AsyncClient(transport=services.transport) as http:
            found = await OpenAlex(http, key="k").check(references)
        assert [len(json.loads(r.content)["references"]) for r in services.requests] == [100, 1]
        assert found["real"][0].title == PROSPECT.title
        assert [a.family for a in found["real"][0].authors] == ["Kahneman", "Tversky"]
        assert found["0"] == []

    def test_reads_a_record(self) -> None:
        record = openalex_service.to_record(
            {
                "id": "https://openalex.org/W1",
                "doi": "https://doi.org/10.1109/CVPR.2016.90",
                "title": "Deep Residual Learning for Image Recognition",
                "publication_year": 2016,
                "type": "conference-paper",
                "authorships": [
                    {"author": {"display_name": "Kaiming He"}},
                    {"author": None, "raw_author_name": "J. Sun"},
                ],
                "biblio": {"volume": None, "first_page": "770", "last_page": "778"},
                "primary_location": {
                    "source": {"display_name": "Computer Vision and Pattern Recognition"},
                    "raw_source_name": "2016 IEEE Conference (CVPR)",
                },
            }
        )
        assert record is not None
        assert [a.family for a in record.authors] == ["He", "Sun"]
        assert (record.doi, record.type) == ("10.1109/cvpr.2016.90", RefType.CONFERENCE)
        assert (record.venue, record.other_venues) == (
            "Computer Vision and Pattern Recognition",
            ["2016 IEEE Conference (CVPR)"],
        )
        assert (record.first_page, record.last_page) == ("770", "778")

    def test_copes_with_missing_parts(self) -> None:
        record = openalex_service.to_record({"id": "https://openalex.org/W2", "title": "A title", "doi": None})
        assert record is not None
        assert (record.authors, record.years, record.venue) == ([], [], None)
        assert record.url == "https://openalex.org/W2"

    @pytest.mark.parametrize("work", [{"title": None}, {"title": "A title", "type": "peer-review"}])
    def test_skips_what_is_not_a_work(self, work: dict[str, object]) -> None:
        assert openalex_service.to_record(work) is None


class TestDataCite:
    async def test_finds_a_thesis(self) -> None:
        thesis = Work("On the Meaning of Things", [("Ana", "Pérez")], 2015, doi="10.5281/zenodo.1", held_by=(DATACITE,))
        services = FakeServices([thesis])
        async with httpx.AsyncClient(transport=services.transport) as http:
            by_doi = await DataCite(http).by_doi(["10.5281/zenodo.1"])
            by_title = await DataCite(http).search("meaning things")
        assert by_doi["10.5281/zenodo.1"].authors == [Person(family="Pérez", given="Ana")]
        assert [r.title for r in by_title] == [thesis.title]

    def test_reads_names_without_separate_parts(self) -> None:
        record = datacite_service.to_record(
            {
                "titles": [{"title": "A dataset"}, {"title": "Ein Datensatz"}],
                "creators": [{"name": "Lee, Ann"}, {"name": "World Bank", "nameType": "Organizational"}],
                "publisher": {"name": "Zenodo"},
                "publicationYear": 2020,
            }
        )
        assert record is not None
        assert record.authors == [Person(family="Lee", given="Ann"), Person(family="World Bank")]
        assert (record.venue, record.other_titles) == ("Zenodo", ["Ein Datensatz"])


def test_links_work_for_unusual_dois() -> None:
    assert doi_link("10.1000/bees_2-1.x") == "https://doi.org/10.1000/bees_2-1.x"
    assert doi_link("10.1002/(SICI)16<1661::AID>3.0;2-2") == "https://doi.org/10.1002/(SICI)16%3C1661::AID%3E3.0;2-2"
    assert doi_link("10.1000/a#b?c%d") == "https://doi.org/10.1000/a%23b%3Fc%25d"
    assert doi_link(None) is None


async def test_doi_registry_knows_what_exists() -> None:
    services = FakeServices(registered={"10.1000/real"})
    async with httpx.AsyncClient(transport=services.transport) as http:
        registry = DoiRegistry(http)
        assert await registry.is_registered("10.1000/real")
        assert not await registry.is_registered("10.1000/made-up")


async def test_everything_sent_is_reported_before_it_goes() -> None:
    log: list[Sent] = []
    services = FakeServices([PROSPECT])
    async with httpx.AsyncClient(transport=services.transport) as http:
        await OpenAlex(http, None, log.append).search([["prospect", "theory"]])
        await Crossref(http, None, log.append).search("Kahneman 1979 Prospect theory")
        await DataCite(http, on_send=log.append).search("prospect")
        await DoiRegistry(http, log.append).is_registered("10.2307/1914185")
    assert [(s.service, s.content) for s in log] == [
        ("OpenAlex", "prospect theory"),
        ("Crossref", "Kahneman 1979 Prospect theory"),
        ("DataCite", "prospect"),
        ("doi.org", "10.2307/1914185"),
    ]
    assert {r.url.host for r in services.requests} == {OPENALEX, CROSSREF, DATACITE, REGISTRY}
