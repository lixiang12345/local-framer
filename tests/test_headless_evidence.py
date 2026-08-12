from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server import main
from src.local_framer.models import NodeTree
from src.local_framer.store import Store


def _store() -> Store:
    data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def _ws():
    class WS:
        sent: list[dict] = []

        async def send_text(self, value: str) -> None:
            self.sent.append(json.loads(value))

    return WS()


def test_headless_capture_reports_unavailable_browser(monkeypatch):
    from server import headless_evidence

    monkeypatch.setattr(headless_evidence, "_chrome_binary", lambda: None)
    result = asyncio.run(headless_evidence.capture_active_page(page_id="page", breakpoint_id="desktop"))
    assert result["error"] == "no-headless-browser"


def test_headless_visual_evidence_completes_mcp_turn(monkeypatch):
    """A no-canvas turn may pass only after the headless provider supplies pixels."""
    from tests.test_agent import _AcceptPlanWS, _gate_round_one, _patch, ev_text

    store = _store()
    store._headless_evidence_enabled = True
    fake_capture = {
        "layout": {
            "nodes": {"page": {"rect": {"x": 0, "y": 0, "width": 1440, "height": 900}}},
            "breakpointId": "desktop",
            "stale": False,
        },
        "screenshot": {"imageDataUrl": "data:image/jpeg;base64,ZmFrZQ==", "nodeId": "page"},
    }

    async def capture(**_kwargs):
        return fake_capture

    monkeypatch.setattr("server.headless_evidence.capture_active_page", capture)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    _patch([_gate_round_one(audit=True), [ev_text("已完成视觉检查")]])
    ws = _AcceptPlanWS()

    asyncio.run(main.run_agent_turn(store, ws, "补一个区块"))

    done = ws.sent[-1]
    assert done["event"] == "agent.done"
    assert done["reviewRequired"] is False
    assert done["review"]["gate"]["browserAttached"] is False
    assert done["review"]["evidence"]["sources"] == ["browser", "headless"]


def test_headless_provider_failure_is_honest_review_required(monkeypatch):
    """No Chrome/provider result must never be reported as clean visual completion."""
    from tests.test_agent import _AcceptPlanWS, _gate_round_one, _patch, ev_text

    store = _store()
    store._headless_evidence_enabled = True

    async def capture(**_kwargs):
        return {"error": "no-headless-browser", "message": "missing browser"}

    monkeypatch.setattr("server.headless_evidence.capture_active_page", capture)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    _patch([
        _gate_round_one(audit=True),
        [ev_text("完成")], [ev_text("完成")], [ev_text("完成")],
    ])
    ws = _AcceptPlanWS()

    asyncio.run(main.run_agent_turn(store, ws, "补一个区块"))

    done = ws.sent[-1]
    assert done["event"] == "agent.done"
    assert done["reviewRequired"] is True
    assert any("canvas.getLayout" in failure or "canvas.screenshot" in failure for failure in done["review"]["gate"]["failures"])
