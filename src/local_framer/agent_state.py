"""Durable, bounded Design Agent session and turn journal."""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path
from typing import Any


SCHEMA_VERSION = 1
MAX_MESSAGES = 80
MAX_TURNS = 40
MAX_EVENTS_PER_TURN = 160
MAX_MESSAGE_CHARS = 8_000
MAX_EVENT_CHARS = 6_000
MAX_CONTEXT_CHARS = 16_000
MAX_BASELINES = 12


def _now_ms() -> int:
    return round(time.time() * 1000)


def _bounded_text(value: Any, limit: int = MAX_MESSAGE_CHARS) -> str:
    text = value if isinstance(value, str) else str(value or "")
    return text[:limit]


def _bounded_value(value: Any, limit: int = MAX_EVENT_CHARS) -> Any:
    try:
        encoded = json.dumps(value, ensure_ascii=False, default=str)
    except (TypeError, ValueError):
        return {"unserializable": type(value).__name__}
    if len(encoded) <= limit:
        return copy.deepcopy(value)
    return {
        "truncated": True,
        "characterCount": len(encoded),
        "preview": encoded[:limit],
    }


def _empty_state() -> dict[str, Any]:
    now = _now_ms()
    return {
        "schemaVersion": SCHEMA_VERSION,
        "session": {
            "id": "session-1",
            "createdAt": now,
            "updatedAt": now,
            "turnSequence": 0,
            "activeTurnId": None,
            "messages": [],
            "turns": [],
            "lastReview": None,
        },
    }


class AgentStateRepository:
    """One local project session persisted with atomic replace semantics."""

    def __init__(self, path: str | Path | None = None):
        self.path = Path(path) if path is not None else None
        self._memory_baselines: dict[str, dict[str, Any]] = {}
        self.baseline_dir = (
            self.path.with_name(f"{self.path.stem}-baselines")
            if self.path is not None else None
        )
        self._state = self._load()
        self._recover_interrupted_turn()

    def _load(self) -> dict[str, Any]:
        if self.path is None or not self.path.exists():
            return _empty_state()
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return _empty_state()
        if not isinstance(data, dict) or data.get("schemaVersion") != SCHEMA_VERSION:
            return _empty_state()
        session = data.get("session")
        if not isinstance(session, dict):
            return _empty_state()
        session.setdefault("messages", [])
        session.setdefault("turns", [])
        session.setdefault("turnSequence", 0)
        session.setdefault("activeTurnId", None)
        session.setdefault("lastReview", None)
        return data

    def _persist(self) -> None:
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temporary = self.path.with_name(f".{self.path.name}.tmp")
        temporary.write_text(
            json.dumps(self._state, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(self.path)

    @property
    def session(self) -> dict[str, Any]:
        return self._state["session"]

    @property
    def turn_sequence(self) -> int:
        return int(self.session.get("turnSequence") or 0)

    def snapshot(self) -> dict[str, Any]:
        """Return client-safe state; persisted values are already bounded."""
        return copy.deepcopy(self._state)

    def next_turn_id(self) -> str:
        sequence = self.turn_sequence + 1
        self.session["turnSequence"] = sequence
        self.session["updatedAt"] = _now_ms()
        self._persist()
        return f"turn-{sequence}"

    def begin_turn(
        self,
        turn_id: str,
        *,
        prompt: str,
        image_count: int,
        baseline_version: int,
        baseline_hash: str,
        baseline: dict[str, Any] | None = None,
    ) -> None:
        now = _now_ms()
        turn = {
            "id": turn_id,
            "state": "preparing",
            "prompt": _bounded_text(prompt),
            "imageCount": max(0, min(4, int(image_count))),
            "baselineVersion": baseline_version,
            "baselineHash": baseline_hash,
            "version": baseline_version,
            "createdAt": now,
            "updatedAt": now,
            "events": [],
            "operations": [],
            "review": None,
        }
        self.session["turns"].append(turn)
        self.session["turns"] = self.session["turns"][-MAX_TURNS:]
        self.session["activeTurnId"] = turn_id
        if isinstance(baseline, dict):
            self.save_baseline(turn_id, baseline)
        self.append_message("user", prompt, turn_id=turn_id, persist=False)
        self._touch()

    def transition(self, turn_id: str, state: str, data: dict[str, Any] | None = None) -> None:
        turn = self._turn(turn_id)
        if turn is None:
            return
        turn["state"] = state
        turn["updatedAt"] = _now_ms()
        if isinstance(data, dict):
            if isinstance(data.get("version"), int):
                turn["version"] = data["version"]
            if isinstance(data.get("review"), dict):
                review = _bounded_value(data["review"], 20_000)
                turn["review"] = review
                self.session["lastReview"] = review
        self.record_event(turn_id, "turn.state", {"state": state, **(data or {})}, persist=False)
        if state in {
            "review_ready", "accepted", "rejected", "rolled_back", "failed",
            "recoverable_error", "cancelled",
        }:
            self.session["activeTurnId"] = None
        self._touch()

    def record_event(
        self,
        turn_id: str,
        event: str,
        data: Any,
        *,
        persist: bool = True,
    ) -> None:
        turn = self._turn(turn_id)
        if turn is None:
            return
        events = turn.setdefault("events", [])
        events.append({"event": event, "at": _now_ms(), "data": _bounded_value(data)})
        turn["events"] = events[-MAX_EVENTS_PER_TURN:]
        turn["updatedAt"] = _now_ms()
        if persist:
            self._touch()

    def record_operation(self, turn_id: str, operation: dict[str, Any]) -> None:
        turn = self._turn(turn_id)
        if turn is None:
            return
        bounded = {
            key: _bounded_value(value)
            for key, value in operation.items()
        }
        turn.setdefault("operations", []).append(bounded)
        turn["operations"] = turn["operations"][-MAX_EVENTS_PER_TURN:]
        if isinstance(operation.get("version"), int):
            turn["version"] = operation["version"]
        self._touch()

    def record_error(self, turn_id: str, text: str) -> None:
        turn = self._turn(turn_id)
        if turn is None:
            return
        turn["error"] = _bounded_text(text, 2_000)
        self.record_event(turn_id, "agent.error", {"text": turn["error"]})

    def append_message(
        self,
        role: str,
        text: str,
        *,
        turn_id: str | None = None,
        persist: bool = True,
    ) -> None:
        if role not in {"user", "assistant"} or not text:
            return
        self.session["messages"].append({
            "role": role,
            "text": _bounded_text(text),
            "turnId": turn_id,
            "at": _now_ms(),
        })
        self.session["messages"] = self.session["messages"][-MAX_MESSAGES:]
        if persist:
            self._touch()

    def conversation_context(
        self,
        *,
        exclude_turn_id: str | None = None,
    ) -> list[dict[str, str]]:
        kept: list[dict[str, str]] = []
        characters = 0
        for message in reversed(self.session.get("messages") or []):
            if message.get("turnId") == exclude_turn_id:
                continue
            role = message.get("role")
            text = message.get("text")
            if role not in {"user", "assistant"} or not isinstance(text, str):
                continue
            if characters + len(text) > MAX_CONTEXT_CHARS and kept:
                break
            kept.append({"role": role, "content": text})
            characters += len(text)
        kept.reverse()
        return kept

    def accept_review(self, turn_id: str) -> dict[str, Any] | None:
        turn = self._turn(turn_id)
        if turn is None or turn.get("state") != "review_ready":
            return None
        turn["state"] = "accepted"
        turn["reviewDecision"] = "accept"
        turn["updatedAt"] = _now_ms()
        if isinstance(turn.get("review"), dict):
            self.session["lastReview"] = {**turn["review"], "decision": "accept"}
        self._touch()
        return copy.deepcopy(turn)

    def get_turn(self, turn_id: str) -> dict[str, Any] | None:
        turn = self._turn(turn_id)
        return copy.deepcopy(turn) if turn is not None else None

    def retry_prompt(self, turn_id: str) -> str | None:
        turn = self._turn(turn_id)
        if turn is None or turn.get("state") not in {
            "failed", "rolled_back", "rejected", "recoverable_error", "cancelled",
        }:
            return None
        prompt = turn.get("prompt")
        return prompt if isinstance(prompt, str) and prompt.strip() else None

    def mark_cancelled(self, turn_id: str, version: int | None) -> dict[str, Any] | None:
        turn = self._turn(turn_id)
        if turn is None:
            return None
        turn["state"] = "cancelled"
        turn["error"] = "用户停止了本轮生成；本轮修改已回滚。"
        turn["rollbackVersion"] = version
        turn["updatedAt"] = _now_ms()
        self.session["activeTurnId"] = None
        self.record_event(
            turn_id,
            "turn.cancelled",
            {"version": version},
            persist=False,
        )
        self._touch()
        return copy.deepcopy(turn)

    def mark_reverted(self, turn_id: str, version: int) -> dict[str, Any] | None:
        turn = self._turn(turn_id)
        if turn is None or turn.get("state") not in {"review_ready", "accepted"}:
            return None
        turn["state"] = "rolled_back"
        turn["reviewDecision"] = "revert"
        turn["rollbackVersion"] = version
        turn["updatedAt"] = _now_ms()
        self.session["lastReview"] = None
        self._touch()
        return copy.deepcopy(turn)

    def save_baseline(self, turn_id: str, baseline: dict[str, Any]) -> None:
        if self.baseline_dir is None:
            self._memory_baselines[turn_id] = copy.deepcopy(baseline)
            return
        self.baseline_dir.mkdir(parents=True, exist_ok=True)
        path = self.baseline_dir / f"{turn_id}.json"
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(
            json.dumps(baseline, ensure_ascii=False),
            encoding="utf-8",
        )
        temporary.replace(path)
        baselines = sorted(
            self.baseline_dir.glob("turn-*.json"),
            key=lambda item: item.stat().st_mtime,
            reverse=True,
        )
        for stale in baselines[MAX_BASELINES:]:
            stale.unlink(missing_ok=True)

    def load_baseline(self, turn_id: str) -> dict[str, Any] | None:
        if self.baseline_dir is None:
            baseline = self._memory_baselines.get(turn_id)
            return copy.deepcopy(baseline) if isinstance(baseline, dict) else None
        path = self.baseline_dir / f"{turn_id}.json"
        if not path.exists():
            return None
        try:
            value = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None
        return value if isinstance(value, dict) else None

    def pending_recovery(self) -> tuple[str, dict[str, Any]] | None:
        turn_id = self.session.get("recoveryTurnId")
        if not isinstance(turn_id, str):
            return None
        baseline = self.load_baseline(turn_id)
        return (turn_id, baseline) if baseline is not None else None

    def complete_recovery(self, turn_id: str, version: int) -> None:
        turn = self._turn(turn_id)
        if turn is not None:
            turn["state"] = "rolled_back"
            turn["rollbackVersion"] = version
            turn["error"] = "服务进程在回合完成前中断；已恢复到本轮开始前的画布。"
            turn["updatedAt"] = _now_ms()
        self.session["recoveryTurnId"] = None
        self.session["activeTurnId"] = None
        self._touch()

    def _turn(self, turn_id: str) -> dict[str, Any] | None:
        return next(
            (turn for turn in reversed(self.session.get("turns") or []) if turn.get("id") == turn_id),
            None,
        )

    def _recover_interrupted_turn(self) -> None:
        active_turn_id = self.session.get("activeTurnId")
        if not isinstance(active_turn_id, str):
            return
        turn = self._turn(active_turn_id)
        if turn is not None and turn.get("state") not in {
            "review_ready", "accepted", "rejected", "rolled_back", "failed", "cancelled",
        }:
            turn["state"] = "recoverable_error"
            turn["error"] = "服务进程在回合完成前中断；画布状态保持为当前持久化版本。"
            turn["updatedAt"] = _now_ms()
            self.session["recoveryTurnId"] = active_turn_id
        self.session["activeTurnId"] = None
        self._touch()

    def _touch(self) -> None:
        self.session["updatedAt"] = _now_ms()
        self._persist()
