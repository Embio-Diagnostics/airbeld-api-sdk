# airbeld™ v2 contract

The unmodified OpenAPI snapshot is `contracts/v2-current.yaml`. `contracts/pin.json`
pins backend tag `v0.15.0` (SHA `1cde4e9c6dedac355b43b864ea9db2aa8893f398`), SHA256
`ea8ca973c3a7f366d36b46f634d6da8219c1126a463a40de891bdc8e9d7f4764`: the snapshot is
the tag's `contracts/openapi/archive/v2-current.yaml`, byte for byte, and the models
are generated from it. No live backend fetch is part of generation or CI.

`scripts/generate_models.py` selects the facade schemas plus their transitive
references and runs locked `datamodel-code-generator==0.35.0` for Pydantic v2,
snake_case fields with wire aliases, Python 3.10, strict nullable handling,
Annotated field constraints and no timestamp. Generation converts OpenAPI 3.0
nullable fields to JSON Schema unions and restores required nullable fields from
each component's `required` list via an AST transformation (the generator
otherwise supplies default None). Locked ruff with the repository config formats
the result.
Never edit `src/airbeld/_generated.py` by hand.

```bash
uv run --frozen --offline --all-extras --all-groups python scripts/generate_models.py
just contract-check
# exact contract-check command:
uv run --frozen --offline --all-extras --all-groups python scripts/generate_models.py --check
```

The check fails on either snapshot checksum drift or a byte difference between
regenerated and committed models. Intentional updates require a new backend pin,
the snapshot, regeneration and facade-boundary tests.

## Routes consumed

All routes append to an origin's `/api/v2/`; every call uses a bearer token.

| Facade | Method / relative path |
|---|---|
| list_devices | GET `devices/` (flat array, no pagination/ETag) |
| device | GET `devices/{uid}/` (freshness on detail, not a readings request) |
| latest_readings | POST `readings/batch/`, `{deviceUids: [...], period: "latest"}`, cap 50 |
| scores | POST `scores/batch/`, `{uids: [...]}`, cap 50 unique |
| device_status | GET `devices/status/` (whole estate) |
| preferences | GET `user-preferences/` (one object) |
| resolve_legacy_device_ids | POST `integrations/legacy-device-ids/resolve` (NO trailing slash), `{ids: [...]}`, cap 200 |
| link_google | POST `integrations/google/link/`, empty object |
| alexa_grant | POST `integrations/alexa/grant/`, `{grantCode, region}` |
| unlink | POST `integrations/google/unlink/`, empty object, 204 |
| voice_device_states | POST `integrations/voice/device-states/`, `{uids: [...], legacyIds: [...]}` (both always lists), 1–50 unique in total, one request |

Design B defines no Alexa lifecycle ingress. `unlink()` is Google-only because
that is the only user unlink operation in the pinned schema. Do not invent an
Alexa route or silently deduplicate successful grants.

Readings return window metadata and per-device results; the facade returns the
latest per-device entries. Scores return `asOf` and per-device results; entries
retain measured timestamps and freshness. Partial `forbidden` entries remain
visible. Missing IAQ stays null; comfort has no band. No client recomputation of
the server's IAQ band occurs.

The archive's `LegacyDeviceId` fields are readOnly, not required, so generation
correctly produces optional `id` and `uid`. `ResolvedDeviceId` is a response-only
subclass requiring a positive integer and nonempty uid. Both facade resolvers
validate against it; malformed pairs raise `ContractError`, never a nullable
identity handed to a consumer.
