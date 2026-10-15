# Developer Guide

## Local Environment Setup

### Requirements
- Python 3.10 or higher
- Recommended: `uv` for fast dependency management
- Alternative: `pip` with virtual environments

### Installation

**Using uv (recommended):**
```bash
uv sync --all-extras --all-groups
```

**Using pip:**
```bash
python -m venv .venv
source .venv/bin/activate  # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
```

## Development Tools

### Quality Gates
`just ci` runs everything CI runs (lint, format check, mypy strict, pytest, the defect
manifest, actionlint, and a build + wheel smoke import). The individual checks:

It also runs `just contract-check`: the offline checksum and generated-model
comparison documented in `docs/api-contract.md`. The generator is a locked dev
dependency; generation is not part of runtime installation.

All changes must pass these checks before committing:

```bash
# Lint check
uv run ruff check .

# Format check
uv run ruff format --check .

# Type check
uv run mypy src

# Run tests
uv run pytest -q
```

**Or with pip:**
```bash
ruff check .
ruff format --check .
mypy src
pytest -q
```

### Running Tests
```bash
# Run all tests
uv run pytest

# Run with coverage
uv run pytest --cov=airbeld --cov-report=html

# Run specific test file
uv run pytest tests/test_client.py

# Run with verbose output
uv run pytest -v
```

### Building the Package
```bash
# Build distribution files
uv build

# Import the built wheel (not the source tree) in a clean environment
just smoke
```

### Known Defects

`tests/defects.yaml` lists the known defects (`S1`, `S2`) and how each is pinned.
`uv run python scripts/check_defects.py --verify-unfixed` checks that every entry matches
its test: an `unfixed` defect has a strict `xfail(raises=AssertionError)` test that still
reproduces it; the change that fixes it flips the entry to `fixed` and removes the marker.

## API Contract

The vendored `docs/contracts/v2-current.yaml` and `pin.json` are the contract
input. `docs/api-contract.md` explains the facade's routes and generation.
Never hand-edit `_generated.py`; run the locked generator and the drift gate.

## Public API Stability

- **Breaking changes require major version bumps**
- Before introducing breaking changes:
  1. Open an issue for discussion
  2. Add migration notes
  3. Update `README.md` with usage changes
  4. Add entry to `CHANGELOG.md`

## Documentation

- **README.md**: User-facing documentation with examples
- **docs/api-contract.md**: Technical API specification
- **docs/home-assistant-auth.md**: Home Assistant integration details
- **CHANGELOG.md**: Version history and changes

Keep examples minimal, runnable, and well-tested.

## Git Workflow

### Branch Naming
- Features: `feat/description`
- Bug fixes: `fix/description`
- Chores: `chore/description`

### Commit Messages
Follow [Conventional Commits](https://www.conventionalcommits.org/):

```
feat: add support for hourly aggregation
fix: handle missing Retry-After header correctly
chore: update dependencies
docs: improve authentication examples
test: add coverage for rate limiting
```

### Pull Requests
- Keep PRs small and focused
- Include test coverage for new features
- Ensure all quality gates pass
- Provide clear description of changes
- Link related issues

## Environment Variables

For local development and testing:

```bash
# Create .env file (never commit this!)
cp .env.example .env

# Edit with your test credentials
AIRBELD_API_BASE=https://api.airbeld.com
AIRBELD_API_TOKEN=your-jwt-token
```

**Never commit secrets to version control.**

## Testing Strategy

- Use `pytest` for all tests
- Mock HTTP requests with `unittest.mock` or `respx`
- No live API requests in tests
- Cover both success and error cases
- Test edge cases (empty responses, missing fields, etc.)

Example test structure:
```python
@pytest.mark.asyncio
async def test_feature_name():
    """Test description."""
    # Arrange: Set up mocks and test data
    # Act: Call the function
    # Assert: Verify the results
```

## Release Process

**1.0 candidate hold:** no publish action is authorized during this packet. The
orchestrator runs the existing candidate job after merge and verifies a
hash-pinned wheel install. The final `v1.0.0` wheel stays on a GitHub pre-release
until coordinated task 35 approves uploading that exact file to PyPI. Do not
approve the PyPI environment before then. v1 consumers stay on the 0.x line.

Releases go out from a tag through `.github/workflows/publish.yml` (OIDC trusted publishing).
Nobody uploads from a laptop; there is no `twine upload` step and no API token.

1. Set the version in `src/airbeld/version.py` (`__version__`). It is the **only** version
   source: hatch reads it for the package metadata, and the User-Agent and
   `airbeld.__version__` use the same value. Do not add a version to `pyproject.toml`.
2. Update `CHANGELOG.md`.
3. Run `just ci` locally (see below).
4. Commit, then tag `v` + the exact version and push the tag. The tag must equal
   `v<__version__>` or the route job fails.

Where a run may publish is decided by `scripts/route_tag.py` (unit-tested in
`tests/test_publish_pipeline.py`):

| Trigger | Destination |
|---|---|
| tag matching `v*rc*` or `v*.dev*` (e.g. `v1.0.0rc1`) | TestPyPI only |
| manual `workflow_dispatch` (any ref) | TestPyPI only |
| final tag `vX.Y.Z` | PyPI, only after manual approval of the `pypi` environment |
| anything else | nothing: the run fails |

Every tag push also runs the `candidate` job: it attaches the built wheel, sdist and a
`SHA256SUMS` file to a GitHub **pre-release** named after the tag. The publish jobs upload
those same built files (their sha256 is re-checked first); nothing is rebuilt.

One-time repository setup (owner): create the GitHub environments `testpypi` and `pypi`
(`pypi` with required reviewers, which is the manual approval), and register the trusted
publishers on TestPyPI and PyPI for workflow `publish.yml` and those environment names.
Without required reviewers on `pypi`, a final tag would publish unattended.

## Troubleshooting

### Common Issues

**Import errors after installation:**
```bash
# Reinstall in editable mode
pip install -e ".[dev]"
```

**Type checking failures:**
```bash
# Clear mypy cache
rm -rf .mypy_cache
mypy src
```

**Tests failing:**
```bash
# Clear pytest cache
rm -rf .pytest_cache
pytest -v
```
