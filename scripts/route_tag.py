#!/usr/bin/env python3
"""Decide where a publish run may send the package: ``testpypi``, ``pypi`` or ``none``.

The publish workflow asks this script and nothing else, so the destination rules live in
one tested place (tests/test_route_tag.py):

* ``workflow_dispatch``                      -> testpypi, whatever ref it runs on.
* a tag matching ``v*rc*`` or ``v*.dev*``    -> testpypi only (checked first, so a
  pre-release can never be mistaken for a final tag).
* a tag matching ``vX.Y.Z`` exactly          -> pypi (the workflow gates it behind the
  ``pypi`` approval environment).
* anything else (branch push, odd tag)       -> none; the run fails closed.

For a tag push the tag must also equal ``v`` + the package version in
``src/airbeld/version.py``; a mismatch exits 2.
"""

from __future__ import annotations

import argparse
import fnmatch
import re
import sys
from pathlib import Path

TESTPYPI = "testpypi"
PYPI = "pypi"
NONE = "none"

PRERELEASE_GLOBS = ("v*rc*", "v*.dev*")
FINAL_TAG = re.compile(r"v\d+\.\d+\.\d+")
VERSION_LINE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)
VERSION_FILE = Path(__file__).resolve().parent.parent / "src" / "airbeld" / "version.py"


def route(event_name: str, ref_type: str, ref_name: str) -> str:
    """Return the destination for a workflow run."""
    if event_name == "workflow_dispatch":
        return TESTPYPI
    if event_name != "push" or ref_type != "tag":
        return NONE
    if any(fnmatch.fnmatchcase(ref_name, glob) for glob in PRERELEASE_GLOBS):
        return TESTPYPI
    if FINAL_TAG.fullmatch(ref_name):
        return PYPI
    return NONE


def package_version(version_file: Path = VERSION_FILE) -> str:
    """Read ``__version__`` from the single version source."""
    match = VERSION_LINE.search(version_file.read_text(encoding="utf-8"))
    if match is None:
        raise ValueError(f"no __version__ assignment in {version_file}")
    return match.group(1)


def tag_matches_version(ref_name: str, version: str) -> bool:
    """A release tag is ``v`` + the package version, character for character."""
    return ref_name == f"v{version}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--event", required=True, help="github.event_name")
    parser.add_argument("--ref-type", required=True, help="github.ref_type (branch or tag)")
    parser.add_argument("--ref-name", required=True, help="github.ref_name")
    parser.add_argument("--version-file", type=Path, default=VERSION_FILE)
    args = parser.parse_args(argv)

    destination = route(args.event, args.ref_type, args.ref_name)
    if destination == NONE:
        print(
            f"no publish destination for {args.event} on {args.ref_type} {args.ref_name!r}",
            file=sys.stderr,
        )
        return 1
    if args.event == "push":
        version = package_version(args.version_file)
        if not tag_matches_version(args.ref_name, version):
            print(
                f"tag {args.ref_name!r} does not match package version {version!r}",
                file=sys.stderr,
            )
            return 2
    print(destination)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
