# SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workflow lint: what can be checked without GitHub. Every workflow file
must parse as YAML, and the release workflow must keep its structural
contract (tag trigger, the two release guards, SBOM from the committed
lock). What this cannot cover — GitHub Actions semantics (action refs
resolve, runner shells, gh auth, the docker build, asset upload) — only
runs on GitHub's side; locally these tests pin the shape, not the
execution."""

from __future__ import annotations

from pathlib import Path

import yaml

WORKFLOWS = REPO_ROOT = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _load(name: str) -> dict:
    return yaml.safe_load((WORKFLOWS / name).read_text())


def _trigger(workflow: dict) -> dict:
    # PyYAML parses the bare key `on` as boolean True (YAML 1.1); GitHub's
    # parser reads it as the string "on".
    return workflow.get("on") or workflow.get(True) or {}


def test_every_workflow_parses_as_yaml() -> None:
    files = sorted(WORKFLOWS.glob("*.yml"))
    assert files, "no workflow files found"
    for path in files:
        assert isinstance(yaml.safe_load(path.read_text()), dict)


def test_release_triggers_on_version_tags_only() -> None:
    trigger = _trigger(_load("release.yml"))
    assert trigger.get("push") == {"tags": ["v*"]}, (
        "release must run on v* tag pushes only"
    )


def test_release_needs_write_permissions_to_create_the_release() -> None:
    assert _load("release.yml")["permissions"] == {"contents": "write"}


def test_release_keeps_both_guards_and_the_lock_sourced_sbom() -> None:
    text = (WORKFLOWS / "release.yml").read_text()
    assert "appinfo/info.xml" in text and "does not equal" in text, (
        "guard 1: tag must be verified against APP_VERSION in appinfo/info.xml"
    )
    assert "gh release view" in text, (
        "guard 2: no-re-tagging check against existing releases"
    )
    assert "requirements.lock" in text, (
        "the SBOM must be generated from the committed lock"
    )
    assert "cyclonedx-py==" in text, "cyclonedx-py must be installed at an exact pin"


def test_release_creates_a_draft_for_a_human_to_publish() -> None:
    """A release created with the workflow's GITHUB_TOKEN fires no `release`
    events (GitHub suppresses GITHUB_TOKEN-triggered runs), so the appstore
    workflow's `release: published` trigger only fires when a human
    publishes the draft — the draft is the mechanism that chains the two
    release paths, and the review point before the image is pushed."""
    text = (WORKFLOWS / "release.yml").read_text()
    assert "--draft" in text, (
        "gh release create must pass --draft or the appstore workflow never triggers"
    )


def test_ci_pip_audit_audits_the_hashed_lock() -> None:
    text = (WORKFLOWS / "ci.yml").read_text()
    assert "pip-audit -r requirements.lock --require-hashes" in text, (
        "the CVE audit must cover the full hashed closure the image installs"
    )


def test_appstore_publish_chains_on_the_published_release() -> None:
    """The appstore pipeline must react to the published GitHub release,
    never to the tag itself: release.yml owns the tag, builds the SBOM and
    creates the release; only its published result starts the appstore
    upload, so the two release paths chain instead of racing."""
    workflow = _load("appstore-build-publish.yml")
    assert _trigger(workflow) == {"release": {"types": ["published"]}}, (
        "appstore-build-publish must trigger on release: published only"
    )
    job = workflow["jobs"]["build_and_publish"]
    assert "github.repository_owner == 'nextcloud'" in job["if"], (
        "the organization template gate must stay: only the org publishes"
    )


def test_docker_publish_is_manual_dispatch_only() -> None:
    """Image publishing must stay a deliberate manual step: no tag push and
    no release event may ever start it on its own (README "Releases" pins
    the order: review the draft, dispatch the publish, then publish the
    release). It must also refuse to run off the release tag, so a dispatch
    from a branch can never ship untagged code under a released tag."""
    text = (WORKFLOWS / "publish-docker-cpu.yml").read_text()
    assert _trigger(_load("publish-docker-cpu.yml")) == {"workflow_dispatch": None}, (
        "publish-docker-cpu must be workflow_dispatch only"
    )
    assert "refs/tags/v${VERSION}" in text, (
        "the image tagged <image-tag> may only be pushed from that exact tag"
    )
