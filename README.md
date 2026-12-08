# airbeld™ Python SDK

Sync and async bearer-token clients for the v2 API. Requires Python 3.10+.

## 1.0 candidate and compatibility

1.0.0 is a final-version wheel intended for a GitHub **pre-release**, not a PyPI
upload yet. After merge the orchestrator attaches the wheel and SHA256SUMS using
the existing candidate pipeline. Consumers install that exact artifact with its
hash; the coordinated release uploads the same wheel later. Candidate URL and
hash are pending the post-merge build.

The entire 1.0 package is **v2-only**. Users of the old login helper,
integer-addressed readings, historical/all-readings methods and hand-written v1
models must stay on the published 0.x line. Token acquisition and refresh belong
to the caller (for example Home Assistant's OAuth flow). Do not log tokens.

## Quickstart

```python
import asyncio
import os
from airbeld import AirbeldClient

async def main():
    async with AirbeldClient(
        os.environ["AIRBELD_API_TOKEN"],
        base_url=os.environ["AIRBELD_API_BASE"],
        deadline=5.0,
    ) as client:
        devices = await client.list_devices()
        readings = await client.latest_readings([device.uid for device in devices])
        for entry in readings:
            if entry.status != "ok":
                print(entry.uid, entry.status)  # do not silently discard partial failures
                continue
            for series in (entry.sensors or {}).values():
                latest = max(series.values, key=lambda value: value.timestamp, default=None)
                if latest is not None:
                    print(entry.uid, series.display_name, latest.value, series.unit)

if __name__ == "__main__":
    asyncio.run(main())
```

For synchronous scripts use `SyncAirbeldClient` with a regular `with` block and
the same method names, without `await`. The runnable example
`examples/quickstart.py` uses `AIRBELD_API_BASE` and `AIRBELD_API_TOKEN`.

## Facade

| Method (both clients) | Returns / behavior |
|---|---|
| `list_devices()` | Flat list of generated `DeviceV2List`; visible owned/shared/organization devices |
| `device(uid)` | Generated `DeviceV2Detail`, including `status`, `last_seen`, `stale`; only the detail route |
| `latest_readings(uids)` | List of `BatchReadingsEntryV2`, chunked by 50; latest period |
| `scores(uids)` | List of `BatchScoresEntryV2`, chunked by 50; IAQ includes the server's band |
| `device_status()` | Estate-wide list of `DeviceStatusEntry` |
| `preferences()` | One `UserPreferences` object |
| `resolve_legacy_device_ids(ids)` | Sorted, unique list of `ResolvedDeviceId(id: int, uid: str)`, chunked by 200; unknown/inaccessible ids omitted |
| `set_token(new_token)` | Updates bearer authorization on subsequent requests |

Batch input duplicates are removed in first-occurrence order; empty input makes
no request. Batch results preserve chunk order and expose partial `forbidden`
entries, rather than treating them as empty telemetry. A whole-request failure
raises an exception rather than returning an incomplete list. Wire camelCase
fields become snake_case attributes. Models live in `airbeld._generated`; callers
normally consume the facade's typed results instead of constructing wire models.

### Voice assistant methods

airbeld™'s Alexa and Google Home integrations use these methods to link a
person's account and to report device states. Other applications do not need
them.

| Method (both clients) | Returns / behavior |
|---|---|
| `voice_device_states(*, uids=(), legacy_ids=())` | Generated `VoiceDeviceStatesResponse` (`as_of`, `results` of `VoiceDeviceState`) from one request; results in server order (unique uids, then unique legacy ids), each `ok` or `forbidden`; 1–50 unique ids in total, otherwise `ValueError` before any request |
| `link_google()` | Generated `IntegrationLink` |
| `alexa_grant(grant_code, region)` | Generated `IntegrationLink`; region `NA`, `EU`, `FE`; indeterminate exchanges are not retried |
| `unlink()` | Disconnects the caller's Google link; no Alexa lifecycle or user unlink route exists in this contract |

Unlike the batch methods, `voice_device_states` refuses empty input instead of
returning an empty result: the route has no meaningful empty answer. Duplicates
are removed in first-occurrence order before the 50-id total is counted, and
both `uids` and `legacyIds` are always sent as lists. The call is bounded by the
client's `deadline`; when the server's own read budget runs out it answers 503,
raised as `UpstreamError` and not retried.

## Transport and errors

Both constructors accept `timeout` (float or `httpx.Timeout`), `deadline` (seconds,
default 10), `max_attempts` (default 3), and an injectable `client` of the matching
httpx type. Injected clients stay caller-owned; context exit closes only an
SDK-created client. Auth headers are applied per request, not to a shared injected
client's global state. Close the async client with `aclose()` and sync with `close()`.

The async client accepts `concurrency` (default 4), and uses a fixed worker set plus
one total deadline for a batch. Pending workers are cancelled on failure or expiry.
Sync batches are sequential (bounded to one in-flight request), sharing one
monotonic budget; HTTP phase timeouts and retry waits use the remaining budget.
A synchronous transport that ignores its timeout cannot be forcibly cancelled.

429 `Retry-After` (seconds or HTTP date) is honored with `asyncio.sleep` or sync
sleep only if the delay fits the remaining budget. Transport failures and 429s
retry up to the attempt cap; other HTTP failures do not retry. Alexa grant
exchanges never retry automatically. An over-budget Retry-After raises
`RateLimitError` immediately instead of sleeping past the budget.

Errors: `AuthError` (401/403), `RateLimitError` (429, `retry_after`),
`NotFoundError` (404), `PaymentError` (402), `UpstreamError` (5xx), `ApiError`
(other HTTP failures), `NetworkError` (transport), `DeadlineError` (total budget),
`ContractError` (invalid response shape). HTTP messages contain only the status;
`ApiError.response_body` is separate and must not be logged without redaction.

## Development

```bash
uv sync --frozen --all-extras --all-groups
just ci
just contract-check
```

The [contract notes](docs/api-contract.md) pin the exact backend snapshot and
generator. See [DEVELOPER.md](DEVELOPER.md), [CHANGELOG.md](CHANGELOG.md), and
[CONTRIBUTING.md](CONTRIBUTING.md). Licensed under [MIT](LICENSE).
