"""The publish pipeline's destination rules and the shape of the workflow that enforces them.

Destination logic lives in scripts/route_tag.py; the workflow only asks it. These tests pin
both the rules and the places the workflow could bypass them (spec: task 10, "There is no
other path to PyPI").
"""

import importlib.util
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent


def _load_script(name: str):
    spec = importlib.util.spec_from_file_location(name, ROOT / "scripts" / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


route_tag = _load_script("route_tag")


@pytest.mark.parametrize(
    ("event", "ref_type", "ref_name", "expected"),
    [
        ("push", "tag", "v1.0.0rc1", "testpypi"),
        ("push", "tag", "v1.0.0-rc.2", "testpypi"),
        ("push", "tag", "v1.0.0.dev3", "testpypi"),
        ("push", "tag", "v2.1.0.dev0", "testpypi"),
        ("push", "tag", "v1.0.0", "pypi"),
        ("push", "tag", "v0.4.10", "pypi"),
        # fail closed: shapes that are neither a pre-release nor a plain final tag
        ("push", "tag", "v1.0", "none"),
        ("push", "tag", "v1.0.0.post1", "none"),
        ("push", "tag", "v1.0.0b1", "none"),
        ("push", "tag", "1.0.0", "none"),
        ("push", "tag", "release-1", "none"),
        ("push", "tag", "v1.0.0 ", "none"),
        ("push", "branch", "main", "none"),
        ("push", "branch", "v1.0.0", "none"),
        ("pull_request", "branch", "main", "none"),
        # a manual run is TestPyPI-only whatever ref it runs on
        ("workflow_dispatch", "branch", "smart-home-v2", "testpypi"),
        ("workflow_dispatch", "tag", "v1.0.0", "testpypi"),
    ],
)
def test_route_destination(event, ref_type, ref_name, expected):
    assert route_tag.route(event, ref_type, ref_name) == expected


def test_a_prerelease_tag_is_never_routed_to_pypi():
    for tag in ("v1.0.0rc1", "v1.0.0.dev1", "v10.20.30rc99", "v1.0.0-rc.1"):
        assert route_tag.route("push", "tag", tag) != "pypi"


def test_tag_must_equal_v_plus_package_version():
    assert route_tag.tag_matches_version("v1.0.0rc1", "1.0.0rc1")
    assert not route_tag.tag_matches_version("v1.0.0", "1.0.0rc1")
    assert not route_tag.tag_matches_version("1.0.0", "1.0.0")


def test_cli_exit_codes(tmp_path, capsys):
    version_file = tmp_path / "version.py"
    version_file.write_text('__version__ = "1.0.0rc1"\n')
    base = ["--version-file", str(version_file)]

    assert (
        route_tag.main(["--event", "push", "--ref-type", "tag", "--ref-name", "v1.0.0rc1", *base])
        == 0
    )
    assert capsys.readouterr().out.strip() == "testpypi"
    # tag does not match the version file
    assert (
        route_tag.main(["--event", "push", "--ref-type", "tag", "--ref-name", "v1.0.1", *base]) == 2
    )
    # no destination
    assert (
        route_tag.main(["--event", "push", "--ref-type", "branch", "--ref-name", "main", *base])
        == 1
    )
    # a manual run does not need a matching tag
    assert (
        route_tag.main(
            ["--event", "workflow_dispatch", "--ref-type", "branch", "--ref-name", "x", *base]
        )
        == 0
    )


def test_package_version_reads_the_single_source():
    from airbeld.version import __version__

    assert route_tag.package_version() == __version__


# --- the workflow file -----------------------------------------------------------------


def _publish_workflow():
    return yaml.safe_load((ROOT / ".github" / "workflows" / "publish.yml").read_text())


def _publish_steps(job):
    return [
        s
        for s in job.get("steps", [])
        if str(s.get("uses", "")).startswith("pypa/gh-action-pypi-publish")
    ]


def test_workflow_triggers_are_tags_and_manual_dispatch_only():
    triggers = _publish_workflow()[True]  # PyYAML reads the bare key `on` as True

    assert set(triggers) == {"push", "workflow_dispatch"}
    assert triggers["push"] == {"tags": ["v*"]}


def test_only_two_jobs_publish_and_each_is_gated_by_the_router():
    jobs = _publish_workflow()["jobs"]
    publishing = {name for name, job in jobs.items() if _publish_steps(job)}

    assert publishing == {"publish-testpypi", "publish-pypi"}
    assert jobs["publish-testpypi"]["if"] == "needs.route.outputs.destination == 'testpypi'"
    assert jobs["publish-pypi"]["if"] == "needs.route.outputs.destination == 'pypi'"
    for name in publishing:
        assert "route" in jobs[name]["needs"]
        assert "build" in jobs[name]["needs"]


def test_testpypi_job_targets_testpypi_and_pypi_job_has_the_approval_environment():
    jobs = _publish_workflow()["jobs"]
    (testpypi_step,) = _publish_steps(jobs["publish-testpypi"])
    (pypi_step,) = _publish_steps(jobs["publish-pypi"])

    assert testpypi_step["with"]["repository-url"] == "https://test.pypi.org/legacy/"
    assert jobs["publish-testpypi"]["environment"] == "testpypi"
    # the PyPI job names no repository-url (the action's default is PyPI) and needs approval
    assert "repository-url" not in pypi_step["with"]
    assert jobs["publish-pypi"]["environment"] == "pypi"


def test_nothing_else_can_publish_or_hold_the_oidc_token():
    workflow = _publish_workflow()
    text = (ROOT / ".github" / "workflows" / "publish.yml").read_text()

    assert workflow["permissions"] == {"contents": "read"}
    holders = {n for n, j in workflow["jobs"].items() if "id-token" in j.get("permissions", {})}
    assert holders == {"publish-testpypi", "publish-pypi"}
    assert "twine" not in text and "PYPI_API_TOKEN" not in text and "password:" not in text


def test_pypi_job_waits_for_the_candidate_pre_release():
    jobs = _publish_workflow()["jobs"]

    assert "candidate" in jobs["publish-pypi"]["needs"]
    assert jobs["candidate"]["if"] == "github.event_name == 'push'"
    assert jobs["candidate"]["permissions"] == {"contents": "write"}
    release_run = next(
        s["run"] for s in jobs["candidate"]["steps"] if "gh release create" in s.get("run", "")
    )
    assert "--prerelease" in release_run
