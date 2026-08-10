from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from server.main import _snapshot_event, _tree_change_event  # noqa: E402
from src.local_framer.models import Breakpoint, NodeTree  # noqa: E402
from src.local_framer.protocol import execute  # noqa: E402
from src.local_framer.store import Store  # noqa: E402


@pytest.fixture()
def store() -> Store:
    data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def test_single_node_update_builds_a_small_delta(store: Store):
    before = store.version
    params = {"nodeId": "h1", "props": {"content": "Updated headline"}}
    result = execute(store, "node.update", params)

    event = _tree_change_event(store, "node.update", params, result, base_version=before)
    full = _snapshot_event(store)

    assert event["event"] == "tree.delta"
    assert event["baseVersion"] == before
    assert event["version"] == store.version
    assert event["upserts"][0]["node"]["id"] == "h1"
    assert event["upserts"][0]["preserveChildren"] is True
    assert len(json.dumps(event)) < len(json.dumps(full)) / 4


def test_create_and_delete_deltas_include_tree_placement(store: Store):
    create_before = store.version
    create_params = {
        "type": "Text",
        "parentId": "hero-stack",
        "nodeId": "delta-created",
        "props": {"content": "Delta"},
    }
    create_result = execute(store, "node.create", create_params)
    create_event = _tree_change_event(
        store,
        "node.create",
        create_params,
        create_result,
        base_version=create_before,
    )

    upsert = create_event["upserts"][0]
    assert create_event["event"] == "tree.delta"
    assert upsert["node"]["id"] == "delta-created"
    assert upsert["parentId"] == "hero-stack"
    assert upsert["index"] == len(store.get("hero-stack").children) - 1

    delete_before = store.version
    delete_params = {"nodeId": "delta-created"}
    delete_result = execute(store, "node.delete", delete_params)
    delete_event = _tree_change_event(
        store,
        "node.delete",
        delete_params,
        delete_result,
        base_version=delete_before,
    )
    assert delete_event["event"] == "tree.delta"
    assert delete_event["deletedIds"] == ["delta-created"]


def test_breakpoint_metadata_uses_delta_but_complex_batches_use_snapshot(store: Store):
    store.apply(lambda tree: setattr(tree, "breakpoints", [
        Breakpoint(id="desktop", name="Desktop", width=1440),
        Breakpoint(id="mobile", name="Mobile", width=390),
    ]))
    override_before = store.version
    override_params = {
        "breakpointId": "mobile",
        "nodeId": "hero-stack",
        "props": {"layout.gap": 18},
    }
    override_result = execute(store, "breakpoint.override.set", override_params)
    override_event = _tree_change_event(
        store,
        "breakpoint.override.set",
        override_params,
        override_result,
        base_version=override_before,
    )
    assert override_event["event"] == "tree.delta"
    assert override_event["upserts"] == []
    assert override_event["breakpoints"] is not None

    batch_before = store.version
    batch_params = {
        "ops": [{
            "method": "node.update",
            "params": {"nodeId": "h1", "props": {"content": "Batch headline"}},
        }],
    }
    batch_result = execute(store, "canvas.apply_ops", batch_params)
    batch_event = _tree_change_event(
        store,
        "canvas.apply_ops",
        batch_params,
        batch_result,
        base_version=batch_before,
    )
    assert batch_event["event"] == "tree.snapshot"
