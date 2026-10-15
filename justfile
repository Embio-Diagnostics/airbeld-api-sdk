# Local gate for airbeld-api-sdk. `just ci` runs the same checks as .github/workflows/ci.yml.
set shell := ["bash", "-euo", "pipefail", "-c"]

# Every recipe runs the project's tools from the locked environment, dev extra and groups
# included, so `just ci` works in a clean environment without a separate `just sync`.
run := "uv run --frozen --all-extras --all-groups"

default: ci

# Everything CI runs, in CI's order.
ci: lint typecheck contract-check test defects actionlint smoke

# Install the locked dependencies (runtime, extras and dev groups).
sync:
    uv sync --frozen --all-extras --all-groups

lint:
    {{run}} ruff check .
    {{run}} ruff format --check .

typecheck:
    {{run}} mypy src

contract-check:
    uv run --frozen --offline --all-extras --all-groups python scripts/generate_models.py --check

test:
    {{run}} pytest -q

# The defect manifest, with every `unfixed` entry re-run to prove it still reproduces.
defects:
    {{run}} python scripts/check_defects.py --verify-unfixed

actionlint:
    {{run}} actionlint

# Build the sdist and wheel, then import the WHEEL (not the source tree) in a clean environment.
smoke:
    #!/usr/bin/env bash
    set -euo pipefail
    out="$(mktemp -d)"
    trap 'rm -rf "$out"' EXIT
    uv build --out-dir "$out"
    uv run --isolated --no-project --with "$out"/*.whl python scripts/smoke_import.py
