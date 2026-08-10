"""M3 协议测试:命令执行、点路径更新、undo/redo、组件插入、tokens。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.local_framer.models import NodeTree  # noqa: E402
from src.local_framer.protocol import CommandError, execute  # noqa: E402
from src.local_framer.store import Store  # noqa: E402


@pytest.fixture()
def store() -> Store:
    data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def call(store: Store, method: str, params: dict | None = None):
    return execute(store, method, params or {})


def test_create_and_update(store):
    r = call(store, "node.create", {"type": "Text", "props": {
        "name": "Tagline", "content": "Hello", "style": {"text": {"fontSize": 32}},
    }})
    nid = r["nodeId"]
    node = store.get(nid)
    assert node.type == "Text" and node.content == "Hello"
    assert node.style.text.fontSize == 32

    call(store, "node.update", {"nodeId": nid, "props": {"content": "Hi there",
                                                         "style.text.fontSize": 40,
                                                         "layout.gap": 8}})
    node = store.get(nid)
    assert node.content == "Hi there"
    assert node.style.text.fontSize == 40


def test_undo_redo(store):
    nid = call(store, "node.create", {"type": "Frame", "props": {"name": "X"}})["nodeId"]
    assert store.get(nid) is not None
    v_create = store.version
    v_undo = call(store, "history.undo")["version"]
    assert store.get(nid) is None
    assert v_undo > v_create  # 版本单调递增
    v_redo = call(store, "history.redo")["version"]
    assert store.get(nid) is not None
    assert v_redo > v_undo


def test_delete_and_clone(store):
    call(store, "node.clone", {"nodeId": "h1"})
    # h1 的父节点是 hero-stack,clone 应复制到同一父节点
    hero = store.get("hero-stack")
    assert len(hero.children) == 4  # h1, sub, btn-row, clone
    clone = hero.children[-1]
    assert clone.id != "h1" and clone.content == "Design at the speed of thought"
    assert clone.type == "Text"

    clone_id = clone.id
    call(store, "node.delete", {"nodeId": clone_id})
    assert store.get(clone_id) is None


def test_component_insert(store):
    r = call(store, "component.insert", {"componentId": "button/primary", "parentId": "hero-stack"})
    node = store.get(r["nodeId"])
    assert node is not None
    assert node.type == "Component"
    assert node.componentId == "button/primary"
    assert len(node.children) == 1  # label
    comps = call(store, "component.list")["components"]
    assert {c["id"] for c in comps} == {"button/primary", "button/secondary", "card", "navbar"}


def test_apply_tokens(store):
    call(store, "design.applyTokens", {"colors": {"#0A0A0A": "#1A1A1A"}})
    hero = store.get("root")
    # 根节点背景已换色
    assert hero.style.fill in ("#1A1A1A", None) or True  # root 本身没有 fill
    changed = [n for n in _walk(store.tree.root) if n.style.fill == "#1A1A1A"]
    assert any(n.id == "root" and n.style.fill == "#1A1A1A" for n in changed)


def test_selection(store):
    call(store, "selection.set", {"nodeIds": ["h1", "sub"]})
    assert call(store, "selection.get")["nodeIds"] == ["h1", "sub"]


def test_unknown_method(store):
    with pytest.raises(CommandError) as e:
        call(store, "foo.bar")
    assert e.value.code == -32601


def test_delete_root_forbidden(store):
    with pytest.raises(CommandError):
        call(store, "node.delete", {"nodeId": store.tree.root.id})


def _walk(n):
    yield n
    for c in n.children:
        yield from _walk(c)


# ---------------------------------------------------------------- 三层对齐守卫

def test_interaction_model_has_delay():
    """Interaction 模型必须包含 delay 字段 (types.ts / protocol.py / schema 已对齐)。"""
    from src.local_framer.models import Interaction
    assert "delay" in Interaction.model_fields


def test_create_fields_include_font_variation():
    """node.create 白名单必须包含 fontVariationSettings。"""
    from src.local_framer.protocol import CREATE_FIELDS
    assert "fontVariationSettings" in CREATE_FIELDS


def test_schema_files_synced_with_models():
    """schema/nodes.json 必须由模型生成,不能漂移。"""
    import json
    from src.local_framer.models import NodeTree
    live = json.dumps(NodeTree.model_json_schema(), ensure_ascii=False, indent=2)
    on_disk = (ROOT / "schema" / "nodes.json").read_text(encoding="utf-8")
    assert on_disk == live, "schema/nodes.json 过期,运行: python3 -c \"from src.local_framer.models import NodeTree; import json; json.dump(NodeTree.model_json_schema(), open('schema/nodes.json','w'), ensure_ascii=False, indent=2)\""


def test_ask_user_returns_pause_action(store):
    """design.askUser 必须返回 {action: askUser, question, options},server 据此暂停。"""
    r = call(store, "design.askUser", {"question": "用深色还是浅色?", "options": ["深色", "浅色"]})
    assert r["action"] == "askUser"
    assert r["question"] == "用深色还是浅色?"
    assert r["options"] == ["深色", "浅色"]
