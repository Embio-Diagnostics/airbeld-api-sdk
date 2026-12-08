# Changelog

All notable changes to this project will be documented in this file.

## [Unreleased]

## [1.1.0] - 2026-12-08

### Added

- `voice_device_states(*, uids=(), legacy_ids=())` on both facades: one POST to
  `integrations/voice/device-states/` returning the generated
  `VoiceDeviceStatesResponse` (`as_of` and per-device `ok`/`forbidden` results in
  server order). Input is deduped in first-occurrence order; 0 or more than 50
  unique ids in total, or a bare `str`/`bytes` argument, is refused before any
  request.
- Contract snapshot re-pinned to backend tag `v0.15.0` (`1cde4e9c`); generated
  models gain `VoiceDeviceStatesInputRequest`, `VoiceDeviceStatesResponse`,
  `VoiceDeviceState` and `LegacyId`. `ScoresBatchRequestRequest.uids` changes its
  description text only.

## [1.0.0] - 2026-12-04

### Breaking changes

- The whole package is v2-only. Removed v1 routes, login/token helper,
  integer-addressed and historical/all-readings methods, v1 models and examples.
  v1 users remain on the published 0.x line; 1.0 takes a bearer token.

### Added

- Sync and async v2 facades: devices, latest readings, scores, estate status,
  preferences, legacy-id resolution and integration link/grant/unlink endpoints.
- Pinned backend OpenAPI snapshot and reproducible generated Pydantic v2 models;
  `just contract-check` verifies checksum and generated-model drift.
- Batches capped at 50 (readings/scores) and 200 (legacy resolver), bounded async
  workers and operation budgets, injectable httpx clients and typed failures.
- Complete resolver result type despite the archive's optional read-only fields.

### Fixed

- S1: async Retry-After waits use `asyncio.sleep`, leaving the event loop responsive.
- Retry waits no longer exceed the remaining operation budget.

### Release status

- GitHub pre-release artifact attachment and hash-pinned install verification are
  post-merge orchestrator steps. Nothing is published to PyPI by this change.

## [0.4.0 CI changes] - Unreleased on 0.x

### Fixed

- **User-Agent version:** requests sent `airbeld-api-sdk/0.1.1` regardless of the installed
  version. `src/airbeld/version.py` is now the single version source: the package metadata
  (via hatch), `airbeld.__version__` and the User-Agent all read it.

### Added

- GitHub Actions CI (ruff, mypy strict, pytest on Python 3.10-3.13, build + wheel smoke
  import) and `just ci` to run the same checks locally.
- Publish workflow: tags `v*rc*` / `v*.dev*` and manual runs publish to TestPyPI only; a final
  `vX.Y.Z` tag publishes to PyPI only after manual approval of the `pypi` environment. Every tag
  also attaches the wheel with its sha256 to a GitHub pre-release.
- `tests/defects.yaml` and `scripts/check_defects.py` to track known defects.

## [0.4.0] - 2025-10-14

### Breaking Changes

- **Renamed `TelemetryBundle` → `Readings`** for naming consistency with API methods and clearer semantics

### Added

- **New endpoint `async_get_all_readings_by_date()`** - Fetch telemetry readings for all user devices in a single API call
- **New model `DeviceReadings`** - Device object with metadata and sensor readings, returned by `async_get_all_readings_by_date()`
- New example `examples/get_all_readings.py` demonstrating how to fetch readings for all devices
- Comprehensive API documentation for the new endpoint in README

### Changed

- API Reference documentation updated with `async_get_all_readings_by_date()` method and `DeviceReadings` model
- Model naming improved for consistency: `TelemetryBundle` → `Readings`

## [0.3.0] - 2025-10-14

### Breaking Changes

- **Query parameter names updated** to match actual API specification:
  - `start` → `start_date` (now accepts `YYYY-MM-DD` string format or `'today'`, not datetime objects)
  - `end` → `end_date` (now accepts `YYYY-MM-DD` string format or `'today'`, not datetime objects)
  - `sensors` → `sensor` (now accepts single sensor name string, not a list)
  - `aggregate` → `period` (values: `'hour'` or `'day'`)

### Removed

- **Removed `device_uid` field** from `TelemetryBundle` model - the API response does not include device identifiers; the device is known from request context

### Added

- New example `examples/get_historical_readings.py` demonstrating how to fetch multiple readings for a date range with hourly/daily aggregation
- Comprehensive documentation for historical readings in README

### Changed

- Updated all examples to use correct API parameter names
- Updated API contract documentation to reflect actual Swagger specification
- Simplified `TelemetryBundle` to match actual API response structure (sensors only)

### Fixed

- Query parameters now match the actual API specification from Swagger
- Date format changed from ISO 8601 timestamps to `YYYY-MM-DD` strings as required by the API

## [0.2.0] - 2025-10-13

### Added
- Optional date parameters: `start` and `end` parameters in `async_get_readings_by_date()` are now optional, allowing users to fetch latest readings without specifying a date range
- New example: `examples/get_latest_readings.py` demonstrating how to fetch latest readings
- README section showing simplified usage for getting latest readings

### Fixed
- Added missing camelCase alias for `TelemetryMetric.display_name` field to properly map API's `displayName`
- Added missing camelCase aliases to `Device` model fields (`deviceType`, `isLocked`, `hardwareModel`, etc.)
- All Pydantic models now include `populate_by_name=True` for better flexibility

### Changed
- API contract documentation now correctly shows camelCase wire format from API responses
- Test mocks updated to use actual camelCase format as returned by API

### Removed
- Removed unused `created_at` and `updated_at` fields from `Device` model (not used in current API)

## [0.1.0] - 2025-10-12

### Added
- Initial public release of airbeld-api-sdk
- Async HTTP client (`AirbeldClient`) for Airbeld API
- Device management: list devices with full metadata (name, status, location, timezone)
- Telemetry data: fetch readings by date range with optional sensor filtering
- Authentication: JWT token support with `async_login()` helper for email/password
- Token management: `set_token()` method for runtime token refresh
- Type safety: full type hints with `py.typed` marker for mypy support
- Error handling: structured exceptions (`AuthError`, `RateLimitError`, `NetworkError`, `ApiError`)
- Retry logic: automatic retries with exponential backoff and jitter
- Rate limit handling: respects `Retry-After` headers on 429 responses
- Pydantic models: automatic camelCase ↔ snake_case mapping for API compatibility
- Comprehensive test suite using pytest and respx for HTTP mocking
- CI/CD: GitHub Actions workflow for lint, type-check, and tests on Python 3.10-3.12
- Examples: quickstart and standalone login examples
- Documentation: README with usage examples, API contract, developer guide
