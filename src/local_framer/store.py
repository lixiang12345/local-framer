"""节点树状态机 — 画布的单一事实来源。

- 快照式历史 (undo/redo):每次变更前保存整棵树
- version 单调递增,画布据此做快照同步
- 所有变更走 apply(),保证历史一致
"""
from __future__ import annotations

import copy
from typing import Callable, Optional

from .models import Node, NodeTree

MAX_HISTORY = 100


class Store:
    def __init__(self, tree: NodeTree | dict):
        self._tree = tree if isinstance(tree, NodeTree) else NodeTree.model_validate(tree)
        self._rev = self._tree.version          # 单调递增的状态版本号
        self._undo: list[dict] = []
        self._redo: list[dict] = []
        self._listeners: list[Callable[[str], None]] = []
        self._selection: list[str] = []
        self._palette: dict = {}

    # ------------------------------------------------------------ 读取

    @property
    def tree(self) -> NodeTree:
        return self._tree

    @property
    def version(self) -> int:
        return self._rev

    def get(self, node_id: str) -> Optional[Node]:
        return self._tree.get(node_id)

    def snapshot(self) -> dict:
        return self._tree.to_dict()

    # ------------------------------------------------------------ 变更

    def apply(self, mutate: Callable[[NodeTree], None]) -> int:
        """深拷贝当前树 → 执行 mutate → 提交为新版本。返回新 version。"""
        self._undo.append(self._tree.to_dict())
        if len(self._undo) > MAX_HISTORY:
            self._undo.pop(0)
        self._redo.clear()

        tree = copy.deepcopy(self._tree)
        mutate(tree)
        self._rev += 1
        tree.version = self._rev
        self._tree = tree
        self._emit("tree.changed")
        return self._rev

    def undo(self) -> Optional[int]:
        if not self._undo:
            return None
        self._redo.append(self._tree.to_dict())
        prev = self._undo.pop()
        self._rev += 1
        tree = NodeTree.model_validate(prev)
        tree.version = self._rev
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
        self._tree = tree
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
