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


@_reg("canvas_screenshot", "截取画布渲染截图 — 需要浏览器画布连接, 在无连接的同步执行环境返回降级提示")
def canvas_screenshot(nodeId: str | None = None) -> dict[str, Any]:
    return _command("canvas.screenshot", {"nodeId": nodeId} if nodeId else {})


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


# ---------------- 补充: 覆盖 P1–P3 工作流能力, 与 Web 端同一协议 ----------------

@_reg("node_delete", "删除节点及其子树")
def node_delete(nodeId: str) -> dict[str, Any]:
    return _command("node.delete", {"nodeId": nodeId})


@_reg("node_clone", "复制节点 (可指定新父节点)")
def node_clone(nodeId: str, parentId: str | None = None) -> dict[str, Any]:
    return _command("node.clone", {"nodeId": nodeId, "parentId": parentId})


@_reg("node_reorder", "调整节点在父容器中的顺序 (front/back/delta/index)")
def node_reorder(nodeId: str, action: str | None = None,
                 index: int | None = None, delta: int | None = None) -> dict[str, Any]:
    return _command("node.reorder", {
        "nodeId": nodeId, "action": action, "index": index, "delta": delta,
    })


@_reg("page_list", "列出显式页面与当前页面")
def page_list() -> dict[str, Any]:
    return _command("page.list")


@_reg("page_create", "新建页面 (空顶层 Frame)")
def page_create(name: str | None = None, pageId: str | None = None) -> dict[str, Any]:
    return _command("page.create", {"name": name, "pageId": pageId})


@_reg("page_rename", "重命名页面")
def page_rename(pageId: str, name: str) -> dict[str, Any]:
    return _command("page.rename", {"pageId": pageId, "name": name})


@_reg("page_remove", "删除页面 (至少保留一个)")
def page_remove(pageId: str) -> dict[str, Any]:
    return _command("page.remove", {"pageId": pageId})


@_reg("page_set_active", "切换当前页面")
def page_set_active(pageId: str) -> dict[str, Any]:
    return _command("page.set_active", {"pageId": pageId})


@_reg("history_rollback_turn", "消息级回滚: 撤销本轮 agent 的全部修改")
def history_rollback_turn() -> dict[str, Any]:
    return _command("history.rollback_turn")


@_reg("history_undo", "撤销上一步")
def history_undo() -> dict[str, Any]:
    return _command("history.undo")


@_reg("history_redo", "重做")
def history_redo() -> dict[str, Any]:
    return _command("history.redo")


@_reg("breakpoint_list", "列出响应式断点")
def breakpoint_list() -> dict[str, Any]:
    return _command("breakpoint.list")


@_reg("breakpoint_create", "创建响应式断点 (tablet/mobile 等; desktop 是主断点无需创建)")
def breakpoint_create(breakpointId: str, name: str | None = None,
                      width: float | None = None, unit: str | None = None) -> dict[str, Any]:
    return _command("breakpoint.create", {
        "breakpointId": breakpointId, "name": name, "width": width, "unit": unit,
    })


@_reg("breakpoint_set", "切换当前断点 (desktop/tablet/mobile)")
def breakpoint_set(breakpointId: str) -> dict[str, Any]:
    return _command("breakpoint.set", {"breakpointId": breakpointId})


@_reg("variant_list", "列出节点的变体与当前选中")
def variant_list(nodeId: str) -> dict[str, Any]:
    return _command("variant.list", {"nodeId": nodeId})


@_reg("variant_set", "切换节点变体")
def variant_set(nodeId: str, variantId: str) -> dict[str, Any]:
    return _command("variant.set", {"nodeId": nodeId, "variantId": variantId})


@_reg("variant_define", "声明新变体 (含点路径属性覆盖)")
def variant_define(nodeId: str, variantId: str, name: str | None = None,
                   overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    return _command("variant.define", {
        "nodeId": nodeId, "variantId": variantId, "name": name,
        "overrides": overrides or {},
    })


@_reg("selection_get", "读取画布选区")
def selection_get() -> dict[str, Any]:
    return _command("selection.get")


@_reg("selection_set", "设置画布选区")
def selection_set(nodeIds: list[str]) -> dict[str, Any]:
    return _command("selection.set", {"nodeIds": nodeIds})


@_reg("design_animate", "给节点添加入场动画")
def design_animate(nodeId: str, type: str = "fade", duration: float = 0.3,
                   delay: float = 0.0, easing: str | None = None,
                   loop: bool | None = None, scrollTrigger: bool | None = None,
                   scrollOffset: float | None = None) -> dict[str, Any]:
    return _command("design.animate", {
        "nodeId": nodeId, "type": type, "duration": duration, "delay": delay,
        "easing": easing, "loop": loop, "scrollTrigger": scrollTrigger,
        "scrollOffset": scrollOffset,
    })


@_reg("design_interaction", "给节点添加 hover/tap 交互效果")
def design_interaction(nodeId: str, type: str, value: float,
                       duration: float | None = None, easing: str | None = None) -> dict[str, Any]:
    return _command("design.interaction", {
        "nodeId": nodeId, "type": type, "value": value,
        "duration": duration, "easing": easing,
    })


@_reg("component_auto_propose", "扫描结构相似的兄弟节点组, 建议提升为组件")
def component_auto_propose(minMembers: int = 2) -> dict[str, Any]:
    return _command("component.auto_propose", {"minMembers": minMembers})


@_reg("component_create", "把画布上的节点提升为可复用组件")
def component_create(nodeId: str, componentId: str | None = None,
                     meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return _command("component.create", {
        "nodeId": nodeId, "componentId": componentId, "meta": meta,
    })


@_reg("component_insert", "从组件库插入可参数化结构 recipe (slots/tokens/evidenceSource)")
def component_insert(componentId: str, parentId: str | None = None,
                     props: dict[str, Any] | None = None,
                     slots: dict[str, Any] | None = None,
                     tokens: dict[str, Any] | None = None,
                     evidenceSource: str | None = None) -> dict[str, Any]:
    return _command("component.insert", {
        "componentId": componentId, "parentId": parentId, "props": props,
        "slots": slots, "tokens": tokens, "evidenceSource": evidenceSource,
    })


@_reg("cms_collection_upsert", "创建或更新 CMS collection 与变量契约")
def cms_collection_upsert(name: str, variables: list[dict[str, Any]],
                          collectionId: str | None = None) -> dict[str, Any]:
    return _command("cms.collection.upsert", {
        "name": name, "variables": variables, "collectionId": collectionId,
    })


if __name__ == "__main__":
    asyncio.run(_main())
