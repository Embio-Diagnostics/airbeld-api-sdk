#!/usr/bin/env python3
"""Check tests/defects.yaml against the tests it points at.

The manifest records every known defect of this repo and how it is pinned:

* ``unfixed``   the test exists and is ``@pytest.mark.xfail(strict=True, raises=AssertionError)``.
* ``fixed``     the test exists, carries no xfail/skip marker, and passes in the normal suite.
* ``invariant`` like ``fixed``: an always-passing preservation test.
* ``external``  verified by a named live gate; it has no ``test`` key.

Static checks (always): a missing or unknown id, a duplicate id, an unknown state, a test
that cannot be found, and a state that does not match the test's markers.

``--verify-unfixed`` additionally runs every ``unfixed`` test with ``--runxfail`` and
requires each one to fail with an ``AssertionError``: a test that errors for another reason,
or passes, is not a reproduction of the defect.

``--require-none-unfixed`` also fails while any entry is still ``unfixed``.

Run it from the repository root (it imports pytest and the package under test).
"""

from __future__ import annotations

import argparse
import ast
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

# The defect ids this repo owns (initiative index, "Defect matrix": the S* rows).
EXPECTED_IDS = frozenset({"S1", "S2"})
STATES = frozenset({"unfixed", "fixed", "invariant", "external"})
REQUIRED_KEYS = ("id", "owner_task", "state")
MANIFEST = Path("tests/defects.yaml")


@dataclass
class Entry:
    id: str
    owner_task: Any
    state: str
    test: str | None = None


@dataclass
class Report:
    errors: list[str] = field(default_factory=list)

    def add(self, message: str) -> None:
        self.errors.append(message)


def load_manifest(path: Path) -> tuple[list[Entry], Report]:
    """Parse the manifest; structural problems go in the report, not exceptions."""
    report = Report()
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    raw = data.get("defects") if isinstance(data, dict) else None
    if not isinstance(raw, list):
        report.add(f"{path}: expected a top-level 'defects:' list")
        return [], report
    entries: list[Entry] = []
    for index, item in enumerate(raw):
        if not isinstance(item, dict):
            report.add(f"entry #{index}: not a mapping")
            continue
        missing = [key for key in REQUIRED_KEYS if item.get(key) in (None, "")]
        if missing:
            report.add(f"entry #{index} ({item.get('id')}): missing {', '.join(missing)}")
            continue
        entries.append(
            Entry(
                id=str(item["id"]),
                owner_task=item["owner_task"],
                state=str(item["state"]),
                test=item.get("test"),
            )
        )
    return entries, report


def _marker_name(node: ast.expr) -> str:
    target = node.func if isinstance(node, ast.Call) else node
    return ast.unparse(target)


def _find_test(root: Path, node_id: str) -> tuple[ast.AST | None, list[ast.expr], str]:
    """Return (function node, decorators incl. enclosing classes + module pytestmark, problem)."""
    parts = node_id.split("::")
    if len(parts) < 2:
        return None, [], f"test {node_id!r} is not a pytest node id (path::name)"
    file_path = root / parts[0]
    if not file_path.is_file():
        return None, [], f"test file {parts[0]} does not exist"
    tree = ast.parse(file_path.read_text(encoding="utf-8"))
    decorators: list[ast.expr] = []
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "pytestmark" for t in stmt.targets
        ):
            marks = stmt.value
            decorators.extend(marks.elts if isinstance(marks, ast.List | ast.Tuple) else [marks])
    scope: list[ast.stmt] = tree.body
    found: ast.AST | None = None
    for position, name in enumerate(parts[1:], start=1):
        last = position == len(parts) - 1
        wanted = (ast.FunctionDef, ast.AsyncFunctionDef) if last else (ast.ClassDef,)
        found = next((s for s in scope if isinstance(s, wanted) and s.name == name), None)
        if found is None:
            return None, [], f"{name} not found in {parts[0]}"
        decorators.extend(found.decorator_list)  # type: ignore[attr-defined]
        if not last:
            scope = found.body  # type: ignore[attr-defined]
    return found, decorators, ""


def _xfail_problem(decorators: list[ast.expr]) -> str | None:
    """None when there is a strict xfail with raises=AssertionError; else what is wrong."""
    xfails = [d for d in decorators if _marker_name(d).endswith("mark.xfail")]
    if len(xfails) != 1:
        return f"expected exactly one pytest.mark.xfail, found {len(xfails)}"
    call = xfails[0]
    if not isinstance(call, ast.Call):
        return "xfail must be called with strict=True, raises=AssertionError"
    keywords = {kw.arg: kw.value for kw in call.keywords}
    strict = keywords.get("strict")
    if not (isinstance(strict, ast.Constant) and strict.value is True):
        return "xfail must set strict=True"
    raises = keywords.get("raises")
    if not (isinstance(raises, ast.Name) and raises.id == "AssertionError"):
        return "xfail must set raises=AssertionError"
    return None


def check_manifest(
    entries: list[Entry], root: Path, expected_ids: frozenset[str] = EXPECTED_IDS
) -> Report:
    """Static checks: ids, states, and each test's markers against its state."""
    report = Report()
    seen: set[str] = set()
    for entry in entries:
        if entry.id in seen:
            report.add(f"{entry.id}: duplicate id")
        seen.add(entry.id)
        if entry.state not in STATES:
            report.add(f"{entry.id}: unknown state {entry.state!r} (one of {sorted(STATES)})")
            continue
        if entry.state == "external":
            if entry.test:
                report.add(f"{entry.id}: an external entry must not name a test")
            continue
        if not entry.test:
            report.add(f"{entry.id}: state {entry.state} needs a 'test' node id")
            continue
        func, decorators, problem = _find_test(root, entry.test)
        if func is None:
            report.add(f"{entry.id}: {problem}")
            continue
        if entry.state == "unfixed":
            wrong = _xfail_problem(decorators)
            if wrong:
                report.add(f"{entry.id}: unfixed but {wrong}")
        else:
            blockers = [
                _marker_name(d)
                for d in decorators
                if _marker_name(d).endswith(("mark.xfail", "mark.skip", "mark.skipif"))
            ]
            if blockers:
                report.add(f"{entry.id}: {entry.state} but the test carries {blockers}")
    for missing in sorted(expected_ids - seen):
        report.add(f"{missing}: expected id is missing from the manifest")
    for unknown in sorted(seen - expected_ids):
        report.add(f"{unknown}: unknown id (this repo owns {sorted(expected_ids)})")
    return report


class _Recorder:
    """pytest plugin: remember how each test's call phase ended."""

    def __init__(self) -> None:
        self.outcomes: dict[str, tuple[str, type[BaseException] | None]] = {}

    def pytest_runtest_logreport(self, report: Any) -> None:
        if report.when == "call" or (report.when == "setup" and report.outcome != "passed"):
            self.outcomes.setdefault(report.nodeid, (report.outcome, None))

    def pytest_runtest_makereport(self, item: Any, call: Any) -> None:
        if call.excinfo is not None:
            self.outcomes[item.nodeid] = ("failed", call.excinfo.type)


def verify_unfixed(entries: list[Entry], root: Path) -> Report:
    """Run every unfixed test with --runxfail; each must fail with an AssertionError."""
    import pytest

    report = Report()
    unfixed = [e for e in entries if e.state == "unfixed" and e.test]
    if not unfixed:
        return report
    recorder = _Recorder()
    args = [
        "--runxfail",
        "--tb=no",
        "-q",
        "-p",
        "no:cacheprovider",
        "--rootdir",
        str(root),
        *[str(root / str(e.test)) for e in unfixed],
    ]
    code = pytest.main(args, plugins=[recorder])
    if code not in (0, 1):
        report.add(f"pytest could not run the unfixed tests (exit {int(code)})")
        return report
    for entry in unfixed:
        result = recorder.outcomes.get(str(entry.test))
        if result is None:
            report.add(f"{entry.id}: {entry.test} was not collected or did not run")
            continue
        outcome, exc_type = result
        if outcome == "passed":
            report.add(f"{entry.id}: marked unfixed but the test passes; flip it to fixed")
        elif exc_type is None or not issubclass(exc_type, AssertionError):
            name = exc_type.__name__ if exc_type else outcome
            report.add(f"{entry.id}: failed with {name}, not AssertionError")
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--manifest", type=Path, default=MANIFEST)
    parser.add_argument("--verify-unfixed", action="store_true")
    parser.add_argument("--require-none-unfixed", action="store_true")
    args = parser.parse_args(argv)

    root = Path.cwd()
    entries, report = load_manifest(args.manifest)
    if not report.errors:
        report.errors.extend(check_manifest(entries, root).errors)
    if args.require_none_unfixed:
        for entry in entries:
            if entry.state == "unfixed":
                report.add(f"{entry.id}: still unfixed")
    if args.verify_unfixed and not report.errors:
        report.errors.extend(verify_unfixed(entries, root).errors)

    for error in report.errors:
        print(f"defects: {error}", file=sys.stderr)
    if report.errors:
        return 1
    states = ", ".join(f"{e.id}={e.state}" for e in entries)
    print(f"defects: ok ({states})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
