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


def test_command_plan_via_http(client):
    r = client.post("/api/command", json={"method": "design.plan", "params": {
        "title": "测试方案",
        "steps": [{"description": "第一步", "method": "node.create"}],
    }})
    assert r.json()["ok"] is True
    assert r.json()["result"]["action"] == "plan"
    assert r.json()["result"]["plan"]["steps"][0]["method"] == "node.create"


def test_command_auto_propose_via_http(client):
    store = get_store()
    for i in range(2):
        r = client.post("/api/command", json={"method": "node.create", "params": {
            "type": "Frame",
            "props": {"name": f"Tile {i}", "frame": {"x": i * 100, "y": 0, "width": 90, "height": 90},
                      "style": {"fills": [{"color": "#E4E4E7", "opacity": 1}]}},
        }})
        assert r.json()["ok"] is True
    r = client.post("/api/command", json={"method": "component.auto_propose"})
    assert r.json()["ok"] is True
    assert any(p["memberCount"] >= 2 for p in r.json()["result"]["proposals"])


def test_command_pages_via_http(client):
    r = client.post("/api/command", json={"method": "page.create", "params": {"name": "产品"}})
    assert r.json()["ok"] is True
    pid = r.json()["result"]["page"]["id"]
    r = client.post("/api/command", json={"method": "page.list"})
    assert any(p["id"] == pid for p in r.json()["result"]["pages"])
    r = client.post("/api/command", json={"method": "page.rename",
                                          "params": {"pageId": pid, "name": "Products"}})
    assert r.json()["ok"] is True
    r = client.post("/api/command", json={"method": "page.remove", "params": {"pageId": pid}})
    assert r.json()["ok"] is True


def test_cms_runtime_api(client):
    # 建一个集合 + 条目
    r = client.post("/api/command", json={"method": "cms.collection.upsert",
                                          "params": {"name": "News", "variables": [{"id": "title", "name": "标题"}]}})
    cid = r.json()["result"]["collectionId"]
    r = client.post("/api/command", json={"method": "cms.item.upsert",
                                          "params": {"collection": cid, "values": {"title": "第一篇"}}})
    item_id = r.json()["result"]["itemId"]

    # 运行时读取
    r = client.get("/cms/collections")
    assert any(c["id"] == cid for c in r.json()["collections"])
    r = client.get(f"/cms/{cid}")
    assert r.json()["items"][0]["values"]["title"] == "第一篇"

    # 运行时写入 (POST upsert)
    r = client.post(f"/cms/{cid}", json={"id": item_id, "values": {"title": "更新标题"}})
    assert r.json()["ok"] is True
    r = client.get(f"/cms/{cid}")
    assert r.json()["items"][0]["values"]["title"] == "更新标题"

    # 运行时删除
    r = client.delete(f"/cms/{cid}/{item_id}")
    assert r.json()["ok"] is True
    r = client.get(f"/cms/{cid}")
    assert r.json()["items"] == []

    # 404
    assert client.get("/cms/nope").status_code == 404
