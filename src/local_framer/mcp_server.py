"""⑮ MCP server — 把 local-framer 画布暴露为 MCP 工具 (stdio)。

外部 MCP 客户端 (Claude Desktop / Codex / 自研工具) 可以读取画布结构、
执行审计、创建/更新节点、操作组件库与 CMS 集合。所有写入与 Web 服务
共用同一份 LF_STATE 状态文件,双端实时一致。

运行:
    LF_STATE=canvas/state.json .venv/bin/python -m src.local_framer.mcp_server

协议契约与 Web 端完全一致 (protocol.execute → 同一 handler 表)。
"""

from __future__ import annotations

import asyncio
import json
import os
from typing import Any

from mcp.server.mcpserver import MCPServer

from . import protocol as P
from .store import Store

server = MCPServer(name="local-framer")

_store: Store | None = None


def _get_store() -> Store:
    global _store
    if _store is None:
        path = os.environ.get("LF_STATE", "canvas/state.empty.json")
        data: dict[str, Any] = {}
        if os.path.exists(path):
            with open(path, encoding="utf-8") as handle:
                data = json.load(handle)
        _store = Store(data, persist_path=path)
    return _store


def _command(method: str, params: dict | None = None) -> Any:
    return P.execute(_get_store(), method, params or {})


def _reg(name: str, description: str):
    def decorator(fn):
        server.tool(name=name, description=description)(fn)
        return fn
    return decorator


@_reg("canvas_get_tree", "读取完整画布树 (结构 + 样式 + 断点 + CMS 集合)")
def canvas_get_tree() -> dict[str, Any]:
    return _command("canvas.get_tree")


@_reg("canvas_get_node", "读取单个节点 (含子树与样式)")
def canvas_get_node(nodeId: str) -> dict[str, Any]:
    return _command("canvas.get_node", {"nodeId": nodeId})


@_reg("canvas_audit", "运行确定性质量审计 (对比度/溢出/断点覆盖/类型体系等)")
def canvas_audit() -> dict[str, Any]:
    return _command("canvas.audit")


@_reg("canvas_styles", "统计画布风格 (色板/字体/字号/圆角分布)")
def canvas_styles() -> dict[str, Any]:
    return _command("canvas.styles")


@_reg("node_create", "创建节点 (默认 Frame)。props: name/frame/layout/style/children 等")
def node_create(type: str = "Frame", props: dict[str, Any] | None = None) -> dict[str, Any]:
    return _command("node.create", {"type": type, "props": props or {}})


@_reg("node_update", "更新节点。props 支持点路径 (如 {'style.text.fontSize': 40})")
def node_update(nodeId: str, props: dict[str, Any]) -> dict[str, Any]:
    return _command("node.update", {"nodeId": nodeId, "props": props})


@_reg("canvas_apply_ops", "原子批量执行操作列表 ([{method, params}, ...]), 失败整体回滚")
def canvas_apply_ops(ops: list[dict[str, Any]]) -> dict[str, Any]:
    return _command("canvas.apply_ops", {"ops": ops})


@_reg("component_list", "列出组件库组件与描述")
def component_list() -> dict[str, Any]:
    return _command("component.list")


@_reg("design_brief_get", "读取项目设计简报 (Design Brief)")
def design_brief_get() -> dict[str, Any]:
    return _command("design.brief.get")


@_reg("design_brief_set", "写入项目设计简报")
def design_brief_set(brief: dict[str, Any]) -> dict[str, Any]:
    return _command("design.brief.set", {"brief": brief})


@_reg("cms_collection_list", "列出 CMS 集合")
def cms_collection_list() -> dict[str, Any]:
    return _command("cms.collection.list")


@_reg("cms_item_upsert", "向 CMS 集合写入数据条目 (真实运行时数据)")
def cms_item_upsert(collection: str, item: dict[str, Any]) -> dict[str, Any]:
    return _command("cms.item.upsert", {"collection": collection, "item": item})


async def _main() -> None:
    await server.run_stdio_async()


if __name__ == "__main__":
    asyncio.run(_main())
