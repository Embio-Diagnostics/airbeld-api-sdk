# Home Assistant authentication boundary

SDK 1.0 takes a ready bearer token. The Home Assistant integration owns OAuth,
secure token storage and refresh; it supplies the token to `AirbeldClient` and
calls `set_token()` after refreshing. The SDK does not acquire credentials or
refresh tokens. Standalone callers also acquire tokens outside the SDK.

The `async_login` helper and v1 token route were removed in 1.0. Existing v1
integrations must stay on the published 0.x line until migrated. See the
[README](../README.md) for the v2 facade and injectable async transport.
