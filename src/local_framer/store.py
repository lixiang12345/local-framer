"""节点树状态机 — 画布的单一事实来源。

- 快照式历史 (undo/redo):每次变更前保存整棵树
- version 单调递增,画布据此做快照同步
- 所有变更走 apply(),保证历史一致
"""
from __future__ import annotations

import copy
import json
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional

from .models import Node, NodeTree

MAX_HISTORY = 100


class Store:
    def __init__(self, tree: NodeTree | dict, *, persist_path: str | Path | None = None):
        self._tree = tree if isinstance(tree, NodeTree) else NodeTree.model_validate(tree)
        self._persist_path = Path(persist_path) if persist_path is not None else None
        self._rev = self._tree.version          # 单调递增的状态版本号
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._listeners: list[Callable[[str], None]] = []
        self._selection: list[str] = []
        self._palette: dict = {}
        self._layout_report: dict = {}
        self._transaction_tree: NodeTree | None = None
        self._transaction_changed = False
        #: 最近被写命令影响到的节点 id (供上下文裁剪:注入重点子树)
        self._recent_node_ids: list[str] = []
        #: 消息级回滚基线 (run_agent_turn 开始时快照)
        self._turn_baseline: dict | None = None

    # ------------------------------------------------------------ 读取

    @property
    def tree(self) -> NodeTree:
        return self._transaction_tree if self._transaction_tree is not None else self._tree

    @property
    def version(self) -> int:
        return self._rev

    def get(self, node_id: str) -> Optional[Node]:
        return self.tree.get(node_id)

    def snapshot(self) -> dict:
        return self.tree.to_dict()

    # ------------------------------------------------------------ 变更

    def apply(self, mutate: Callable[[NodeTree], None]) -> int:
        """提交单次变更；事务内复用暂存树，避免每个操作重复深拷贝。"""
        if self._transaction_tree is not None:
            mutate(self._transaction_tree)
            self._transaction_changed = True
            return self._rev + 1

        tree = copy.deepcopy(self.tree)
        mutate(tree)

        self._push_undo(self._tree.to_dict())
        self._redo.clear()
        self._rev += 1
        tree.version = self._rev
        self._persist_tree(tree)
        self._tree = tree
        self._emit("tree.changed")
        return self._rev

    @contextmanager
    def transaction(self) -> Iterator[Store]:
        """Stage nested ``apply`` calls and commit them as one history entry."""
        if self._transaction_tree is not None:
            raise RuntimeError("nested store transactions are not supported")

        # These attributes are replaced, not mutated in place, by protocol handlers.
        palette_before = self._palette
        selection_before = self._selection
        self._transaction_tree = copy.deepcopy(self._tree)
        self._transaction_changed = False
        committed = False
        try:
            yield self
        except Exception:
            self._palette = palette_before
            self._selection = selection_before
            raise
        else:
            if self._transaction_changed:
                staged = self._transaction_tree
                assert staged is not None
                self._push_undo(self._tree.to_dict())
                self._redo.clear()
                self._rev += 1
                staged.version = self._rev
                self._persist_tree(staged)
                self._tree = staged
                committed = True
        finally:
            self._transaction_tree = None
            self._transaction_changed = False
        if committed:
            self._emit("tree.changed")

    def _push_undo(self, snapshot: dict) -> None:
        self._undo.append(snapshot)
        if len(self._undo) > MAX_HISTORY:
            self._undo.pop(0)

    def _persist_tree(self, tree: NodeTree) -> None:
        """Atomically persist committed project state when a path is configured."""
        path = self._persist_path
        if path is None:
            return
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_name(f".{path.name}.tmp")
        temporary.write_text(
            json.dumps(tree.to_dict(), ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        temporary.replace(path)

    def undo(self) -> Optional[int]:
        if not self._undo:
            return None
        self._redo.append(self._tree.to_dict())
        prev = self._undo.pop()
        self._rev += 1
        tree = NodeTree.model_validate(prev)
        tree.version = self._rev
        self._persist_tree(tree)
        self._tree = tree
        self._emit("tree.changed")
        return self._rev

    def redo(self) -> Optional[int]:
        if not self._redo:
            return None
        self._undo.append(self._tree.to_dict())
        nxt = self._redo.pop()
        self._rev += 1
        tree = NodeTree.model_validate(nxt)
        tree.version = self._rev
        self._persist_tree(tree)
        self._tree = tree
        self._emit("tree.changed")
        return self._rev

    def record_recent(self, node_ids: list[str], *, limit: int = 10) -> None:
        """记录最近写过的节点 id,保持顺序、去重、限长。"""
        if not node_ids:
            return
        recent = [nid for nid in node_ids if isinstance(nid, str)]
        for nid in recent:
            if nid in self._recent_node_ids:
                self._recent_node_ids.remove(nid)
        self._recent_node_ids = (recent + self._recent_node_ids)[:limit]

    @property
    def selection(self) -> list[str]:
        return list(self._selection)

    @property
    def recent_node_ids(self) -> list[str]:
        return list(self._recent_node_ids)

    def snapshot_turn_baseline(self) -> None:
        """保存消息级回滚基线 (当前树完整快照)。"""
        self._turn_baseline = self._tree.to_dict()

    def rollback_turn(self) -> Optional[int]:
        """回滚到消息级基线:当前状态压入 undo 栈,树恢复到基线。"""
        baseline = self._turn_baseline
        if baseline is None:
            return None
        self._turn_baseline = None
        self._undo.append(self._tree.to_dict())
        self._redo.clear()
        self._rev += 1
        tree = NodeTree.model_validate(baseline)
        tree.version = self._rev
        self._persist_tree(tree)
        self._tree = tree
        self._emit("tree.changed")
        return self._rev

    def restore_snapshot(self, snapshot: dict) -> int:
        """Restore a durable turn baseline while keeping versions monotonic."""
        tree = NodeTree.model_validate(snapshot)
        self._push_undo(self._tree.to_dict())
        self._redo.clear()
        self._rev += 1
        tree.version = self._rev
        self._persist_tree(tree)
        self._tree = tree
        self._turn_baseline = None
        self._emit("tree.changed")
        return self._rev

    # ------------------------------------------------------------ 事件

    def on_change(self, listener: Callable[[str], None]) -> None:
        self._listeners.append(listener)

    def _emit(self, event: str) -> None:
        for listener in self._listeners:
            try:
                listener(event)
            except Exception:
                pass
