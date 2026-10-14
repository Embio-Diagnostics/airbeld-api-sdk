#!/usr/bin/env python3
"""Smoke-test an installed wheel: it imports, comes from site-packages, and reports one version.

Run it against the built wheel, never against the source tree:

    uv run --isolated --no-project --with dist/*.whl python scripts/smoke_import.py
"""

import importlib.metadata as metadata

import airbeld
from airbeld.version import get_user_agent

installed = metadata.version("airbeld-api-sdk")
assert airbeld.__version__ == installed, (airbeld.__version__, installed)
assert get_user_agent() == f"airbeld-api-sdk/{installed}", get_user_agent()
assert "site-packages" in airbeld.__file__, f"imported from the source tree: {airbeld.__file__}"
print(f"airbeld-api-sdk {installed} imports from {airbeld.__file__}")
