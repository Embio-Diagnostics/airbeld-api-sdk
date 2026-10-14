"""The defect-manifest checker rejects a manifest that does not match its tests."""

import importlib.util
import sys
import textwrap
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location(
    "check_defects", ROOT / "scripts" / "check_defects.py"
)
assert _spec is not None and _spec.loader is not None
check_defects = importlib.util.module_from_spec(_spec)
sys.modules["check_defects"] = check_defects  # @dataclass looks its module up here
_spec.loader.exec_module(check_defects)

XFAIL = "@pytest.mark.xfail(strict=True, raises=AssertionError)"


def _tree(tmp_path: Path, decorator: str = "", body: str = "assert False") -> None:
    (tmp_path / "tests").mkdir(parents=True)
    (tmp_path / "tests" / "test_x.py").write_text(
        f"import pytest\n\n{decorator}\ndef test_a():\n    {body}\n"
    )


def _entries(*rows: tuple[str, str, str | None]):
    return [check_defects.Entry(i, 1, state, test) for i, state, test in rows]


def _check(tmp_path: Path, *rows, expected=frozenset({"S1"})):
    return check_defects.check_manifest(_entries(*rows), tmp_path, expected).errors


NODE = "tests/test_x.py::test_a"


def test_unfixed_with_strict_assertion_xfail_is_accepted(tmp_path):
    _tree(tmp_path, XFAIL)

    assert _check(tmp_path, ("S1", "unfixed", NODE)) == []


@pytest.mark.parametrize(
    "decorator",
    [
        "",
        "@pytest.mark.xfail(raises=AssertionError)",
        "@pytest.mark.xfail(strict=True)",
        "@pytest.mark.xfail(strict=True, raises=ValueError)",
    ],
)
def test_unfixed_needs_a_strict_assertion_xfail(tmp_path, decorator):
    _tree(tmp_path, decorator)

    errors = _check(tmp_path, ("S1", "unfixed", NODE))

    assert len(errors) == 1 and errors[0].startswith("S1: unfixed but")


@pytest.mark.parametrize("state", ["fixed", "invariant"])
def test_fixed_test_must_not_carry_xfail_or_skip(tmp_path, state):
    _tree(tmp_path, XFAIL)
    assert "mark.xfail" in _check(tmp_path, ("S1", state, NODE))[0]

    _tree(tmp_path / "b", "@pytest.mark.skip")
    assert "mark.skip" in _check(tmp_path / "b", ("S1", state, NODE))[0]


def test_fixed_test_without_markers_is_accepted(tmp_path):
    _tree(tmp_path, "", "assert True")

    assert _check(tmp_path, ("S1", "fixed", NODE)) == []


def test_missing_and_unknown_ids_are_rejected(tmp_path):
    _tree(tmp_path, "", "assert True")

    errors = _check(tmp_path, ("S9", "fixed", NODE), expected=frozenset({"S1"}))

    assert "S9: unknown id (this repo owns ['S1'])" in errors
    assert "S1: expected id is missing from the manifest" in errors


def test_unknown_state_duplicate_id_and_missing_test_are_rejected(tmp_path):
    _tree(tmp_path, "", "assert True")

    assert "unknown state" in _check(tmp_path, ("S1", "broken", NODE))[0]
    assert "duplicate id" in _check(tmp_path, ("S1", "fixed", NODE), ("S1", "fixed", NODE))[0]
    assert "not found" in _check(tmp_path, ("S1", "fixed", "tests/test_x.py::test_zzz"))[0]
    assert "does not exist" in _check(tmp_path, ("S1", "fixed", "tests/nope.py::test_a"))[0]
    assert "needs a 'test'" in _check(tmp_path, ("S1", "fixed", None))[0]


def test_external_entries_name_no_test(tmp_path):
    assert _check(tmp_path, ("S1", "external", None)) == []
    assert "must not name a test" in _check(tmp_path, ("S1", "external", NODE))[0]


def test_class_scoped_tests_and_class_marks_are_resolved(tmp_path):
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_x.py").write_text(
        textwrap.dedent(
            f"""
            import pytest

            {XFAIL}
            class TestGroup:
                def test_a(self):
                    assert False
            """
        )
    )

    assert _check(tmp_path, ("S1", "unfixed", "tests/test_x.py::TestGroup::test_a")) == []


def test_verify_unfixed_demands_an_assertion_error(tmp_path):
    for body, fragment in [
        ("assert True", "the test passes"),
        ("raise ValueError('boom')", "failed with ValueError, not AssertionError"),
    ]:
        sub = tmp_path / fragment[:4].strip()
        sub.mkdir()
        _tree(sub, XFAIL, body)
        sys.modules.pop("test_x", None)  # same basename in each tmp tree
        errors = check_defects.verify_unfixed(_entries(("S1", "unfixed", NODE)), sub).errors

        assert len(errors) == 1 and fragment in errors[0]


def test_real_manifest_passes_its_own_checks():
    entries, report = check_defects.load_manifest(ROOT / "tests" / "defects.yaml")

    assert report.errors == []
    assert check_defects.check_manifest(entries, ROOT).errors == []
