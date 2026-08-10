"""M3 服务器冒烟测试:REST 端点 + 协议命令。"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# 指向测试专用的初始状态,避免污染 canvas/state.json
import os  # noqa: E402
os.environ["LF_STATE"] = str(ROOT / "canvas" / "state.json")

from server.main import app, get_store  # noqa: E402


@pytest.fixture()
def client():
    get_store.cache_clear() if hasattr(get_store, "cache_clear") else None
    return TestClient(app)


def test_state_endpoint(client):
    r = client.get("/api/state")
    assert r.status_code == 200
    data = r.json()
    assert "root" in data and data["root"]["type"] == "Frame"


def test_components_endpoint(client):
    r = client.get("/api/components")
    ids = {c["id"] for c in r.json()["components"]}
    assert "button/primary" in ids and "navbar" in ids


def test_tools_endpoint(client):
    tools = client.get("/api/tools").json()["tools"]
    names = {t["name"] for t in tools}
    # API-safe 名: . → _
    assert "node_create" in names and "canvas_get_tree" in names


def test_protocol_endpoint(client):
    r = client.get("/api/protocol")
    assert r.json()["transport"].startswith("json-rpc")
    assert len(r.json()["methods"]) >= 12


def test_command_create_and_undo(client):
    r = client.post("/api/command", json={"method": "node.create",
                                          "params": {"type": "Frame", "props": {"name": "Smoke"}}})
    assert r.json()["ok"] is True
    nid = r.json()["result"]["nodeId"]
    r = client.post("/api/command", json={"method": "canvas.get_node", "params": {"nodeId": nid}})
    assert r.json()["result"]["name"] == "Smoke"
    r = client.post("/api/command", json={"method": "history.undo"})
    assert r.json()["ok"] is True


def test_command_error(client):
    r = client.post("/api/command", json={"method": "node.update",
                                          "params": {"nodeId": "nope", "props": {}}})
    assert r.json()["ok"] is False
    assert r.json()["error"]["code"] == -32602


def test_command_reorder_via_http(client):
    r = client.post("/api/command", json={"method": "node.create",
                                          "params": {"type": "Frame", "props": {"name": "ReorderMe"}}})
    nid = r.json()["result"]["nodeId"]
    r = client.post("/api/command", json={"method": "node.reorder", "params": {"nodeId": nid, "action": "back"}})
    assert r.json()["ok"] is True
    tree = client.get("/api/state").json()
    ids = [c["id"] for c in tree["root"]["children"]]
    assert ids[0] == nid


def test_command_grid_via_http(client):
    from src.local_framer.models import Breakpoint

    store = get_store()
    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id="mobile", name="Mobile", width=390),
    ]))
    r = client.post("/api/command", json={"method": "breakpoint.grid.set",
                                          "params": {"grid": {"type": "columns", "columns": 12, "gap": 24, "margin": 80, "visible": True}}})
    assert r.json()["ok"] is True
    assert r.json()["result"]["grid"]["columns"] == 12
    bp = next(b for b in get_store().tree.breakpoints if b.id == "desktop")
    assert bp.grid is not None
    r = client.post("/api/command", json={"method": "breakpoint.grid.clear", "params": {}})
    assert r.json()["ok"] is True
    assert next(b for b in get_store().tree.breakpoints if b.id == "desktop").grid is None
