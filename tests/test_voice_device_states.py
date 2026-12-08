"""voice_device_states at the injectable HTTP boundary, on both facades."""

import asyncio
import inspect
import json
from typing import Any, get_type_hints

import httpx
import pytest
from pydantic import ValidationError

from airbeld import AirbeldClient, SyncAirbeldClient
from airbeld._generated import VoiceDeviceState, VoiceDeviceStatesResponse
from airbeld.exceptions import AuthError, ContractError, RateLimitError, UpstreamError

NOW = "2026-12-08T12:00:00Z"
URL = "https://fixture.test/api/v2/integrations/voice/device-states/"
CLIENTS = ["async", "sync"]


def ok_state(uid="u1", legacy_id=10, **overrides):
    state = {
        "uid": uid,
        "legacyId": legacy_id,
        "status": "ok",
        "type": "airbeld_air",
        "connectivity": "online",
        "stale": False,
        "measuredAt": NOW,
        "readings": {"co2": 600, "temperature": 21.5},
        "iaqScore": 82.5,
        "everReported": True,
    }
    state.update(overrides)
    return state


def forbidden_state(uid=None, legacy_id=None):
    return {
        "uid": uid,
        "legacyId": legacy_id,
        "status": "forbidden",
        "type": None,
        "connectivity": None,
        "stale": None,
        "measuredAt": None,
        "readings": None,
        "iaqScore": None,
        "everReported": None,
    }


def envelope(*results):
    return {"asOf": NOW, "results": list(results)}


def reply(body, status=200):
    return lambda request: httpx.Response(status, json=body)


def refuse(request):
    pytest.fail("refused input must not reach the backend")


def call_voice(kind, handler, requests, *args, options=None, **kwargs):
    """Call voice_device_states on one facade; every request lands in ``requests``."""

    def recording(request):
        requests.append(request)
        return handler(request)

    settings: dict[str, Any] = {"base_url": "https://fixture.test", **(options or {})}
    if kind == "sync":
        with httpx.Client(transport=httpx.MockTransport(recording)) as http:
            client = SyncAirbeldClient("token", client=http, **settings)
            return client.voice_device_states(*args, **kwargs)

    async def run():
        async with httpx.AsyncClient(transport=httpx.MockTransport(recording)) as http:
            client = AirbeldClient("token", client=http, **settings)
            return await client.voice_device_states(*args, **kwargs)

    return asyncio.run(run())


def sent(requests):
    return [json.loads(request.content) for request in requests]


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "kwargs,body",
    [
        ({"uids": ["u1"]}, {"uids": ["u1"], "legacyIds": []}),
        ({"legacy_ids": [1]}, {"uids": [], "legacyIds": [1]}),
        (
            {"uids": ["u2", "u1", "u2"], "legacy_ids": [20, 10, 20]},
            {"uids": ["u2", "u1"], "legacyIds": [20, 10]},
        ),
    ],
)
def test_voice_one_request_exact_route_and_body(kind, kwargs, body):
    requests = []
    result = call_voice(kind, reply(envelope(ok_state())), requests, **kwargs)
    assert [(request.method, str(request.url)) for request in requests] == [("POST", URL)]
    assert sent(requests) == [body]
    assert requests[0].headers["Authorization"] == "Bearer token"
    assert isinstance(result, VoiceDeviceStatesResponse)


@pytest.mark.parametrize("kind", CLIENTS)
def test_voice_results_kept_in_server_order_without_merging(kind):
    results = [
        ok_state(uid="u2", legacy_id=20),
        ok_state(uid="u1", legacy_id=None),
        forbidden_state(legacy_id=20_000),
        ok_state(uid="u2", legacy_id=20),
        forbidden_state(legacy_id=10_000),
    ]
    requests = []
    result = call_voice(
        kind,
        reply(envelope(*results)),
        requests,
        uids=["u2", "u1"],
        legacy_ids=[20_000, 20, 10_000],
    )
    assert sent(requests) == [{"uids": ["u2", "u1"], "legacyIds": [20_000, 20, 10_000]}]
    assert [(item.uid, item.legacy_id, item.status) for item in result.results] == [
        ("u2", 20, "ok"),
        ("u1", None, "ok"),
        (None, 20_000, "forbidden"),
        ("u2", 20, "ok"),
        (None, 10_000, "forbidden"),
    ]
    assert result.as_of.isoformat() == "2026-12-08T12:00:00+00:00"


@pytest.mark.parametrize("kind", CLIENTS)
def test_voice_parses_every_documented_result_shape(kind):
    results = [
        ok_state(uid="ok"),
        ok_state(uid="non-cohort", legacy_id=None),
        forbidden_state(uid="stranger"),
        ok_state(uid="quiet", measuredAt=None, readings={}, iaqScore=None, everReported=False),
        ok_state(uid="no-connectivity", connectivity=None, stale=None),
        ok_state(uid="uncached", measuredAt=None, readings={}, iaqScore=None, everReported=None),
        ok_state(uid="mixed-case", readings={"CO2": 1, "pm2_5": 2}),
    ]
    result = call_voice(kind, reply(envelope(*results)), [], uids=[item["uid"] for item in results])
    by_uid = {item.uid: item for item in result.results}
    assert all(isinstance(item, VoiceDeviceState) for item in result.results)

    ok = by_uid["ok"]
    assert (ok.legacy_id, ok.type, ok.connectivity, ok.stale) == (
        10,
        "airbeld_air",
        "online",
        False,
    )
    assert ok.measured_at.isoformat() == "2026-12-08T12:00:00+00:00"
    assert (ok.iaq_score, ok.ever_reported) == (82.5, True)
    assert by_uid["non-cohort"].legacy_id is None and by_uid["non-cohort"].status == "ok"

    stranger = by_uid["stranger"]
    assert stranger.status == "forbidden"
    assert stranger.readings is None and stranger.ever_reported is None
    assert stranger.type is None and stranger.measured_at is None

    quiet = by_uid["quiet"]
    assert quiet.measured_at is None and quiet.readings == {} and quiet.ever_reported is False
    assert by_uid["no-connectivity"].connectivity is None
    assert by_uid["uncached"].ever_reported is None

    readings = by_uid["mixed-case"].readings
    assert type(readings) is dict
    assert readings == {"CO2": 1, "pm2_5": 2}


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "body",
    [
        {"results": [ok_state()]},
        envelope(ok_state(status="unknown")),
        envelope(ok_state(connectivity="unknown")),
        envelope({key: value for key, value in ok_state().items() if key != "readings"}),
        envelope({key: value for key, value in ok_state().items() if key != "everReported"}),
    ],
    ids=[
        "missing-asOf",
        "unknown-status",
        "unknown-connectivity",
        "no-readings",
        "no-everReported",
    ],
)
def test_voice_invalid_response_raises_contract_error(kind, body):
    requests = []
    with pytest.raises(ContractError, match="VoiceDeviceStatesResponse"):
        call_voice(kind, reply(body), requests, uids=["u1"])
    assert len(requests) == 1


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "status,code,error",
    [
        (403, "not_authenticated", AuthError),
        (403, "authentication_failed", AuthError),
        (503, "upstream", UpstreamError),
    ],
)
def test_voice_http_errors_map_without_retry(kind, status, code, error):
    requests = []
    with pytest.raises(error) as caught:
        call_voice(kind, reply({"code": code, "detail": "private"}, status), requests, uids=["u1"])
    assert len(requests) == 1
    assert str(caught.value) == f"HTTP {status}"


@pytest.mark.parametrize("kind", CLIENTS)
def test_voice_429_retried_within_budget(kind, monkeypatch):
    waits = []

    async def sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr("airbeld.client.asyncio.sleep", sleep)
    monkeypatch.setattr("airbeld.client.time.sleep", waits.append)

    def handler(request):
        if len(requests) == 1:
            return httpx.Response(429, headers={"Retry-After": "0.02"})
        return httpx.Response(200, json=envelope(ok_state()))

    requests = []
    result = call_voice(kind, handler, requests, uids=["u1"])
    assert len(requests) == 2 and waits == [0.02]
    assert sent(requests)[0] == sent(requests)[1]
    assert result.results[0].uid == "u1"


@pytest.mark.parametrize("kind", CLIENTS)
def test_voice_429_over_budget_raises_without_sleep(kind, monkeypatch):
    def forbidden_sleep(seconds):
        pytest.fail("must not sleep beyond budget")

    monkeypatch.setattr("airbeld.client.asyncio.sleep", forbidden_sleep)
    monkeypatch.setattr("airbeld.client.time.sleep", forbidden_sleep)
    requests = []
    with pytest.raises(RateLimitError):
        call_voice(
            kind,
            lambda request: httpx.Response(429, headers={"Retry-After": "100"}),
            requests,
            options={"deadline": 0.05},
            uids=["u1"],
        )
    assert len(requests) == 1


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "kwargs",
    [
        {},
        {"uids": [], "legacy_ids": []},
        {"uids": [f"u{i}" for i in range(51)]},
        {"legacy_ids": list(range(1, 52))},
        {"uids": [f"u{i}" for i in range(30)], "legacy_ids": list(range(1, 22))},
    ],
    ids=["no-ids", "empty-lists", "51-uids", "51-legacy-ids", "30-uids-21-legacy-ids"],
)
def test_voice_refuses_zero_or_more_than_50_ids_without_request(kind, kwargs):
    requests = []
    with pytest.raises(ValueError, match="1 to 50 unique") as caught:
        call_voice(kind, refuse, requests, **kwargs)
    assert not isinstance(caught.value, ValidationError)
    assert requests == []


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "kwargs",
    [
        {"uids": "u1"},
        {"uids": b"u1"},
        {"uids": bytearray(b"u1")},
        {"legacy_ids": "12"},
        {"legacy_ids": b"\x01\x02"},
        {"uids": ["u1"], "legacy_ids": b"\x01"},
    ],
    ids=["str-uids", "bytes-uids", "bytearray-uids", "str-legacy", "bytes-legacy", "mixed"],
)
def test_voice_refuses_bare_str_or_bytes_without_request(kind, kwargs):
    requests = []
    with pytest.raises(TypeError, match="bare str or bytes"):
        call_voice(kind, refuse, requests, **kwargs)
    assert requests == []


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "kwargs",
    [{"uids": [""]}, {"legacy_ids": [0]}, {"legacy_ids": [-1]}, {"uids": ["u" * 256]}],
    ids=["empty-uid", "zero-legacy-id", "negative-legacy-id", "long-uid"],
)
def test_voice_refuses_invalid_ids_without_request(kind, kwargs):
    requests = []
    with pytest.raises(ValidationError):
        call_voice(kind, refuse, requests, **kwargs)
    assert requests == []


@pytest.mark.parametrize("kind", CLIENTS)
def test_voice_refuses_positional_call_without_request(kind):
    requests = []
    with pytest.raises(TypeError, match="positional"):
        call_voice(kind, refuse, requests, ["u1"])
    assert requests == []


@pytest.mark.parametrize("kind", CLIENTS)
@pytest.mark.parametrize(
    "kwargs,body",
    [
        (
            {"uids": [f"u{i}" for i in range(25)], "legacy_ids": list(range(1, 26))},
            {"uids": [f"u{i}" for i in range(25)], "legacyIds": list(range(1, 26))},
        ),
        ({"uids": ["u0"] * 205}, {"uids": ["u0"], "legacyIds": []}),
        ({"legacy_ids": [7] * 250}, {"uids": [], "legacyIds": [7]}),
    ],
    ids=["25-uids-25-legacy-ids", "205-duplicate-uids", "250-duplicate-legacy-ids"],
)
def test_voice_accepts_up_to_50_unique_ids_in_one_request(kind, kwargs, body):
    requests = []
    call_voice(kind, reply(envelope()), requests, **kwargs)
    assert sent(requests) == [body]


def test_voice_sync_async_signature_parity():
    async_method = AirbeldClient.voice_device_states
    sync_method = SyncAirbeldClient.voice_device_states
    assert inspect.iscoroutinefunction(async_method)
    assert not inspect.iscoroutinefunction(sync_method)
    assert inspect.signature(async_method) == inspect.signature(sync_method)
    parameters = list(inspect.signature(sync_method).parameters.values())
    assert [parameter.name for parameter in parameters] == ["self", "uids", "legacy_ids"]
    assert all(parameter.kind is parameter.KEYWORD_ONLY for parameter in parameters[1:])
    assert all(parameter.default == () for parameter in parameters[1:])
    assert get_type_hints(async_method) == get_type_hints(sync_method)
    assert get_type_hints(sync_method)["return"] is VoiceDeviceStatesResponse


def test_voice_models_stay_out_of_the_public_namespace():
    import airbeld

    for name in ("VoiceDeviceStatesResponse", "VoiceDeviceState", "VoiceDeviceStatesInputRequest"):
        assert name not in airbeld.__all__
