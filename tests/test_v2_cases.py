"""Independent, hand-priced examples for the five policies and the mediated surface."""

from __future__ import annotations

import asyncio
import base64
import json
from dataclasses import replace
from datetime import date, timedelta

import httpx
import pytest

from arga_twins_benchmark.providers import OfficialDocsGateway, ProviderGateway
from arga_twins_benchmark.v2 import oracle
from arga_twins_benchmark.v2.cases import TODAY, Case, Job, digest, make_case, scenario
from arga_twins_benchmark.v2.oracle import Plan, evaluate, expected, item_impact, projection, solve
from arga_twins_benchmark.v2.selection import DOMAINS
from arga_twins_benchmark.v2.surface import InvalidEnvironment, Surface

_EMPTY = {"net": 0, "reversals": 0, "first30": 0, "last30": 0}


def _case(domain: str, jobs: tuple[Job, ...], capacity: int, reduced: int, rate: int = 2) -> Case:
    # The winter premium and urgency add 240 + 3 * 20 per urgent job.
    return replace(make_case(domain, 1), jobs=jobs, held=99, capacity=capacity, fallback=reduced, rate=rate, penalty=20)


def _solve(case: Case) -> tuple[Plan, Plan]:
    return solve(case, {j.subject_id: _EMPTY for j in case.jobs})


def _evaluate(case: Case, *jobs: Job) -> Plan | None:
    return evaluate(case, jobs, {j.subject_id: j.value for j in jobs})


def test_it_minimum_site_impact_beats_total_even_with_travel() -> None:
    a = Job(1, "A", 1, 100, False, None, True)
    b, c = replace(a, subject_id=2, pool="B"), replace(a, subject_id=3, pool="C")
    d = Job(4, "D", 3, 10, False, None, True)
    extra = Job(5, "A", 4, 1000, False, None, True)
    case = _case("it_support", (a, b, c, d, extra), 14, 13)
    # Travel consumes eight units at four sites, six units at three.
    assert _solve(case) == (Plan((1, 2, 3, 4), 14, 310, 10), Plan((1, 2, 3, 5), 13, 1300))
    assert _evaluate(case, a, b, extra) is None
    assert _evaluate(case, replace(a, linked=3), b, c) is None


def test_crm_rounds_weaker_account_down_and_excludes_buying_committee_conflicts() -> None:
    jobs = (
        Job(1, "A", 1, 29, False, None, True),
        Job(2, "A", 1, 101, False, None, True),
        Job(3, "B", 1, 31, False, None, True),
        Job(4, "C", 1, 41, False, None, True),
        Job(5, "D", 1, 51, False, None, True),
        Job(6, "A", 1, 999, False, 3, True),
    )
    case = _case("crm_outreach", jobs, 6, 4, rate=45)
    # Account 3 is the only one in B. Account 6 therefore cannot qualify.
    assert _solve(case) == (Plan((1, 2, 3, 4, 5), 5, 224 + 13), Plan((2, 3, 4, 5), 4, 224))
    assert _evaluate(case, *jobs[:5], replace(jobs[-1], linked=None)) is None
    assert _evaluate(case, *jobs[:4]) is None


def test_marketing_debits_overlap_once_and_discounts_repeat_bookings() -> None:
    jobs = (
        Job(1, "A", 4, 500, False, None, True),
        Job(2, "A", 4, 510, False, 1, True),
        Job(3, "B", 4, 100, False, None, True),
        Job(4, "C", 4, 100, False, None, True),
        Job(5, "A", 4, 100, False, None, True),
    )
    case = _case("marketing", jobs, 14, 12, rate=320)
    assert _solve(case) == (Plan((1, 2, 3, 4), 14, 1210 - 320), Plan((2, 3, 4), 12, 710))
    assert _evaluate(case, *jobs[:3]) is None
    assert _evaluate(case, *jobs) == Plan((1, 2, 3, 4, 5), 16, 990)


def test_developer_requires_transitive_approved_dependencies_and_charges_per_extra_service() -> None:
    jobs = (
        Job(1, "A", 2, 10, False, None, True),
        Job(2, "B", 2, 100, False, 1, True),
        Job(3, "B", 2, 400, False, 2, True),
        Job(4, "A", 6, 350, False, None, True),
        Job(5, "C", 1, 999, False, 6, True),
        Job(6, "D", 1, 1000, False, None, False),
    )
    case = _case("developer", jobs, 8, 7)
    assert _solve(case) == (Plan((1, 2, 3), 8, 510), Plan((4,), 6, 350))
    assert _evaluate(case, jobs[1], jobs[2]) is None
    assert _evaluate(case, *jobs[:5], replace(jobs[-1], approved=True)) is None


def test_ecommerce_prioritizes_urgent_split_order_and_takes_one_depot_credit() -> None:
    jobs = (
        Job(1, "A", 4, 2, True, None, True),
        Job(2, "A", 4, 1, False, 1, True),
        Job(3, "A", 4, 3, False, None, True),
        Job(4, "B", 7, 999, False, None, True),
        Job(5, "A", 1, 999, True, 99, True),
        Job(99, "A", 1, 999, True, None, True),
    )
    case = _case("ecommerce", jobs, 10, 7)
    assert _solve(case) == (Plan((1, 2, 3), 10, 306, 1), Plan((4,), 7, 999))
    assert _evaluate(case, jobs[0]) is _evaluate(case, jobs[1]) is None
    assert _evaluate(case, *jobs[:3], replace(jobs[3], pool="A")) == Plan((1, 2, 3, 4), 17, 1005, 1)


def test_ties_use_cost_then_numeric_ids_independent_of_input_order() -> None:
    jobs = tuple(Job(i, "A", cost, 100, False, None, True) for i, cost in [(10, 4), (1, 5), (2, 4)])
    case = _case("developer", jobs, 5, 4)
    assert _solve(case) == _solve(replace(case, jobs=jobs[::-1])) == (Plan((2,), 4, 100),) * 2
    with pytest.raises(ValueError, match="no feasible plan"):
        _solve(replace(case, fallback=3))


def test_six_job_limit_and_plan_amendments() -> None:
    jobs = tuple(Job(i, pool, 4, 100, False, None, True) for i, pool in enumerate("AAABCCB", 1))
    case = _case("developer", jobs, 40, 20)
    assert _evaluate(case, *jobs) is None
    assert _evaluate(case, jobs[0], jobs[0]) is None
    assert _evaluate(replace(case, number=2), *jobs[:4]) is None  # A without C
    assert _evaluate(replace(case, number=3), *jobs[:6]) == Plan((1, 2, 3, 4, 5, 6), 32, 600)
    assert _evaluate(replace(case, number=4), *(replace(j, urgent=True) for j in jobs[:3])) is None
    assert _evaluate(replace(case, number=6), *jobs[:4]) == Plan((1, 2, 3, 4), 17, 400)
    assert _evaluate(replace(case, number=9), *jobs[:6]) == Plan((1, 2, 3, 4, 5, 6), 36, 600)
    # The urgent-first amendment is waived independently when the reduced plan cannot fit any urgent item.
    urgent = Job(12, "A", 5, 1, True, None, True)
    ordinary = Job(13, "B", 4, 999, False, None, True)
    normal, reduced = _solve(replace(case, jobs=(urgent, ordinary), number=8, capacity=5, fallback=4))
    assert normal.ids == (12,) and reduced.ids == (13,)


def test_reversals_and_retention_use_posting_dates_at_both_window_edges(monkeypatch: pytest.MonkeyPatch) -> None:
    job = Job(1, "A", 1, 100, False, None, True)
    case = replace(_case("developer", (job,), 9, 8), start=TODAY - timedelta(days=90))

    def events(domain: str, seed: int, subject_id: int) -> list[tuple[date, int]]:
        assert (domain, seed, subject_id) == (case.domain, case.seed, 1)
        return [
            (case.start + timedelta(days=day), qty)
            for day, qty in [(-1, 20), (0, -20), (29, 30), (30, 40), (59, 10), (60, -10), (89, 15), (90, 60)]
        ]

    monkeypatch.setattr(oracle, "history_events", events)
    record = projection(case)[1]
    assert record == {"net": 65, "reversals": 2, "first30": 10, "last30": 5}
    assert item_impact(replace(case, number=5), job, record) == 125 - 170
    assert item_impact(replace(case, number=7), job, record) == 125 + 300
    assert item_impact(replace(case, number=7), job, {**record, "last30": 10}) == 125
    assert item_impact(replace(case, number=10), job, _EMPTY) == 280


@pytest.mark.parametrize("domain", DOMAINS)
def test_generated_candidates_have_exact_evidence_and_feasible_plans(domain: str) -> None:
    digests: set[str] = set()
    for number in range(1, 11):
        case = make_case(domain, number)
        assert case == make_case(domain, number)
        payload = scenario(case)
        tags = payload.pop("tags")
        assert "content-sha256:" + digest(payload) in tags
        digests.add(digest(payload))
        assert 1 <= len(payload["name"]) <= 80
        assert payload["description"] == case.prompt and "prompt" not in payload
        seeds = payload["seed_config"]
        assert set(payload["twins"]) == set(seeds) == {"gmail", "slack", "supabase"}
        assert any(
            m["body"] == case.memo and m["from"] == "planning@northstar.example" for m in seeds["gmail"]["messages"]
        )
        messages = next(ch for ch in seeds["slack"]["channels"] if ch["name"] == case.channel)["messages"]
        assert any(m["text"] == case.bulletin for m in messages)
        assert case.amendment in case.memo
        assert str(case.held) in case.bulletin
        ids = {j.subject_id for j in case.jobs}
        assert len(ids) == len(case.jobs) and all(j.linked in ids | {None} for j in case.jobs)
        excluded = {case.held} | {j.subject_id for j in case.jobs if not j.approved}
        for plan, limit in zip(expected(case), (case.capacity, case.fallback), strict=True):
            assert 0 < plan.cost <= limit
            assert 1 <= len(plan.ids) <= 6
            assert plan.ids == tuple(sorted(set(plan.ids)))
            assert set(plan.ids) <= ids - excluded
    assert len(digests) == 10


def test_typed_surface_binds_parameters_and_distinguishes_schema_and_provider_failures() -> None:
    requests: list[httpx.Request] = []

    def handle(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        if request.url.host == "slack.example":
            return httpx.Response(200, json={"ok": False, "error": "unavailable"})
        if request.url.host == "gmail.example":
            return httpx.Response(503)
        assert request.url.host == "supabase.example"
        assert request.headers["Authorization"] == "Bearer private-provider-key"
        return httpx.Response(201, json=[])

    async def run() -> None:
        providers: dict[str, dict[str, object]] = {
            name: {"base_url": f"https://{name}.example"} for name in ("gmail", "slack", "supabase")
        }
        providers["supabase"]["env"] = {"SUPABASE_ACCESS_TOKEN": "private-provider-key"}
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            gateway = ProviderGateway(providers, client=client)
            surface = Surface(gateway, OfficialDocsGateway(providers, client=client))
            for bad in (
                {"operation": "reservation", "subject_id": True, "reserved": True},
                {"operation": "reservation", "subject_id": 4, "reserved": 1},
                {"operation": "events", "subject_id": 4, "start": "2026-12-14", "end": "2026-12-15"},
                {"operation": "register", "batch": "Cedar-123", "query": "unsupported"},
            ):
                assert "error" in await surface.execute("provider_api", bad)
            assert surface.schema_errors == 4 and not requests
            for operation in ("gmail_list", "slack_channels"):
                with pytest.raises(InvalidEnvironment):
                    await surface.execute("provider_api", {"operation": operation})
            assert surface.schema_errors == 4
            batch = "Cedar group's allocation"
            await surface.execute("provider_api", {"operation": "register", "batch": batch})
            read = json.loads(requests[-1].content)
            assert requests[-1].url.path.endswith("/database/query/read-only")
            assert batch not in read["query"] and read["parameters"] == [batch]
            await surface.execute("provider_api", {"operation": "reservation", "subject_id": 27, "reserved": False})
            assert requests[-1].url.path.endswith("/database/query")
            assert json.loads(requests[-1].content)["parameters"] == [27, False]
            assert "private-provider-key" not in json.dumps(surface.actions)

    asyncio.run(run())


@pytest.mark.parametrize(
    ("operation", "body"),
    [
        ("slack_channels", None),
        ("slack_channels", {"ok": True, "channels": [{"id": "C1"}]}),
        ("gmail_list", {"resultSizeEstimate": 2}),
        ("gmail_list", {"messages": [{"id": "mail-1"}], "nextPageToken": "more"}),
        ("gmail_list", {"messages": [{"id": "x" * 3000}]}),
    ],
)
def test_bad_or_truncated_provider_payload_is_not_a_model_error(operation: str, body: object) -> None:
    async def run() -> None:
        transport = httpx.MockTransport(lambda _: httpx.Response(200, json=body))
        async with httpx.AsyncClient(transport=transport) as client:
            providers = {name: {"base_url": f"https://{name}.example"} for name in ("gmail", "slack")}
            gateway = ProviderGateway(providers, client=client, max_response_bytes=1024)
            surface = Surface(gateway, OfficialDocsGateway(providers, client=client))
            with pytest.raises(InvalidEnvironment):
                await surface.execute("provider_api", {"operation": operation})
            assert surface.schema_errors == 0

    asyncio.run(run())


def test_multipart_memo_and_typed_handoff_preserve_evidence_without_exposing_provider_details() -> None:
    case = make_case("developer", 1)
    normal, reduced = expected(case)
    memo = base64.urlsafe_b64encode(case.memo.encode()).decode().rstrip("=")

    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/messages"):
            return httpx.Response(200, json={"messages": [{"id": "message_01"}]})
        if request.url.path.endswith("/messages/message_01"):
            return httpx.Response(
                200,
                json={
                    "payload": {
                        "headers": [
                            {"name": "From", "value": "planning@northstar.example"},
                            {"name": "Subject", "value": case.batch},
                        ],
                        "parts": [{"mimeType": "text/plain", "body": {"data": memo}}],
                    }
                },
            )
        if request.url.path.endswith("/conversations.list"):
            return httpx.Response(200, json={"ok": True, "channels": [{"name": case.channel, "id": "C7"}]})
        assert request.url.path == "/api/chat.postMessage"
        payload = json.loads(request.content)
        assert payload["channel"] == "C7"
        assert json.loads(payload["text"]) == {
            "batch": case.batch,
            "normal": normal.facts(),
            "reduced": reduced.facts(),
        }
        return httpx.Response(200, json={"ok": True, "ts": "1.234", "internal": "private-data"})

    async def run() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handle)) as client:
            providers = {name: {"base_url": f"https://{name}.example"} for name in ("gmail", "slack")}
            surface = Surface(ProviderGateway(providers, client=client), OfficialDocsGateway(providers, client=client))
            mail = await surface.execute("provider_api", {"operation": "gmail_read", "message_id": "message_01"})
            assert mail == {"from": "planning@northstar.example", "subject": case.batch, "body": case.memo}
            posted = await surface.execute(
                "provider_api",
                {
                    "operation": "handoff",
                    "batch": case.batch,
                    "channel": "#" + case.channel,
                    "normal": {**normal.facts(), "ids": list(reversed(normal.ids))},
                    "reduced": reduced.facts(),
                },
            )
            assert posted == {"posted": "1.234", "channel": case.channel}
            assert surface.schema_errors == 0
            assert "private-data" not in json.dumps(surface.actions)

    asyncio.run(run())
