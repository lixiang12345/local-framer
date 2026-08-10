from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.local_framer.models import NodeTree
from src.local_framer.store import Store


def _empty_tree() -> NodeTree:
    return NodeTree.model_validate({
        "root": {"id": "page", "type": "Frame", "name": "Page"},
        "breakpoints": [
            {"id": "desktop", "name": "Desktop", "width": 1440},
            {"id": "tablet", "name": "Tablet", "width": 768},
            {"id": "mobile", "name": "Mobile", "width": 390},
        ],
    })


def test_commits_and_undo_are_atomically_persisted(tmp_path):
    project_path = tmp_path / "project.json"
    store = Store(_empty_tree(), persist_path=project_path)

    store.apply(lambda tree: setattr(tree.designBrief, "brand", "VELA"))
    committed = json.loads(project_path.read_text(encoding="utf-8"))
    assert committed["designBrief"]["brand"] == "VELA"
    assert committed["version"] == store.version

    store.undo()
    undone = json.loads(project_path.read_text(encoding="utf-8"))
    assert undone["designBrief"]["brand"] == ""
    assert undone["version"] == store.version
    assert not (tmp_path / ".project.json.tmp").exists()
