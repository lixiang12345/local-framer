from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import main
from src.local_framer.models import Node, NodeTree
from src.local_framer.store import Store


def _store() -> Store:
    return Store(NodeTree.model_validate({
        "root": {"id": "page", "type": "Frame", "name": "Page"},
    }))


class _ControlWS:
    def __init__(self, incoming: list[dict] | None = None) -> None:
        self.incoming: asyncio.Queue[dict] = asyncio.Queue()
        for message in incoming or []:
            self.incoming.put_nowait(message)
        self.sent: list[dict] = []

    async def accept(self) -> None:
        return None

    async def receive_text(self) -> str:
        message = await self.incoming.get()
        if message.get("type") == "disconnect":
            raise RuntimeError("closed")
        return json.dumps(message)

    async def send_text(self, value: str) -> None:
        self.sent.append(json.loads(value))


def test_ws_cancel_interrupts_turn_rolls_back_and_releases_lock(monkeypatch) -> None:
    store = _store()
    started = asyncio.Event()

    async def partial_turn(current_store, _ws, _text, _images=None):
        current_store.apply(lambda tree: tree.root.children.append(
            Node(id="partial", type="Frame", name="Partial")
        ))
        started.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(main, "get_store", lambda: store)
    monkeypatch.setattr(main, "_run_agent_turn_inner", partial_turn)
    ws = _ControlWS([{"type": "prompt", "text": "build"}])

    async def scenario() -> None:
        socket_task = asyncio.create_task(main.ws_agent(ws))
        await asyncio.wait_for(started.wait(), timeout=1)
        await ws.incoming.put({"type": "turn.cancel", "turnId": "turn-1"})
        while not any(event.get("event") == "turn.cancelled" for event in ws.sent):
            await asyncio.sleep(0)
        await ws.incoming.put({"type": "disconnect"})
        await asyncio.wait_for(socket_task, timeout=1)

    asyncio.run(scenario())

    assert store.get("partial") is None
    assert main._turn_coordinator(store).busy is False
    turn = main._turn_coordinator(store).repository.get_turn("turn-1")
    assert turn is not None and turn["state"] == "cancelled"
    assert turn["rollbackVersion"] == store.version


def test_ws_review_accept_and_revert_exact_turn_baseline(monkeypatch) -> None:
    store = _store()
    repository = main._turn_coordinator(store).repository
    baseline = store.snapshot()
    turn_id = repository.next_turn_id()
    repository.begin_turn(
        turn_id,
        prompt="build",
        image_count=0,
        baseline_version=store.version,
        baseline_hash="hash",
        baseline=baseline,
    )
    store.apply(lambda tree: tree.root.children.append(
        Node(id="landed", type="Frame", name="Landed")
    ))
    repository.transition(turn_id, "review_ready", {"version": store.version})
    monkeypatch.setattr(main, "get_store", lambda: store)
    ws = _ControlWS([
        {"type": "turn.review", "turnId": turn_id, "decision": "accept"},
        {"type": "turn.rollback", "turnId": turn_id},
        {"type": "disconnect"},
    ])

    asyncio.run(main.ws_agent(ws))

    assert store.get("landed") is None
    turn = repository.get_turn(turn_id)
    assert turn is not None and turn["state"] == "rolled_back"
    reviewed = [event for event in ws.sent if event.get("event") == "turn.reviewed"]
    assert [event["decision"] for event in reviewed] == ["accept", "revert"]


def test_ws_retry_replays_failed_turn_prompt(monkeypatch) -> None:
    store = _store()
    repository = main._turn_coordinator(store).repository
    source_turn_id = repository.next_turn_id()
    repository.begin_turn(
        source_turn_id,
        prompt="build the dashboard",
        image_count=0,
        baseline_version=0,
        baseline_hash="hash",
        baseline=store.snapshot(),
    )
    repository.transition(source_turn_id, "failed")
    prompts: list[str] = []

    async def completed_turn(_store, ws, text, _images=None):
        prompts.append(text)
        await main._send_agent_event(ws, "agent.done", text="done", version=store.version)

    monkeypatch.setattr(main, "get_store", lambda: store)
    monkeypatch.setattr(main, "_run_agent_turn_inner", completed_turn)
    ws = _ControlWS([
        {"type": "turn.retry", "turnId": source_turn_id},
    ])

    async def scenario() -> None:
        socket_task = asyncio.create_task(main.ws_agent(ws))
        while not any(event.get("event") == "agent.done" for event in ws.sent):
            await asyncio.sleep(0)
        await ws.incoming.put({"type": "disconnect"})
        await asyncio.wait_for(socket_task, timeout=1)

    asyncio.run(scenario())

    assert prompts == ["build the dashboard"]
    assert any(event.get("event") == "turn.retrying" for event in ws.sent)
