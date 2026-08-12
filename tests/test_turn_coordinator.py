from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import main
from src.local_framer.models import NodeTree
from src.local_framer.protocol import CommandError
from src.local_framer.store import Store


def _store() -> Store:
    return Store(NodeTree.model_validate({
        "root": {
            "id": "root",
            "type": "Frame",
            "name": "Project",
            "children": [
                {
                    "id": "selected-copy",
                    "type": "Text",
                    "name": "Copy",
                    "content": "Before",
                },
            ],
        },
    }))


class _WS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send_text(self, value: str) -> None:
        self.sent.append(json.loads(value))


def test_structural_agent_write_requires_an_approved_plan() -> None:
    store = _store()
    coordinator = main._turn_coordinator(store)
    coordinator.begin(store)
    token = main._active_coordinator.set(coordinator)
    try:
        with pytest.raises(CommandError, match="design.plan") as exc:
            asyncio.run(main._execute_command(store, "node.create", {
                "type": "Frame",
                "nodeId": "bypass",
            }))
        assert exc.value.code == -32020
        assert store.get("bypass") is None

        coordinator.plan_approved = True
        asyncio.run(main._execute_command(store, "node.create", {
            "type": "Frame",
            "nodeId": "approved",
        }))

        assert store.get("approved") is not None
        assert coordinator.journal is not None
        assert coordinator.journal["operations"][0]["method"] == "node.create"
        assert coordinator.expected_version == store.version
    finally:
        main._active_coordinator.reset(token)
        coordinator.finish()


def test_selected_cosmetic_update_is_the_only_plan_free_visual_write() -> None:
    store = _store()
    asyncio.run(main._execute_command(store, "selection.set", {"nodeIds": ["selected-copy"]}))
    coordinator = main._turn_coordinator(store)
    coordinator.begin(store)
    token = main._active_coordinator.set(coordinator)
    try:
        asyncio.run(main._execute_command(store, "node.update", {
            "nodeId": "selected-copy",
            "props": {"content": "After", "style.text.color": "#123456"},
        }))
        assert store.get("selected-copy").content == "After"

        with pytest.raises(CommandError, match="design.plan"):
            asyncio.run(main._execute_command(store, "node.update", {
                "nodeId": "selected-copy",
                "props": {"frame.width": 800},
            }))
    finally:
        main._active_coordinator.reset(token)
        coordinator.finish()


def test_external_write_cannot_cross_an_active_agent_turn() -> None:
    store = _store()
    coordinator = main._turn_coordinator(store)
    coordinator.begin(store)
    try:
        with pytest.raises(CommandError, match="正在修改画布") as exc:
            asyncio.run(main._execute_command(store, "node.delete", {
                "nodeId": "selected-copy",
            }))
        assert exc.value.code == -32022
        assert store.get("selected-copy") is not None
    finally:
        coordinator.finish()


def test_turn_journal_survives_failure_with_rollback_result(monkeypatch) -> None:
    store = _store()
    baseline = store.snapshot()["root"]

    async def write_then_fail(current_store, _ws, _text, _images=None):
        coordinator = main._active_coordinator.get()
        assert coordinator is not None
        coordinator.plan_approved = True
        await main._execute_command(current_store, "node.create", {
            "type": "Frame",
            "nodeId": "partial",
        })
        raise RuntimeError("provider failed")

    monkeypatch.setattr(main, "_run_agent_turn_inner", write_then_fail)
    ws = _WS()
    asyncio.run(main.run_agent_turn(store, ws, "build"))

    assert store.snapshot()["root"] == baseline
    journal = main._turn_coordinator(store).last_journal
    assert journal is not None
    assert journal["operations"][0]["method"] == "node.create"
    assert journal["rollbackVersion"] == store.version
    assert journal["state"] == "rolled_back"
    assert any(event["event"] == "agent.error" for event in ws.sent)
