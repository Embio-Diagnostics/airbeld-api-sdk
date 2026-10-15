"""Tests at the injectable HTTP boundary of the v2 facade."""

import asyncio
import inspect
import json
import time
from typing import get_type_hints

import httpx
import pytest

from airbeld import AirbeldClient, SyncAirbeldClient
from airbeld.exceptions import (
    ApiError,
    AuthError,
    ContractError,
    DeadlineError,
    NetworkError,
    NotFoundError,
    PaymentError,
    RateLimitError,
    UpstreamError,
)
from airbeld.models import ResolvedDeviceId

NOW = "2026-10-15T12:00:00Z"
DEVICE = {
    "uid": "unit",
    "name": "hardware",
    "displayName": "Office",
    "status": "online",
    "lastSeen": NOW,
    "stale": False,
    "legacyId": 12,
}
LINK = {"provider": "google", "region": "", "generation": 1, "status": "active"}


def batch_response(request):
    payload = json.loads(request.content)
    scores = request.url.path == "/api/v2/scores/batch/"
    uids = payload["uids" if scores else "deviceUids"]
    results = []
    for uid in uids:
        entry = {"uid": uid, "status": "forbidden" if uid == "u50" else "ok"}
        if scores:
            entry.update(iaq=None, comfort=None)
            if uid == "u0":
                entry["iaq"] = {
                    "score": 80,
                    "measuredAt": NOW,
                    "freshness": "fresh",
                    "band": "excellent",
                }
        elif uid != "u50":
            entry["sensors"] = {}
        results.append(entry)
    envelope = (
        {"asOf": NOW}
        if scores
        else {
            "period": "latest",
            "start": None,
            "end": None,
            "truncatedTo": None,
        }
    )
    return httpx.Response(200, json={**envelope, "results": results})


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,key",
    [
        ("latest_readings", "/api/v2/readings/batch/", "deviceUids"),
        ("scores", "/api/v2/scores/batch/", "uids"),
    ],
)
async def test_51_devices_two_batches_with_partial_failure(method, path, key):
    requests = []

    async def handler(request):
        requests.append(request)
        if json.loads(request.content)[key][0] == "u0":
            await asyncio.sleep(0.01)  # complete out of order
        return batch_response(request)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async with AirbeldClient("token", client=http) as client:
            result = await getattr(client, method)([f"u{i}" for i in range(51)])
    assert len(requests) == 2
    assert [request.url.path for request in requests] == [path, path]
    assert [len(json.loads(request.content)[key]) for request in requests] == [50, 1]
    assert [entry.uid for entry in result] == [f"u{i}" for i in range(51)]
    assert result[-1].status == "forbidden"
    if method == "scores":
        assert result[0].iaq.band == "excellent"
    else:
        assert json.loads(requests[0].content)["period"] == "latest"
        assert result[-1].sensors is None


@pytest.mark.parametrize("method", ["latest_readings", "scores"])
def test_sync_51_devices_two_batches_with_partial_failure(method):
    requests = []

    def handler(request):
        requests.append(request)
        return batch_response(request)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with SyncAirbeldClient("token", client=http) as client:
            result = getattr(client, method)([f"u{i}" for i in range(51)])
    assert len(requests) == 2
    assert [entry.uid for entry in result] == [f"u{i}" for i in range(51)]
    assert result[-1].status == "forbidden"


@pytest.mark.asyncio
async def test_device_detail_exact_route():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=DEVICE)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        client = AirbeldClient("token", base_url="https://fixture.test/", client=http)
        result = await client.device("unit")
    assert [(request.method, str(request.url)) for request in requests] == [
        ("GET", "https://fixture.test/api/v2/devices/unit/"),
    ]
    assert result.status == "online" and result.stale is False
    assert result.last_seen.isoformat() == "2026-10-15T12:00:00+00:00"


def test_sync_device_detail_exact_route():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=DEVICE)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = SyncAirbeldClient("token", client=http).device("unit")
    assert [request.url.path for request in requests] == ["/api/v2/devices/unit/"]
    assert result.stale is False


@pytest.mark.asyncio
async def test_resolver_201_ids_complete_result_type():
    requests = []

    def handler(request):
        requests.append(request)
        ids = json.loads(request.content)["ids"]
        return httpx.Response(
            200, json=[{"id": value, "uid": f"u{value}"} for value in ids if value != 2]
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await AirbeldClient("token", client=http).resolve_legacy_device_ids(
            [*range(201, 0, -1), 1]
        )
    assert [len(json.loads(request.content)["ids"]) for request in requests] == [200, 1]
    assert all(
        request.url.path == "/api/v2/integrations/legacy-device-ids/resolve" for request in requests
    )
    assert [pair.id for pair in result] == [value for value in range(1, 202) if value != 2]
    assert result[0].uid == "u1"
    assert isinstance(result[0], ResolvedDeviceId)
    assert get_type_hints(ResolvedDeviceId)["id"] is int
    assert get_type_hints(ResolvedDeviceId)["uid"] is str
    assert (
        get_type_hints(AirbeldClient.resolve_legacy_device_ids)["return"] == list[ResolvedDeviceId]
    )


@pytest.mark.parametrize("bad", [{}, {"id": None, "uid": "u1"}, {"id": 1}, {"id": 1, "uid": None}])
def test_sync_resolver_rejects_incomplete_pairs(bad):
    with httpx.Client(
        transport=httpx.MockTransport(lambda request: httpx.Response(200, json=[bad]))
    ) as http:
        with pytest.raises(ContractError, match="ResolvedDeviceId"):
            SyncAirbeldClient("token", client=http).resolve_legacy_device_ids([1])


def test_sync_resolver_chunks_and_omissions():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(
            200,
            json=[
                {"id": value, "uid": f"u{value}"} for value in json.loads(request.content)["ids"]
            ],
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = SyncAirbeldClient("token", client=http).resolve_legacy_device_ids(
            list(range(1, 202))
        )
    assert len(requests) == 2 and len(result) == 201
    assert result[-1].uid == "u201"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "method,path,body",
    [
        ("list_devices", "/api/v2/devices/", [DEVICE]),
        (
            "device_status",
            "/api/v2/devices/status/",
            [{"uid": "unit", "status": "offline", "lastSeen": None, "stale": True}],
        ),
        ("preferences", "/api/v2/user-preferences/", {"unitSystem": "imperial_us"}),
        ("link_google", "/api/v2/integrations/google/link/", LINK),
        ("unlink", "/api/v2/integrations/google/unlink/", None),
    ],
)
async def test_async_facade_routes(method, path, body):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(204) if body is None else httpx.Response(200, json=body)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        result = await getattr(AirbeldClient("token", client=http), method)()
    assert [request.url.path for request in requests] == [path]
    assert requests[0].method == ("POST" if method in ("link_google", "unlink") else "GET")
    if method == "preferences":
        assert result.unit_system == "imperial_us"
    if method == "device_status":
        assert result[0].last_seen is None and result[0].stale


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("list_devices", "/api/v2/devices/", [DEVICE]),
        (
            "device_status",
            "/api/v2/devices/status/",
            [{"uid": "unit", "status": "offline", "lastSeen": None, "stale": True}],
        ),
        ("preferences", "/api/v2/user-preferences/", {"unitSystem": "metric"}),
        ("link_google", "/api/v2/integrations/google/link/", LINK),
        ("unlink", "/api/v2/integrations/google/unlink/", None),
    ],
)
def test_sync_facade_routes(method, path, body):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(204) if body is None else httpx.Response(200, json=body)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        getattr(SyncAirbeldClient("token", client=http), method)()
    assert [request.url.path for request in requests] == [path]


@pytest.mark.asyncio
async def test_alexa_grant_payload_and_no_retry_on_indeterminate_transport():
    requests = []

    def handler(request):
        requests.append(request)
        raise httpx.ReadError("indeterminate")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(NetworkError):
            await AirbeldClient("token", client=http).alexa_grant("grant", "EU")
    assert len(requests) == 1
    assert requests[0].url.path == "/api/v2/integrations/alexa/grant/"
    assert json.loads(requests[0].content) == {"grantCode": "grant", "region": "EU"}


def test_sync_alexa_grant():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={**LINK, "provider": "alexa", "region": "NA"})

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        result = SyncAirbeldClient("token", client=http).alexa_grant("grant", "NA")
    assert result.provider == "alexa"
    assert json.loads(requests[0].content) == {"grantCode": "grant", "region": "NA"}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "status,error",
    [
        (401, AuthError),
        (403, AuthError),
        (402, PaymentError),
        (404, NotFoundError),
        (500, UpstreamError),
        (502, UpstreamError),
        (400, ApiError),
    ],
)
async def test_http_error_types_without_retry(status, error):
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(status, json={"detail": "private server payload"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(error) as caught:
            await AirbeldClient("token", client=http).list_devices()
    assert len(requests) == 1
    assert str(caught.value) == f"HTTP {status}"


@pytest.mark.asyncio
async def test_network_retry_at_transport_boundary():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise httpx.ConnectError("failed")
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await AirbeldClient("token", client=http).list_devices() == []
    assert calls == 2


@pytest.mark.asyncio
async def test_async_retry_after_budget_is_bounded():
    calls = 0

    def handler(request):
        nonlocal calls
        calls += 1
        return httpx.Response(429, headers={"Retry-After": "100"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        started = time.monotonic()
        with pytest.raises(RateLimitError) as caught:
            await AirbeldClient("token", deadline=0.05, client=http).list_devices()
        assert time.monotonic() - started < 0.2
    assert caught.value.retry_after == 100 and calls == 1


def test_sync_retry_after_wait_and_budget(monkeypatch):
    calls = 0
    waits = []
    monkeypatch.setattr("airbeld.client.time.sleep", waits.append)

    def handler(request):
        nonlocal calls
        calls += 1
        return (
            httpx.Response(429, headers={"Retry-After": "0.02"})
            if calls == 1
            else httpx.Response(200, json=[])
        )

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert SyncAirbeldClient("token", client=http).list_devices() == []
    assert waits == [0.02] and calls == 2


def test_sync_retry_after_exceeds_budget_without_sleep(monkeypatch):
    def forbidden_sleep(seconds):
        pytest.fail("must not sleep beyond budget")

    monkeypatch.setattr("airbeld.client.time.sleep", forbidden_sleep)
    with httpx.Client(
        transport=httpx.MockTransport(
            lambda request: httpx.Response(429, headers={"Retry-After": "100"})
        )
    ) as http:
        with pytest.raises(RateLimitError):
            SyncAirbeldClient("token", deadline=0.05, client=http).list_devices()


@pytest.mark.asyncio
async def test_async_rate_limit_without_header_exhausts_budget():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429)

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(RateLimitError) as caught:
            await AirbeldClient("token", client=http, deadline=0.05).list_devices()
    assert caught.value.retry_after is None
    assert len(requests) == 1


def test_sync_rate_limit_without_header_exhausts_budget():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(429)

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(RateLimitError) as caught:
            SyncAirbeldClient("token", client=http, deadline=0.05).list_devices()
    assert caught.value.retry_after is None
    assert len(requests) == 1


@pytest.mark.asyncio
async def test_async_rate_limit_without_header_retries_with_backoff(monkeypatch):
    requests = []
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("airbeld.client.asyncio.sleep", sleep)

    def handler(request):
        requests.append(request)
        return httpx.Response(429) if len(requests) == 1 else httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await AirbeldClient("token", client=http).list_devices() == []
    assert len(requests) == 2
    assert waits == [0.1]


def test_sync_rate_limit_without_header_retries_with_backoff(monkeypatch):
    requests = []
    waits = []
    monkeypatch.setattr("airbeld.client.time.sleep", waits.append)

    def handler(request):
        requests.append(request)
        return httpx.Response(429) if len(requests) == 1 else httpx.Response(200, json=[])

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert SyncAirbeldClient("token", client=http).list_devices() == []
    assert len(requests) == 2
    assert waits == [0.1]


@pytest.mark.asyncio
async def test_async_retry_after_wait_uses_header_value(monkeypatch):
    requests = []
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("airbeld.client.asyncio.sleep", sleep)

    def handler(request):
        requests.append(request)
        return (
            httpx.Response(429, headers={"Retry-After": "0.02"})
            if len(requests) == 1
            else httpx.Response(200, json=[])
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await AirbeldClient("token", client=http).list_devices() == []
    assert len(requests) == 2
    assert waits == [0.02]


def test_sync_network_retry_at_transport_boundary(monkeypatch):
    requests = []
    waits = []
    monkeypatch.setattr("airbeld.client.time.sleep", waits.append)

    def handler(request):
        requests.append(request)
        if len(requests) == 1:
            raise httpx.ConnectError("failed")
        return httpx.Response(200, json=[])

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        assert SyncAirbeldClient("token", client=http).list_devices() == []
    assert len(requests) == 2
    assert waits == [0.1]


@pytest.mark.asyncio
@pytest.mark.parametrize("max_attempts", [1, 2, 4])
async def test_async_persistent_transport_error_stops_at_max_attempts(monkeypatch, max_attempts):
    requests = []
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("airbeld.client.asyncio.sleep", sleep)

    def handler(request):
        requests.append(request)
        raise httpx.ConnectError("persistent failure")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(NetworkError):
            await AirbeldClient(
                "token", client=http, max_attempts=max_attempts, deadline=10
            ).list_devices()
    assert len(requests) == max_attempts
    assert waits == [min(0.1 * 2.0**attempt, 1.0) for attempt in range(max_attempts - 1)]


@pytest.mark.parametrize("max_attempts", [1, 2, 4])
def test_sync_persistent_transport_error_stops_at_max_attempts(monkeypatch, max_attempts):
    requests = []
    waits = []
    monkeypatch.setattr("airbeld.client.time.sleep", waits.append)

    def handler(request):
        requests.append(request)
        raise httpx.ConnectError("persistent failure")

    with httpx.Client(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(NetworkError):
            SyncAirbeldClient(
                "token", client=http, max_attempts=max_attempts, deadline=10
            ).list_devices()
    assert len(requests) == max_attempts
    assert waits == [min(0.1 * 2.0**attempt, 1.0) for attempt in range(max_attempts - 1)]


@pytest.mark.asyncio
async def test_batch_bounded_concurrency_and_total_deadline():
    active = maximum = calls = 0

    async def handler(request):
        nonlocal active, maximum, calls
        active += 1
        calls += 1
        maximum = max(maximum, active)
        try:
            await asyncio.sleep(0.04)
            return batch_response(request)
        finally:
            active -= 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        started = time.monotonic()
        with pytest.raises(DeadlineError):
            await AirbeldClient("token", client=http, concurrency=2, deadline=0.07).scores(
                [f"u{i}" for i in range(251)]
            )
        assert time.monotonic() - started < 0.15
    assert maximum == 2 and calls == 4 and active == 0


@pytest.mark.asyncio
async def test_failed_batch_cancels_other_workers():
    active = 0

    async def handler(request):
        nonlocal active
        if json.loads(request.content)["uids"][0] == "u0":
            await asyncio.sleep(0.01)
            return httpx.Response(503)
        active += 1
        try:
            await asyncio.sleep(1)
            return batch_response(request)
        finally:
            active -= 1

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(UpstreamError):
            await AirbeldClient("token", client=http).scores([f"u{i}" for i in range(51)])
    assert active == 0


@pytest.mark.asyncio
async def test_injected_client_token_timeout_and_ownership():
    requests = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json=[])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        async with AirbeldClient("first", client=http, timeout=0.3) as client:
            client.set_token("second")
            await client.list_devices()
        assert not http.is_closed
    assert requests[0].headers["Authorization"] == "Bearer second"
    assert requests[0].extensions["timeout"] == {
        "connect": 0.3,
        "read": 0.3,
        "write": 0.3,
        "pool": 0.3,
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("method", ["scores", "latest_readings", "resolve_legacy_device_ids"])
async def test_empty_batches_make_no_requests(method):
    def handler(request):
        pytest.fail("empty input must not fetch the estate")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        assert await getattr(AirbeldClient("token", client=http), method)([]) == []


def test_v1_surface_removed():
    import airbeld

    assert not hasattr(airbeld, "async_login")
    for name in (
        "async_get_devices",
        "async_get_readings_by_date",
        "async_get_all_readings_by_date",
    ):
        assert not hasattr(AirbeldClient, name)
    assert not hasattr(AirbeldClient, "alexa_lifecycle_event")
    assert inspect.iscoroutinefunction(AirbeldClient.scores)
    assert not inspect.iscoroutinefunction(SyncAirbeldClient.scores)
