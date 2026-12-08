# SPDX-FileCopyrightText: 2026 WSHAPER <42714629+WSHAPER@users.noreply.github.com>
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pre-rename generation task type id, served for old clients.

``marp_slides:slide_deck_generation`` was the id before the platform
rename; clients that persist it (a task saved in the Assistant, a
scheduled job, an API client) find no provider on a current
SlidePrepper unless the old id is registered again. The alias is a
second registration of the same service under the same contract:
identical shapes, defaults and runtime, identical results, claimed by
the same poll and processed by the same generation pipeline. The
re-render task type stays on its own id.
"""

from __future__ import annotations

from dataclasses import replace
from types import SimpleNamespace

import pytest

from marp_slides import task_definition, task_worker
from marp_slides.settings import (
    LEGACY_PROVIDER_ID,
    LEGACY_TASK_TYPE_ID,
    PROVIDER_ID,
    RE_RENDER_PROVIDER_ID,
    RE_RENDER_TASK_TYPE_ID,
    TASK_TYPE_ID,
    Settings,
)
from tests.test_task_plumbing import (  # noqa: F401 - autouse fixtures, applied by import
    TASK,
    deck_scheduler,
    fake_draft_store,
    make_fake_nc,
    no_real_build,
)

SUCCESS_OUTPUT = {"slide_decks": [42], "slide_deck_source": 43}


@pytest.fixture()
def settings() -> Settings:
    return Settings()


def test_legacy_task_type_is_the_pre_rename_id_with_the_current_contract() -> None:
    assert LEGACY_TASK_TYPE_ID == "marp_slides:slide_deck_generation"
    current = task_definition.TASK_TYPE
    legacy = task_definition.LEGACY_TASK_TYPE
    assert current.id == TASK_TYPE_ID
    assert legacy.id == LEGACY_TASK_TYPE_ID
    assert legacy.id != current.id
    # the name is the one marked field: task type listings show it
    assert legacy.name == f"{current.name} (legacy id)"
    # every field except the id and the marked name matches the current type
    assert replace(legacy, id=TASK_TYPE_ID, name=current.name) == current


def test_legacy_provider_serves_the_legacy_id_with_the_current_contract() -> None:
    assert LEGACY_PROVIDER_ID != PROVIDER_ID
    current = task_definition.PROVIDER
    legacy = task_definition.LEGACY_PROVIDER
    assert legacy.id == LEGACY_PROVIDER_ID
    assert legacy.task_type == LEGACY_TASK_TYPE_ID
    # every field except the two ids matches the current provider
    assert replace(legacy, id=PROVIDER_ID, task_type=TASK_TYPE_ID) == current


def test_enabled_handler_registers_the_alias_and_removes_it_on_disable() -> None:
    """Enablement registers the legacy pair alongside the current pair
    (identical contract, only the ids differ); disablement unregisters
    the legacy provider with the others, so a disabled app stops
    offering the legacy id."""
    from marp_slides.controller import enabled_handler
    from marp_slides.task_worker import THREAD_STOP_EVENT

    class _FakeTaskProcessing:
        def __init__(self) -> None:
            self.registered: list[tuple[object, object]] = []
            self.unregistered: list[str] = []

        def register(self, provider, task_type):
            self.registered.append((provider, task_type))

        def unregister(self, provider_id):
            self.unregistered.append(provider_id)

    class _FakeSettingsUI:
        def __init__(self) -> None:
            self.forms: list[object] = []

        def register_form(self, form):
            self.forms.append(form)

    task_processing = _FakeTaskProcessing()
    nc = SimpleNamespace(
        providers=SimpleNamespace(task_processing=task_processing),
        ui=SimpleNamespace(settings=_FakeSettingsUI()),
    )
    try:
        assert enabled_handler(True, nc) == ""
        assert [(p.id, t.id) for p, t in task_processing.registered] == [
            (PROVIDER_ID, TASK_TYPE_ID),
            (LEGACY_PROVIDER_ID, LEGACY_TASK_TYPE_ID),
            (RE_RENDER_PROVIDER_ID, RE_RENDER_TASK_TYPE_ID),
        ]
        assert enabled_handler(False, nc) == ""
        assert task_processing.unregistered == [
            PROVIDER_ID,
            LEGACY_PROVIDER_ID,
            RE_RENDER_PROVIDER_ID,
        ]
    finally:
        THREAD_STOP_EVENT.clear()


def test_worker_polls_for_both_generation_ids(monkeypatch, settings) -> None:
    """The poll asks for BOTH generation ids through BOTH provider ids:
    the server only returns a task type whose preferred provider is in
    the poll's provider list, so a legacy-id task is claimable only when
    the legacy ids ride the poll."""
    nc, api = make_fake_nc()
    polled: list[tuple[list[str], list[str]]] = []

    def fake_next_task(providers, types):
        polled.append((list(providers), list(types)))
        task_worker.THREAD_STOP_EVENT.set()
        return {}

    api.next_task = fake_next_task
    monkeypatch.setattr(task_worker, "NextcloudApp", lambda: nc)
    monkeypatch.setattr(task_worker, "_wait_for_tasks", lambda interval: None)
    task_worker.APP_ENABLED.set()
    try:
        task_worker.task_worker_loop(settings)
    finally:
        task_worker.THREAD_STOP_EVENT.clear()
        task_worker.APP_ENABLED.clear()
    assert polled == [
        (
            [PROVIDER_ID, LEGACY_PROVIDER_ID, RE_RENDER_PROVIDER_ID],
            [TASK_TYPE_ID, LEGACY_TASK_TYPE_ID, RE_RENDER_TASK_TYPE_ID],
        )
    ]


def test_both_generation_ids_report_identical_results(monkeypatch, settings) -> None:
    """A task scheduled with the legacy id runs the generation pipeline
    (the dispatch routes every non-re-render type there) and reports
    exactly what the current id reports for the same input."""

    def run(task_type_id: str):
        fake, calls = deck_scheduler()
        monkeypatch.setattr(task_worker, "schedule_and_wait", fake)
        nc, api = make_fake_nc()
        task_worker.process_task(nc, dict(TASK, type=task_type_id), settings)
        return api, calls

    (current, current_calls) = run(TASK_TYPE_ID)
    (legacy, legacy_calls) = run(LEGACY_TASK_TYPE_ID)
    # both ids ran the full authoring pipeline: outline plus 3 slides
    assert len(current_calls) == len(legacy_calls) == 1 + 3
    assert current.results == legacy.results
    assert current.results[0]["output"] == SUCCESS_OUTPUT
    assert [(t, f[0]) for t, f in current.uploads] == [
        (5, "Quarterly-Review.pptx"),
        (5, "Quarterly-Review.md"),
    ]
    assert [(t, f[0]) for t, f in legacy.uploads] == [
        (5, "Quarterly-Review.pptx"),
        (5, "Quarterly-Review.md"),
    ]


def test_re_render_id_stays_on_its_own_pipeline(settings) -> None:
    """The alias widens only the generation ids: a re-render-typed task
    fails the re-render source gate, not the generation prompt gate."""
    nc, api = make_fake_nc()
    task_worker.process_task(
        nc, {"id": 9, "type": RE_RENDER_TASK_TYPE_ID, "input": {}}, settings
    )
    (result,) = api.results
    assert result["output"] is None
    assert "'deck_source_file'" in result["user_facing_error_message"]
