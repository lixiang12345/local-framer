from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import main
from src.local_framer.agent_state import AgentStateRepository
from src.local_framer.models import Node, NodeTree
from src.local_framer.store import Store


def _tree() -> NodeTree:
    return NodeTree.model_validate({
        "root": {"id": "root", "type": "Frame", "name": "Project"},
    })


def test_session_repository_persists_bounded_conversation_and_review(tmp_path) -> None:
    path = tmp_path / "agent-session.json"
    repository = AgentStateRepository(path)
    turn_id = repository.next_turn_id()
    repository.begin_turn(
        turn_id,
        prompt="Use the approved quiet editorial direction",
        image_count=2,
        baseline_version=3,
        baseline_hash="abc",
        baseline=_tree().to_dict(),
    )
    repository.record_operation(turn_id, {
        "method": "node.create",
        "params": {"content": "x" * 10_000},
        "result": {"nodeId": "hero"},
        "version": 4,
    })
    repository.append_message(
        "assistant", "I kept the quiet editorial direction.", turn_id=turn_id
    )
    review = {"turnId": turn_id, "version": 4, "changedNodeIds": ["hero"]}
    repository.transition(turn_id, "review_ready", {"version": 4, "review": review})

    restored = AgentStateRepository(path)
    session = restored.snapshot()["session"]
    assert session["turnSequence"] == 1
    assert session["activeTurnId"] is None
    assert session["lastReview"] == review
    assert session["messages"][-1]["role"] == "assistant"
    assert session["turns"][-1]["operations"][0]["params"]["truncated"] is True
    assert not (tmp_path / ".agent-session.json.tmp").exists()
    assert "api-key" not in path.read_text(encoding="utf-8")


def test_repository_marks_interrupted_turn_for_exact_baseline_recovery(tmp_path) -> None:
    path = tmp_path / "agent-session.json"
    repository = AgentStateRepository(path)
    turn_id = repository.next_turn_id()
    baseline = _tree().to_dict()
    repository.begin_turn(
        turn_id,
        prompt="Build",
        image_count=0,
        baseline_version=0,
        baseline_hash="hash",
        baseline=baseline,
    )
    repository.transition(turn_id, "executing")

    recovered = AgentStateRepository(path)
    pending = recovered.pending_recovery()
    assert pending is not None
    assert pending[0] == turn_id
    assert pending[1]["root"]["id"] == "root"

    recovered.complete_recovery(turn_id, 9)
    final_turn = recovered.snapshot()["session"]["turns"][-1]
    assert final_turn["state"] == "rolled_back"
    assert final_turn["rollbackVersion"] == 9
    assert recovered.pending_recovery() is None


def test_get_store_restores_interrupted_agent_baseline(tmp_path, monkeypatch) -> None:
    project_path = tmp_path / "project.json"
    agent_path = tmp_path / "agent-session.json"
    baseline = _tree().to_dict()
    project_path.write_text(json.dumps(baseline), encoding="utf-8")

    repository = AgentStateRepository(agent_path)
    turn_id = repository.next_turn_id()
    repository.begin_turn(
        turn_id,
        prompt="Build",
        image_count=0,
        baseline_version=0,
        baseline_hash="hash",
        baseline=baseline,
    )
    repository.transition(turn_id, "executing")

    changed = _tree()
    changed.root.children.append(Node(id="partial", type="Frame", name="Partial"))
    project_path.write_text(json.dumps(changed.to_dict()), encoding="utf-8")

    monkeypatch.setenv("LF_STATE", str(project_path))
    monkeypatch.setenv("LF_PROJECT_STATE", str(project_path))
    monkeypatch.setenv("LF_AGENT_STATE", str(agent_path))
    monkeypatch.setattr(main, "_store", None)

    store = main.get_store()
    assert store.get("partial") is None
    assert store.version == 1
    turn = main._turn_coordinator(store).repository.snapshot()["session"]["turns"][-1]
    assert turn["state"] == "rolled_back"
    assert turn["rollbackVersion"] == 1


def test_previous_completed_messages_are_injected_but_current_prompt_is_not() -> None:
    store = Store(_tree())
    coordinator = main._turn_coordinator(store)
    first_id = coordinator.begin(store, prompt="Use a compact layout")
    coordinator.append_assistant_message("Compact layout approved")
    coordinator.repository.transition(first_id, "review_ready")
    coordinator.finish()

    second_id = coordinator.begin(store, prompt="Now update the hero")
    context = coordinator.repository.conversation_context(exclude_turn_id=second_id)
    coordinator.finish()

    assert context == [
        {"role": "user", "content": "Use a compact layout"},
        {"role": "assistant", "content": "Compact layout approved"},
    ]


class _SessionWS:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def accept(self) -> None:
        return None

    async def send_text(self, value: str) -> None:
        self.sent.append(json.loads(value))

    async def receive_text(self) -> str:
        raise RuntimeError("stop after handshake")


def test_agent_websocket_sends_resumable_session_first(monkeypatch) -> None:
    store = Store(_tree())
    coordinator = main._turn_coordinator(store)
    turn_id = coordinator.begin(store, prompt="Remember this")
    coordinator.repository.transition(turn_id, "review_ready", {
        "review": {"turnId": turn_id, "version": 0},
    })
    coordinator.finish()
    monkeypatch.setattr(main, "get_store", lambda: store)
    ws = _SessionWS()

    asyncio.run(main.ws_agent(ws))

    assert ws.sent[0]["event"] == "agent.session"
    assert ws.sent[0]["session"]["messages"][0]["text"] == "Remember this"
    assert ws.sent[0]["session"]["lastReview"]["turnId"] == turn_id
