"""local-framer 后端 — FastAPI。

端点:
  GET  /api/state          当前画布快照
  GET  /api/components     组件库清单
  GET  /api/tools          agent 工具定义 (调试)
  GET  /api/protocol       protocol.json (调试)
  POST /api/command        {method, params} → 执行协议命令
  WS   /ws/canvas          画布通道:双向协议命令 + 变更广播
  WS   /ws/agent           对话通道:prompt → agent streaming 生成

静态文件:canvas/dist (Vite 构建产物,存在时自动托管)。
"""
from __future__ import annotations

import asyncio
import json
import math
import os
import time
from contextvars import ContextVar
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from src.local_framer.components import list_components
from src.local_framer.models import NodeTree
from src.local_framer.protocol import CommandError, execute, methods
from src.local_framer.store import Store
from src.local_framer.tools import API_TO_METHOD, PROTOCOL_TOOLS, SYSTEM_PROMPT

ROOT = Path(__file__).resolve().parents[1]
# 默认初始状态:空画布 (只有一个根 Frame)。测试/演示用 demo 状态:
# LF_STATE=canvas/state.json 或 canvas/state.figma.json
DEFAULT_STATE = ROOT / "canvas" / "state.empty.json"
DEFAULT_PROJECT_STATE = ROOT / ".local-framer" / "project.json"


def load_env(path: str | Path = ".env") -> None:
    """解析 .env 到 os.environ。.env 优先于 shell 环境(防止残留旧 env 污染)。"""
    p = Path(path)
    if not p.is_absolute():
        p = ROOT / p
    if not p.exists():
        return
    for line in p.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ[k.strip()] = v.strip()


load_env(ROOT / ".env")

app = FastAPI(title="local-framer", version="0.1.0")
app.add_middleware(
    CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"],
)

_store: Store | None = None
_canvas_sockets: set[WebSocket] = set()
_MAX_CANVAS_MESSAGE_CHARS = 14_000_000
_MAX_LAYOUT_NODES = 1000
_WS_SEND_TIMEOUT = 3.0
_NETWORK_TOOL_TIMEOUT = 12.0
_SCREENSHOT_TIMEOUT = 10.0
_MAX_SCREENSHOT_CHARS = 5_000_000
#: canvas.screenshot 请求/响应协调 (id → asyncio.Future)
_screenshot_seq = 0
_screenshot_pending: dict[str, asyncio.Future] = {}


#: 写命令 → 记录 recent 节点的方式 (用于上下文裁剪的 focus 注入)
_WRITE_METHODS = {
    "node.create", "node.update", "node.delete", "node.clone",
    "component.insert", "component.create", "icon.insert", "assets.insertImage",
    "variant.set", "variant.define", "design.animate", "design.interaction",
    "design.applyTokens", "breakpoint.override.set", "canvas.apply_ops",
}


def _track_recent(store: Store, method: str, params: dict, result: Any) -> None:
    """记录最近写命令影响的节点 id。"""
    if method not in _WRITE_METHODS:
        return
    ids: list[str] = []
    if method == "canvas.apply_ops" and isinstance(result, dict):
        results = result.get("results") or []
        for sub in results:
            if not isinstance(sub, dict):
                continue
            sub_result = sub.get("result") if isinstance(sub.get("result"), dict) else sub
            if isinstance(sub_result, dict):
                for key in ("nodeId", "createdNodeIds"):
                    value = sub_result.get(key)
                    if isinstance(value, str):
                        ids.append(value)
                    elif isinstance(value, list):
                        ids.extend(value)
    elif method == "design.applyTokens":
        ids.append(store.tree.root.id)
    elif method == "node.create" and isinstance(result, dict):
        created = result.get("createdNodeIds") or []
        ids.extend(created if isinstance(created, list) else [created])
    else:
        node_id = params.get("nodeId")
        if isinstance(node_id, str):
            ids.append(node_id)
        elif isinstance(result, dict):
            for key in ("nodeId", "createdNodeIds"):
                value = result.get(key)
                if isinstance(value, str):
                    ids.append(value)
                elif isinstance(value, list):
                    ids.extend(value)
    store.record_recent(ids)


async def _capture_screenshot(store: Store, params: dict) -> dict:
    """请求已连接画布截取当前渲染,返回 data URL (供多模态模型查看)。"""
    global _screenshot_seq
    if not _canvas_sockets:
        return {
            "error": "no-canvas",
            "message": "没有已连接的画布浏览器,无法截图。请基于 canvas.getLayout 的几何报告继续。",
        }
    node_id = params.get("nodeId")
    if node_id is not None and not isinstance(node_id, str):
        raise CommandError(-32602, "nodeId 必须是字符串")
    try:
        max_width = max(320, min(2048, int(params.get("maxWidth", 1280))))
    except (TypeError, ValueError):
        max_width = 1280

    _screenshot_seq += 1
    request_id = f"shot_{_screenshot_seq}"
    loop = asyncio.get_running_loop()
    future: asyncio.Future = loop.create_future()
    _screenshot_pending[request_id] = future
    await _broadcast_event_await({
        "event": "canvas.screenshot_request",
        "id": request_id,
        "nodeId": node_id,
        "maxWidth": max_width,
    })
    try:
        payload = await asyncio.wait_for(future, timeout=_SCREENSHOT_TIMEOUT)
    except asyncio.TimeoutError:
        return {
            "error": "timeout",
            "message": f"画布未在 {_SCREENSHOT_TIMEOUT:g} 秒内返回截图;请基于布局报告继续。",
        }
    finally:
        _screenshot_pending.pop(request_id, None)

    if not isinstance(payload, dict):
        return {"error": "bad-payload", "message": "画布截图返回格式无效。"}
    data_url = payload.get("imageDataUrl")
    if not isinstance(data_url, str) or not data_url.startswith("data:image/"):
        return {"error": "capture-failed", "message": "画布截图失败。"}
    if len(data_url) > _MAX_SCREENSHOT_CHARS:
        return {
            "error": "too-large",
            "message": "截图超过大小上限,已丢弃。改用更小的 maxWidth 重试。",
        }
    return {
        "imageDataUrl": data_url,
        "width": payload.get("width"),
        "height": payload.get("height"),
        "nodeId": node_id,
        "breakpointId": store.tree.activeBreakpoint,
        "version": store.version,
    }

_MODEL_HTTP_TIMEOUT = 60.0
_MODEL_CREATE_TIMEOUT = 45.0
_MODEL_FIRST_EVENT_TIMEOUT = 45.0
_MODEL_STREAM_IDLE_TIMEOUT = 30.0
_MODEL_ROUND_TIMEOUT = 120.0
_AGENT_TURN_TIMEOUT = 360.0


class AgentTimeoutError(RuntimeError):
    """A bounded agent operation exceeded its deadline."""


class _PlanRejected(Exception):
    """用户在 Plan mode 中拒绝了方案 — 整个回合终止并回滚。"""


class AgentClientDisconnected(AgentTimeoutError):
    """The agent browser disconnected while a turn was in progress."""


class _AgentTurnBudget:
    """Track active generation time while excluding deliberate user pauses."""

    def __init__(self, timeout: float):
        self.deadline = asyncio.get_running_loop().time() + timeout
        self.paused_at: float | None = None

    def pause(self) -> None:
        if self.paused_at is None:
            self.paused_at = asyncio.get_running_loop().time()

    def resume(self) -> None:
        if self.paused_at is not None:
            self.deadline += asyncio.get_running_loop().time() - self.paused_at
            self.paused_at = None

    def model_round_deadline(self) -> float:
        now = asyncio.get_running_loop().time()
        if now >= self.deadline:
            raise AgentTimeoutError(
                f"主动生成时间超过 {_AGENT_TURN_TIMEOUT:g} 秒，已停止。请分段生成后重试。"
            )
        return min(self.deadline, now + _MODEL_ROUND_TIMEOUT)


_agent_turn_budget: ContextVar[_AgentTurnBudget | None] = ContextVar(
    "agent_turn_budget", default=None
)


# ---------------------------------------------------------------- 回合协调器 (DA-001)

class TurnCoordinator:
    """项目级回合协调器: 回合锁 + 单调 turnId + 生命周期状态。

    同一项目同时最多一个变更中的 Agent 回合。第二个回合不排队,
    而是立即收到结构化 busy 响应,由用户决定等待或停止当前回合。
    """

    def __init__(self) -> None:
        self._seq = 0
        self.turn_id: str | None = None
        self.state: str | None = None

    @property
    def busy(self) -> bool:
        return self.turn_id is not None

    def begin(self) -> str:
        if self.turn_id is not None:
            raise RuntimeError("a turn is already active for this project")
        self._seq += 1
        self.turn_id = f"turn-{self._seq}"
        self.state = "preparing"
        return self.turn_id

    def finish(self) -> None:
        self.turn_id = None
        self.state = None


def _turn_coordinator(store: Store) -> TurnCoordinator:
    """Coordinator is project-scoped state, so it lives with the project store."""
    coordinator = getattr(store, "_turn_coordinator", None)
    if coordinator is None:
        coordinator = TurnCoordinator()
        store._turn_coordinator = coordinator
    return coordinator


_active_coordinator: ContextVar[TurnCoordinator | None] = ContextVar(
    "active_turn_coordinator", default=None
)


def _active_turn_id() -> str | None:
    coordinator = _active_coordinator.get()
    return coordinator.turn_id if coordinator is not None else None


async def _transition_turn(ws: WebSocket, state: str, **data: Any) -> None:
    """Emit a lifecycle transition for the active turn; no-op outside a turn."""
    coordinator = _active_coordinator.get()
    if coordinator is None or coordinator.turn_id is None:
        return
    coordinator.state = state
    await _send_agent_event(
        ws, "turn.state", turnId=coordinator.turn_id, state=state, **data
    )


async def _transition_turn_safe(ws: WebSocket, state: str, **data: Any) -> None:
    """Terminal transitions must never mask the error being reported."""
    try:
        await _transition_turn(ws, state, **data)
    except Exception:
        pass


async def _execute_command(store: Store, method: str, params: dict) -> Any:
    """Keep network-backed read tools from blocking the canvas event loop."""
    if method == "canvas.screenshot":
        return await _capture_screenshot(store, params)
    if method == "assets.searchImages":
        try:
            result = await asyncio.wait_for(
                asyncio.to_thread(execute, store, method, params),
                timeout=_NETWORK_TOOL_TIMEOUT,
            )
        except asyncio.TimeoutError as exc:
            raise AgentTimeoutError(
                f"素材检索超时（>{_NETWORK_TOOL_TIMEOUT:g} 秒），请缩小关键词后重试。"
            ) from exc
        return result
    result = execute(store, method, params)
    _track_recent(store, method, params, result)
    return result


def get_store() -> Store:
    global _store
    if _store is None:
        configured_state = os.environ.get("LF_STATE")
        if configured_state:
            path = Path(configured_state)
            persist_path = os.environ.get("LF_PROJECT_STATE")
        else:
            path = DEFAULT_PROJECT_STATE if DEFAULT_PROJECT_STATE.exists() else DEFAULT_STATE
            persist_path = os.environ.get("LF_PROJECT_STATE", str(DEFAULT_PROJECT_STATE))
        data = json.loads(path.read_text(encoding="utf-8"))
        _store = Store(data, persist_path=persist_path)
    return _store


def _finite_number(value: Any, *, minimum: float = -10_000_000, maximum: float = 10_000_000) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    number = float(value)
    if not math.isfinite(number) or number < minimum or number > maximum:
        return None
    return number


def _sanitize_layout_report(store: Store, message: dict[str, Any]) -> dict[str, Any] | None:
    """Accept only bounded measurements for the current version and breakpoint."""
    if type(message.get("version")) is not int or message["version"] != store.version:
        return None
    breakpoint_id = message.get("breakpointId")
    if not isinstance(breakpoint_id, str) or breakpoint_id != store.tree.activeBreakpoint:
        return None
    raw_nodes = message.get("nodes")
    if not isinstance(raw_nodes, dict) or len(raw_nodes) > _MAX_LAYOUT_NODES:
        return None

    known_ids: set[str] = set()
    stack = [store.tree.root]
    while stack:
        node = stack.pop()
        known_ids.add(node.id)
        stack.extend(node.children)

    nodes: dict[str, dict[str, Any]] = {}
    for node_id, raw in raw_nodes.items():
        if len(nodes) >= _MAX_LAYOUT_NODES:
            break
        if not isinstance(node_id, str) or len(node_id) > 256 or node_id not in known_ids or not isinstance(raw, dict):
            continue
        raw_rect = raw.get("rect")
        if not isinstance(raw_rect, dict):
            continue
        rect = {
            "x": _finite_number(raw_rect.get("x")),
            "y": _finite_number(raw_rect.get("y")),
            "width": _finite_number(raw_rect.get("width"), minimum=0),
            "height": _finite_number(raw_rect.get("height"), minimum=0),
        }
        if any(value is None for value in rect.values()):
            continue

        entry: dict[str, Any] = {"rect": rect}
        node_type = raw.get("type")
        if isinstance(node_type, str) and len(node_type) <= 32:
            entry["type"] = node_type
        for field in ("clientWidth", "clientHeight", "scrollWidth", "scrollHeight"):
            value = _finite_number(raw.get(field), minimum=0)
            if value is not None:
                entry[field] = value
        entry["overflowX"] = raw.get("overflowX") is True
        entry["overflowY"] = raw.get("overflowY") is True
        nodes[node_id] = entry

    if not nodes:
        return None

    total_nodes = message.get("totalNodes")
    if type(total_nodes) is not int or total_nodes < len(nodes):
        total_nodes = len(nodes)
    total_nodes = min(total_nodes, 1_000_000)
    measured_at = _finite_number(message.get("measuredAt"), minimum=0, maximum=10**15)
    overflow = [
        {"nodeId": node_id, "overflowX": node["overflowX"], "overflowY": node["overflowY"]}
        for node_id, node in nodes.items()
        if node["overflowX"] or node["overflowY"]
    ]
    return {
        "version": store.version,
        "breakpointId": breakpoint_id,
        "measuredAt": measured_at,
        "receivedAt": round(time.time() * 1000),
        "nodes": nodes,
        "overflow": overflow,
        "totalNodes": total_nodes,
        "measuredNodes": len(nodes),
        "truncated": bool(message.get("truncated")) or len(raw_nodes) > len(nodes) or total_nodes > len(nodes),
    }


# ---------------------------------------------------------------- REST

@app.get("/api/state")
async def state():
    store = get_store()
    snap = store.snapshot()
    snap["breakpoints"] = [b.model_dump() for b in store.tree.breakpoints]
    snap["activeBreakpoint"] = store.tree.activeBreakpoint
    return snap


@app.get("/api/components")
async def components():
    return {"components": list_components()}


@app.get("/api/tools")
async def tools():
    return {"tools": PROTOCOL_TOOLS, "systemPrompt": SYSTEM_PROMPT}


@app.get("/api/protocol")
async def protocol():
    schema_path = ROOT / "schema" / "protocol.json"
    return json.loads(schema_path.read_text(encoding="utf-8"))


class CommandBody(BaseModel):
    method: str
    params: dict[str, Any] = {}


@app.post("/api/command")
async def command(body: CommandBody):
    store = get_store()
    try:
        version_before = store.version
        result = await _execute_command(store, body.method, body.params)
        if store.version != version_before:
            coro = _broadcast_tree_change(
                store,
                body.method,
                body.params,
                result,
                base_version=version_before,
            )
            if coro:
                await coro
        return {"ok": True, "result": result, "version": store.version}
    except CommandError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


# ---------------------------------------------------------------- 广播

async def _send_canvas(ws: WebSocket, payload: str) -> None:
    try:
        await asyncio.wait_for(ws.send_text(payload), timeout=_WS_SEND_TIMEOUT)
    except Exception:
        _canvas_sockets.discard(ws)
        try:
            await asyncio.wait_for(ws.close(code=1011, reason="canvas send timeout"), timeout=0.5)
        except Exception:
            pass


async def _send_agent_event(ws: WebSocket, event: str, **data: Any) -> None:
    """Send an agent event without allowing a slow client to stall generation."""
    payload = json.dumps({"event": event, **data}, ensure_ascii=False)
    try:
        await asyncio.wait_for(ws.send_text(payload), timeout=_WS_SEND_TIMEOUT)
    except asyncio.TimeoutError as exc:
        raise AgentClientDisconnected("浏览器连接发送超时，已停止本轮生成。") from exc
    except (WebSocketDisconnect, RuntimeError) as exc:
        raise AgentClientDisconnected("agent browser disconnected") from exc


async def _receive_plan_decision(ws: WebSocket, plan: dict) -> None:
    """Plan mode: 广播方案并等待当前 Agent 通道的用户决定。

    The Agent and Canvas UI use separate WebSockets. Approval therefore belongs
    to the Agent connection that is paused, rather than to the canvas socket
    registry. Returning early here would silently turn Plan mode into an
    advisory prompt.
    """
    await _send_agent_event(ws, "canvas.plan_request", plan=plan)
    await _transition_turn(ws, "awaiting_plan")
    budget = _agent_turn_budget.get()
    if budget is not None:
        budget.pause()
    try:
        while True:
            try:
                raw = await ws.receive_text()
            except (WebSocketDisconnect, RuntimeError) as exc:
                raise AgentClientDisconnected("agent browser disconnected") from exc
            try:
                reply = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if not isinstance(reply, dict) or reply.get("type") != "plan":
                continue
            decision = reply.get("decision")
            if decision == "accept":
                await _transition_turn(ws, "executing")
                return
            if decision == "reject":
                raise _PlanRejected(str(reply.get("reason") or "用户拒绝了方案"))
    finally:
        if budget is not None:
            budget.resume()


async def _maybe_suggest_component(store: Store, ws: WebSocket) -> None:
    """回合结束后: 若本轮新建/改动产生了可复用的相似兄弟组, 提示用户转组件。"""
    baseline = getattr(store, "_turn_baseline", None)
    changed_ids: set[str] = set()
    if baseline:
        def _collect(node):
            changed_ids.add(node["id"])
            for child in node.get("children", []):
                _collect(child)
        _collect(baseline["root"])
    from src.local_framer.protocol import _similar_sibling_groups
    try:
        proposals = _similar_sibling_groups(store)
    except Exception:
        return
    for proposal in proposals:
        # 只提示与本轮改动有关的组 (至少两个成员是本轮新建/变更的)
        touched = [nid for nid in proposal["nodeIds"] if nid not in changed_ids]
        if len(touched) < len(proposal["nodeIds"]) - 1:
            continue
        try:
            await _send_agent_event(
                ws,
                "canvas.component_suggestion",
                proposal=proposal,
                note="检测到相似结构,是否合并为可复用组件?",
            )
        except AgentClientDisconnected:
            return
        return  # 每轮最多提示一次


async def _receive_agent_answer(ws: WebSocket) -> str:
    """Wait for an explicit answer without charging human think time to the turn."""
    budget = _agent_turn_budget.get()
    if budget is not None:
        budget.pause()
    try:
        while True:
            try:
                raw = await ws.receive_text()
            except (WebSocketDisconnect, RuntimeError) as exc:
                raise AgentClientDisconnected("agent browser disconnected") from exc
            try:
                reply = json.loads(raw)
            except (json.JSONDecodeError, TypeError):
                continue
            if isinstance(reply, dict) and reply.get("type") == "answer":
                return str(reply.get("text", ""))
    finally:
        if budget is not None:
            budget.resume()


def _model_round_deadline() -> float:
    budget = _agent_turn_budget.get()
    if budget is not None:
        return budget.model_round_deadline()
    return asyncio.get_running_loop().time() + _MODEL_ROUND_TIMEOUT

def _snapshot_event(store: Store) -> dict[str, Any]:
    return {
        "event": "tree.snapshot",
        "root": store.snapshot()["root"],
        "version": store.version,
        "breakpoints": [b.model_dump() for b in store.tree.breakpoints],
        "activeBreakpoint": store.tree.activeBreakpoint,
        "designBrief": store.tree.designBrief.model_dump(),
        "collections": [collection.model_dump() for collection in store.tree.collections],
    }


def _node_location(store: Store, node_id: str) -> dict[str, Any] | None:
    """Return stable insertion metadata for a node in the committed tree."""
    root = store.tree.root
    if root.id == node_id:
        return {"parentId": None, "index": 0}

    def visit(parent) -> dict[str, Any] | None:
        for index, child in enumerate(parent.children):
            if child.id == node_id:
                return {"parentId": parent.id, "index": index}
            found = visit(child)
            if found is not None:
                return found
        return None

    return visit(root)


_DELTA_INSERT_METHODS = {
    "node.create",
    "node.clone",
    "assets.insertImage",
    "component.insert",
    "icon.insert",
}
_DELTA_UPDATE_METHODS = {
    "node.update",
    "variant.set",
    "variant.define",
    "design.animate",
    "design.interaction",
}


def _tree_change_event(
    store: Store,
    method: str,
    params: dict[str, Any],
    result: Any,
    *,
    base_version: int,
) -> dict[str, Any]:
    """Describe a committed mutation as a bounded delta when it is unambiguous."""
    delta: dict[str, Any] = {
        "event": "tree.delta",
        "baseVersion": base_version,
        "version": store.version,
        "upserts": [],
        "deletedIds": [],
        "breakpoints": None,
        "activeBreakpoint": None,
        "designBrief": None,
    }

    if method == "node.delete":
        node_id = params.get("nodeId")
        if not isinstance(node_id, str):
            return _snapshot_event(store)
        delta["deletedIds"] = [node_id]
        return delta

    if method == "breakpoint.set":
        delta["activeBreakpoint"] = store.tree.activeBreakpoint
        return delta

    if method == "design.brief.set":
        delta["designBrief"] = store.tree.designBrief.model_dump()
        return delta

    if method == "breakpoint.override.set":
        if params.get("breakpointId") != "desktop":
            delta["breakpoints"] = [b.model_dump() for b in store.tree.breakpoints]
            return delta
        node_id = params.get("nodeId")
        preserve_children = True
    elif method in _DELTA_INSERT_METHODS:
        node_id = result.get("nodeId") if isinstance(result, dict) else None
        preserve_children = False
    elif method in _DELTA_UPDATE_METHODS:
        node_id = params.get("nodeId")
        props = params.get("props") if method == "node.update" else None
        preserve_children = not (
            isinstance(props, dict)
            and any(key == "children" or key.startswith("children.") for key in props)
        )
    else:
        return _snapshot_event(store)

    if not isinstance(node_id, str):
        return _snapshot_event(store)
    node = store.get(node_id)
    location = _node_location(store, node_id)
    if node is None or location is None:
        return _snapshot_event(store)
    delta["upserts"] = [{
        "node": node.model_dump(),
        **location,
        "preserveChildren": preserve_children,
    }]
    return delta


def _broadcast_event(payload: dict[str, Any], skip: WebSocket | None = None) -> asyncio.Task | None:
    """Schedule a non-blocking broadcast. Returns the gather Task or None."""
    targets = [ws for ws in _canvas_sockets if ws is not skip]
    if not targets:
        return None
    serialized = json.dumps(payload, ensure_ascii=False)

    return asyncio.gather(*[_send_canvas(ws, serialized) for ws in targets], return_exceptions=True)


async def _broadcast_event_await(payload: dict[str, Any], skip: WebSocket | None = None) -> None:
    """Blocking broadcast — waits until all clients receive the event."""
    task = _broadcast_event(payload, skip)
    if task:
        await task


def _broadcast_snapshot(store: Store, skip: WebSocket | None = None) -> asyncio.Task | None:
    return _broadcast_event(_snapshot_event(store), skip)


def _broadcast_tree_change(
    store: Store,
    method: str,
    params: dict[str, Any],
    result: Any,
    *,
    base_version: int,
    skip: WebSocket | None = None,
) -> asyncio.Task | None:
    payload = _tree_change_event(
        store,
        method,
        params,
        result,
        base_version=base_version,
    )
    return _broadcast_event(payload, skip)


async def _broadcast_snapshot_await(store: Store, skip: WebSocket | None = None) -> None:
    """Blocking broadcast — waits until all clients receive the snapshot. Use in agent loop."""
    coro = _broadcast_snapshot(store, skip)
    if coro:
        await coro


async def _broadcast_tree_change_await(
    store: Store,
    method: str,
    params: dict[str, Any],
    result: Any,
    *,
    base_version: int,
    skip: WebSocket | None = None,
) -> None:
    coro = _broadcast_tree_change(
        store,
        method,
        params,
        result,
        base_version=base_version,
        skip=skip,
    )
    if coro:
        await coro


def _broadcast_agent(event: str, **data: Any) -> None:
    payload = json.dumps({"event": event, **data}, ensure_ascii=False)

    for ws in list(_canvas_sockets):
        asyncio.create_task(_send_canvas(ws, payload))


# ---------------------------------------------------------------- WS: 画布

@app.websocket("/ws/canvas")
async def ws_canvas(ws: WebSocket):
    await ws.accept()
    _canvas_sockets.add(ws)
    store = get_store()
    # 握手:发送当前快照
    await asyncio.wait_for(
        ws.send_text(json.dumps(_snapshot_event(store), ensure_ascii=False)),
        timeout=_WS_SEND_TIMEOUT,
    )
    try:
        while True:
            raw_message = await ws.receive_text()
            if len(raw_message) > _MAX_CANVAS_MESSAGE_CHARS:
                await ws.close(code=1009, reason="canvas message too large")
                return
            msg = json.loads(raw_message)
            if not isinstance(msg, dict):
                continue
            if msg.get("event") == "canvas.layout_report":
                report = _sanitize_layout_report(store, msg)
                if report is not None:
                    store._layout_report = report
                continue
            if msg.get("event") == "canvas.screenshot_result":
                request_id = msg.get("id")
                future = _screenshot_pending.get(request_id) if isinstance(request_id, str) else None
                if future is not None and not future.done():
                    future.set_result(msg)
                continue
            if msg.get("method"):
                try:
                    version_before = store.version
                    result = await _execute_command(store, msg["method"], msg.get("params") or {})
                    if store.version != version_before:
                        coro = _broadcast_tree_change(
                            store,
                            msg["method"],
                            msg.get("params") or {},
                            result,
                            base_version=version_before,
                        )
                        if coro:
                            await coro
                    await asyncio.wait_for(
                        ws.send_text(json.dumps(
                            {"jsonrpc": "2.0", "id": msg.get("id"), "result": result},
                            ensure_ascii=False)),
                        timeout=_WS_SEND_TIMEOUT,
                    )
                except CommandError as e:
                    await asyncio.wait_for(
                        ws.send_text(json.dumps({
                            "jsonrpc": "2.0", "id": msg.get("id"),
                            "error": {"code": e.code, "message": e.message},
                        }, ensure_ascii=False)),
                        timeout=_WS_SEND_TIMEOUT,
                    )
    except WebSocketDisconnect:
        _canvas_sockets.discard(ws)


# ---------------------------------------------------------------- WS: Agent

@app.websocket("/ws/agent")
async def ws_agent(ws: WebSocket):
    await ws.accept()
    store = get_store()
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("type") != "prompt":
                continue
            await run_agent_turn(
                store,
                ws,
                msg.get("text", ""),
                images=_sanitize_ref_images(msg.get("images")),
            )
    except (WebSocketDisconnect, RuntimeError, AgentClientDisconnected):
        pass


_MAX_REF_IMAGES = 4
_MAX_REF_IMAGE_CHARS = 2_500_000


def _sanitize_ref_images(raw: Any) -> list[str]:
    """⑬ 参考图多模态: 只接受 data:/https?:// 的图片引用, 限制数量与体积。"""
    if not isinstance(raw, list):
        return []
    images: list[str] = []
    for item in raw[: _MAX_REF_IMAGES]:
        if not isinstance(item, str):
            continue
        item = item.strip()
        if not (item.startswith("data:image/")
                or item.startswith("http://")
                or item.startswith("https://")):
            continue
        if item.startswith("data:") and len(item) > _MAX_REF_IMAGE_CHARS:
            continue
        images.append(item)
    return images


def _tree_outline(node: dict, depth: int = 0) -> dict:
    """Return a valid, information-dense outline instead of a broken JSON slice."""
    max_children = 18 if depth == 0 else 10
    max_depth = 3
    frame = node.get("frame") or {}
    layout = node.get("layout") or {}
    outline: dict[str, Any] = {
        "id": node["id"],
        "name": node.get("name", ""),
        "type": node.get("type", ""),
        "size": [frame.get("width"), frame.get("height")],
        "units": [frame.get("widthUnit"), frame.get("heightUnit")],
        "layout": layout.get("direction"),
    }
    if node.get("visible") is False:
        outline["visible"] = False
    content = node.get("content")
    if isinstance(content, str) and content:
        outline["content"] = content[:120]
    if node.get("src"):
        outline["media"] = {
            "source": True,
            "fit": node.get("objectFit", "cover"),
            "position": node.get("objectPosition", "50% 50%"),
        }
    children = node.get("children", [])
    if children and depth < max_depth:
        trimmed = children[:max_children]
        outline["children"] = [_tree_outline(c, depth + 1) for c in trimmed]
        if len(children) > max_children:
            outline["children"].append({"_more": len(children) - max_children})
    elif children:
        outline["childCount"] = len(children)
    return outline


def _node_detail(node: dict, *, max_nodes: int = 40, max_depth: int = 4) -> dict:
    """返回节点完整子树 (含样式/内容),用于 focus 注入。超限时截断。"""
    budget = {"remaining": max_nodes}
    return _node_detail_bounded(node, max_depth, budget)


def _node_detail_bounded(node: dict, depth: int, budget: dict) -> dict:
    detail = {k: v for k, v in node.items() if k != "children"}
    children = node.get("children", [])
    if children and depth > 0 and budget["remaining"] > 0:
        budget["remaining"] -= len(children)
        kept = children
        if budget["remaining"] < 0:
            kept = children[: budget["remaining"] + len(children)]
        if kept:
            detail["children"] = [
                _node_detail_bounded(c, depth - 1, budget) for c in kept
            ]
        if len(children) > len(kept):
            detail["_moreChildren"] = len(children) - len(kept)
    elif children:
        detail["childCount"] = len(children)
    return detail


def _canvas_context(store: Store) -> dict[str, Any]:
    """注入: 裁剪过的根 outline + focus 子树 (选择 + 最近变更) + 风格统计。"""
    snapshot = store.snapshot()
    root = snapshot.get("root") or {}
    node_by_id: dict[str, dict] = {}
    _index_nodes(root, node_by_id)

    focus_ids: list[str] = []
    seen: set[str] = set()
    for nid in (store.selection or []) + store.recent_node_ids:
        if nid not in node_by_id or nid in seen:
            continue
        seen.add(nid)
        focus_ids.append(nid)
        if len(focus_ids) >= 5:
            break

    from src.local_framer.quality import summarize_styles
    return {
        "version": store.version,
        "nodeCount": store.tree.count(),
        "activeBreakpoint": store.tree.activeBreakpoint,
        "breakpoints": [
            {
                "id": bp.id,
                "width": bp.width,
                "overrideNodeCount": len(bp.overrides or {}),
            }
            for bp in store.tree.breakpoints
        ],
        "root": _tree_outline(root),
        "focus": [
            {
                "nodeId": nid,
                "reason": "selected" if nid in (store.selection or []) else "recently changed",
                "node": _node_detail(node_by_id[nid]),
            }
            for nid in focus_ids
        ],
        "styleSummary": summarize_styles(store.tree),
    }


def _index_nodes(node: dict, out: dict[str, dict]) -> None:
    out[node["id"]] = node
    for child in node.get("children", []):
        _index_nodes(child, out)


def _panel_tool_result(method: str, result: Any) -> Any:
    """agent.tool 面板事件用的精简结果 — 不把巨型截图 data URL 发到面板。"""
    if method == "canvas.screenshot" and isinstance(result, dict) and "imageDataUrl" in result:
        compact = {k: v for k, v in result.items() if k != "imageDataUrl"}
        compact["image"] = "data-url-omitted (only sent to the model)"
        return compact
    return result


def _openai_tool_content(method: str, result: Any) -> Any:
    """OpenAI 通道的 tool content — 截图转 image_url 多模态块。"""
    if method == "canvas.screenshot" and isinstance(result, dict) and result.get("imageDataUrl"):
        return [
            {
                "type": "text",
                "text": (
                    f"画布截图 {result.get('width')}x{result.get('height')} "
                    f"nodeId={result.get('nodeId')} breakpoint={result.get('breakpointId')} "
                    f"version={result.get('version')}"
                ),
            },
            {"type": "image_url", "image_url": {"url": result["imageDataUrl"]}},
        ]
    return _trim_tool_result(method, result)


def _anthropic_tool_content(method: str, result: Any) -> Any:
    """Anthropic 通道的 tool_result content — 截图转 base64 image block。"""
    if method == "canvas.screenshot" and isinstance(result, dict) and result.get("imageDataUrl"):
        data_url = result["imageDataUrl"]
        b64 = data_url.split(",", 1)[1] if "," in data_url else data_url
        media_type = data_url.split(";", 1)[0].replace("data:", "")
        if media_type not in ("image/jpeg", "image/png", "image/webp", "image/gif"):
            media_type = "image/jpeg"
        return [
            {
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": b64},
            },
            {
                "type": "text",
                "text": (
                    f"画布截图 {result.get('width')}x{result.get('height')} "
                    f"nodeId={result.get('nodeId')} breakpoint={result.get('breakpointId')} "
                    f"version={result.get('version')}"
                ),
            },
        ]
    return _trim_tool_result(method, result)


def _trim_tool_result(method: str, result: Any) -> str:
    """Bound tool context while always returning valid JSON."""
    compact = result
    if method == "canvas.get_tree" and isinstance(result, dict):
        compact = {
            "version": result.get("version"),
            "activeBreakpoint": result.get("activeBreakpoint"),
            "breakpoints": result.get("breakpoints", []),
            "designBrief": result.get("designBrief", {}),
            "root": _tree_outline(result["root"]) if isinstance(result.get("root"), dict) else None,
        }
    elif method == "canvas.get_node" and isinstance(result, dict):
        compact = dict(result)
        compact["children"] = [
            _tree_outline(child) for child in result.get("children", [])[:20]
            if isinstance(child, dict)
        ]
    text = json.dumps(compact, ensure_ascii=False, default=str)
    limit = 12_000 if method in {"canvas.get_tree", "canvas.get_node"} else 8_000
    if len(text) <= limit:
        return text
    return json.dumps(
        {"truncated": True, "characterCount": len(text), "preview": text[: limit - 200]},
        ensure_ascii=False,
    )


_ACTIVITY_LABELS = {
    "assets.searchImages": "正在检索开放许可图片…",
    "assets.insertImage": "正在放置图片…",
    "canvas.audit": "正在检查视觉与响应式质量…",
    "canvas.apply_ops": "正在批量构建页面区块…",
    "canvas.getLayout": "正在读取真实布局尺寸…",
    "canvas.get_tree": "正在读取画布结构…",
    "canvas.screenshot": "正在截取画布画面…",
    "canvas.styles": "正在统计画布样式…",
    "node.create": "正在创建元素…",
    "node.update": "正在调整元素…",
    "node.delete": "正在移除元素…",
    "node.clone": "正在复制元素…",
    "node.reorder": "正在调整层叠顺序…",
    "breakpoint.grid.set": "正在显示参考线网格…",
    "breakpoint.grid.clear": "正在隐藏参考线网格…",
    "component.insert": "正在插入组件…",
    "design.applyTokens": "正在应用视觉主题…",
    "design.animate": "正在添加动效…",
    "design.plan": "正在提交设计方案…",
    "component.auto_propose": "正在扫描可复用组件…",
    "design.interaction": "正在连接交互…",
    "icon.insert": "正在放置图标…",
    "selection.set": "正在更新选择…",
    "history.undo": "正在撤销…",
    "history.redo": "正在重做…",
    "history.rollback_turn": "正在回滚本轮修改…",
    "page.create": "正在新建页面…",
    "page.rename": "正在重命名页面…",
    "page.remove": "正在删除页面…",
}


def _activity_hint(method: str, params: dict) -> list[str]:
    """返回受 tool 执行影响、应高亮的 nodeId 列表。"""
    ids = []
    nid = params.get("nodeId")
    if nid:
        ids.append(str(nid))
    pid = params.get("parentId")
    if pid:
        ids.append(str(pid))
    if method == "node.create" and "nodeId" in params:
        ids.append(str(params["nodeId"]))
    return ids


def _build_openai_tools() -> list[dict]:
    """PROTOCOL_TOOLS → OpenAI function-calling 格式。"""
    tools = []
    for t in PROTOCOL_TOOLS:
        tools.append({
            "type": "function",
            "function": {
                "name": t["name"],
                "description": t["description"],
                "parameters": t["input_schema"],
            },
        })
    return tools


def _build_system_prompt(store: Store, snapshot_brief: dict) -> str:
    """Build context with the explicit brief as the final conflict authority."""
    parts = [SYSTEM_PROMPT]

    # 可用组件库
    try:
        from src.local_framer.components import list_components as _lc
        comps = _lc()
        if comps:
            comp_lines = ["\n## AVAILABLE COMPONENTS"]
            for c in comps:
                evidence = " [requires evidenceSource]" if c.get("requiresSource") else ""
                comp_lines.append(f"- {c['id']}: {c.get('description', c['name'])}{evidence}")
            parts.append("\n".join(comp_lines))
    except Exception:
        pass

    brief = store.tree.designBrief.model_dump()
    use_repository_tokens = bool(
        isinstance(brief.get("metadata"), dict)
        and brief["metadata"].get("useRepositoryTokens") is True
    )

    # Generic repository tokens are opt-in. Injecting them after a brand brief
    # caused strong recency bias toward the editor's old blue/Inter defaults.
    tokens_path = ROOT / "design_tokens" / "tokens.json"
    try:
        if use_repository_tokens and tokens_path.exists():
            tokens = json.loads(tokens_path.read_text(encoding="utf-8"))
            tok_lines = ["\n## DESIGN TOKENS",
                         "These are the project's design tokens. Use them as your starting palette and scale.",
                         ""]
            # Colors
            c = tokens.get("colors", {})
            if isinstance(c, dict):
                dark = c.get("dark", {})
                if dark:
                    tok_lines.append("### Available dark palette (use only when the project brief calls for dark mode)")
                    tok_lines.append(f"Background: {dark.get('background')}")
                    tok_lines.append(f"Surface: {dark.get('surface')} / Surface alt: {dark.get('surfaceAlt')}")
                    tok_lines.append(f"Text primary: {dark.get('textPrimary')} / secondary: {dark.get('textSecondary')} / muted: {dark.get('textMuted')}")
                    tok_lines.append(f"Accent: {dark.get('accent')} / Accent hover: {dark.get('accentHover')}")
                    tok_lines.append(f"Border: {dark.get('borderDefault')} / subtle: {dark.get('borderSubtle')}")
                    if c.get("semantic"):
                        tok_lines.append(f"Semantic: {json.dumps(c['semantic'])}")
            elif isinstance(c, list):
                tok_lines.append(f"Colors: {', '.join(c)}")
            # Typography
            t = tokens.get("typography", {})
            if isinstance(t, dict) and t.get("scale"):
                tok_lines.append(f"\n### Typography scale (font: {t.get('fontFamily', 'Inter')})")
                for s in t["scale"]:
                    tok_lines.append(
                        f"- {s['name']}: {s['size']}px / weight {s['weight']} / "
                        f"lineHeight {s['lineHeight']} / letterSpacing {s['letterSpacing']}")
            elif isinstance(t, dict) and t.get("fontFamilies"):
                tok_lines.append(f"\n### Typography")
                tok_lines.append(f"Fonts: {', '.join(t.get('fontFamilies', []))}, "
                                 f"weights {', '.join(str(w) for w in t.get('fontWeights', []))}, "
                                 f"sizes {', '.join(str(s) for s in t.get('fontSizes', []))}")
            # Spacing
            sp = tokens.get("spacing", {})
            if isinstance(sp, dict):
                tok_lines.append(f"\n### Spacing")
                if sp.get("scale"):
                    tok_lines.append(f"Scale: {', '.join(str(s) for s in sp['scale'])}")
                tok_lines.append(f"Section padding Y: {sp.get('sectionPaddingY')}px")
                tok_lines.append(f"Content max-width: {sp.get('contentMaxWidth')}px, padding X: {sp.get('contentPaddingX')}px")
            elif isinstance(sp, list):
                tok_lines.append(f"Spacing scale: {', '.join(str(s) for s in sp)}")
            # Radius
            r = tokens.get("radius", [])
            if r:
                tok_lines.append(f"\n### Radius scale: {', '.join(str(x) for x in r)}")
            # Shadows
            sh = tokens.get("shadows", {})
            if sh:
                tok_lines.append(f"\n### Shadows")
                for k, v in sh.items():
                    tok_lines.append(f"- {k}: {v}")
            # Component specs
            comp = tokens.get("components", {})
            if comp:
                tok_lines.append(f"\n### Component specs")
                btn = comp.get("button", {})
                if btn:
                    for variant, spec in btn.items():
                        tok_lines.append(f"- button/{variant}: {json.dumps(spec)}")
            parts.append("\n".join(tok_lines))
    except Exception:
        pass

    canvas_json = {
        k: v for k, v in snapshot_brief.items()
        if k not in ("focus", "styleSummary")
    }
    parts.append("\n## CURRENT CANVAS\n" + json.dumps(canvas_json, ensure_ascii=False, default=str))

    focus_items = snapshot_brief.get("focus") or []
    if focus_items:
        focus_block = ["\n## CONTEXT FOCUS — 当前正在编辑的节点 (含完整样式/内容)"]
        for item in focus_items:
            focus_block.append(f"### {item.get('nodeId')} ({item.get('reason', '')})")
            focus_block.append(json.dumps(item.get("node", {}), ensure_ascii=False, default=str))
        parts.append("\n".join(focus_block))

    style_summary = snapshot_brief.get("styleSummary") or {}
    if style_summary.get("hasStyles"):
        style_block = [
            "\n## CURRENT CANVAS STYLE SUMMARY",
            "这是项目当前实际使用的样式统计 (频率排序)。更新或新建节点时优先复用这些值;"
            "只有在设计简报明确要求时才引入新值。",
            json.dumps(style_summary, ensure_ascii=False, default=str),
        ]
        parts.append("\n".join(style_block))

    parts.append(
        "\n## PROJECT DESIGN BRIEF - FINAL AUTHORITY\n"
        "Compile one project-specific Design Contract from this persisted brief. "
        "If any earlier recipe, example, or fallback conflicts with an explicit "
        "palette, font, radius, theme, content, reference, or constraint here, the "
        "brief wins. Do not silently add unsupported evidence or generic SaaS motifs.\n"
        + json.dumps(brief, ensure_ascii=False, default=str)
    )
    return "\n\n".join(parts)


async def _create_model_stream(create_coro: Any, *, deadline: float) -> Any:
    """Bound SDK request creation independently from the subsequent stream."""
    remaining = deadline - asyncio.get_running_loop().time()
    if remaining <= 0:
        raise AgentTimeoutError("模型本轮执行超时，请缩小生成范围后重试。")
    try:
        return await asyncio.wait_for(
            create_coro,
            timeout=min(_MODEL_CREATE_TIMEOUT, remaining),
        )
    except asyncio.TimeoutError as exc:
        raise AgentTimeoutError(
            f"模型连接超时（>{min(_MODEL_CREATE_TIMEOUT, remaining):g} 秒），请重试。"
        ) from exc


async def _iterate_model_stream(stream: Any, *, deadline: float):
    """Yield model events with first-byte, idle, and whole-round deadlines."""
    iterator = stream.__aiter__()
    first_event = True
    while True:
        remaining = deadline - asyncio.get_running_loop().time()
        if remaining <= 0:
            raise AgentTimeoutError("模型本轮执行超时，请缩小生成范围后重试。")
        event_timeout = _MODEL_FIRST_EVENT_TIMEOUT if first_event else _MODEL_STREAM_IDLE_TIMEOUT
        try:
            event = await asyncio.wait_for(
                iterator.__anext__(),
                timeout=min(event_timeout, remaining),
            )
        except StopAsyncIteration:
            return
        except asyncio.TimeoutError as exc:
            if asyncio.get_running_loop().time() >= deadline:
                message = "模型本轮执行超时，请缩小生成范围后重试。"
            elif first_event:
                message = f"模型首个响应超时（>{event_timeout:g} 秒），请重试。"
            else:
                message = f"模型响应停滞（>{event_timeout:g} 秒无新内容），请重试。"
            raise AgentTimeoutError(message) from exc
        first_event = False
        yield event


async def run_agent_turn(store: Store, ws: WebSocket, user_text: str, images: list[str] | None = None) -> None:
    """一次 agent 对话轮:streaming 工具调用 → 执行 → 结果回传 → 直到收尾。"""
    coordinator = _turn_coordinator(store)
    if coordinator.busy:
        # DA-001: 项目级回合锁 — 并发的第二个变更回合收到结构化 busy 响应,
        # 不排队、不写树。同一连接或第二个 Agent WebSocket 都无法绕过。
        await _send_agent_event(
            ws,
            "agent.busy",
            turnId=coordinator.turn_id,
            state=coordinator.state,
            text="另一个生成回合正在进行中。请等待其完成,或先停止当前回合。",
        )
        return

    turn_id = coordinator.begin()
    coordinator_token = _active_coordinator.set(coordinator)
    budget = _AgentTurnBudget(_AGENT_TURN_TIMEOUT)
    budget_token = _agent_turn_budget.set(budget)
    # 消息级回滚基线:本轮开始前拍快照,失败/不满可回滚
    store.snapshot_turn_baseline()
    turn_ok = False

    async def recover_failed_turn() -> int | None:
        """Restore the turn baseline and converge every canvas client."""
        version = store.rollback_turn()
        if version is not None:
            await _broadcast_snapshot_await(store)
        return version

    try:
        await _transition_turn(ws, "preparing", version=store.version)
        await _transition_turn(ws, "executing")
        await _run_agent_turn_inner(store, ws, user_text, images or [])
        turn_ok = True
    except AgentClientDisconnected:
        await recover_failed_turn()
        raise
    except _PlanRejected as exc:
        try:
            await recover_failed_turn()
        except Exception:
            pass
        await _transition_turn_safe(ws, "rejected", version=store.version)
        try:
            await _send_agent_event(
                ws,
                "agent.error",
                turnId=turn_id,
                text=f"方案已被拒绝,本轮修改已回滚。{exc}",
            )
        except Exception:
            pass
    except asyncio.TimeoutError:
        try:
            rolled_back = await recover_failed_turn()
        except Exception:
            rolled_back = None
        await _transition_turn_safe(
            ws,
            "rolled_back" if rolled_back is not None else "failed",
            version=store.version,
        )
        try:
            await _send_agent_event(
                ws,
                "agent.error",
                turnId=turn_id,
                text=(
                    f"本轮生成超过 {_AGENT_TURN_TIMEOUT:g} 秒，已停止。"
                    + ("本轮修改已回滚。" if rolled_back is not None else "")
                    + "请分段生成后重试。"
                ),
            )
        except Exception:
            pass
    except Exception as e:  # noqa: BLE001 — 任何异常都回传面板,不挂断连接
        if not isinstance(e, AgentTimeoutError):
            import traceback
            traceback.print_exc()
        try:
            rolled_back = await recover_failed_turn()
        except Exception:
            rolled_back = None
        await _transition_turn_safe(
            ws,
            "rolled_back" if rolled_back is not None else "failed",
            version=store.version,
        )
        try:
            prefix = "" if isinstance(e, AgentTimeoutError) else f"agent 调用失败: {type(e).__name__}: "
            await _send_agent_event(
                ws,
                "agent.error",
                turnId=turn_id,
                text=f"{prefix}{e}" + (" 本轮修改已回滚。" if rolled_back is not None else ""),
            )
        except Exception:
            pass
    finally:
        coordinator.finish()
        _active_coordinator.reset(coordinator_token)
        _agent_turn_budget.reset(budget_token)

    # 回合成功收尾后: 自动组件化提议
    if turn_ok:
        try:
            await _maybe_suggest_component(store, ws)
        except Exception:
            pass


async def _run_agent_turn_inner(store: Store, ws: WebSocket, user_text: str, images: list[str] | None = None) -> None:
    """Agent 对话轮 — 根据 LF_MODEL 选择 Anthropic 或 OpenAI 通道。"""
    model = os.environ.get("LF_MODEL", "claude-opus-5")
    has_key = bool(os.environ.get("LOCAL_FRAMER_API_KEY"))
    if not has_key:
        await _send_agent_event(
            ws,
            "agent.error",
            text="缺少 LOCAL_FRAMER_API_KEY (见 README 配置 Agent 密钥)",
        )
        return

    if model.startswith("gpt-") or model.startswith("o"):  # OpenAI 格式模型 → OpenAI 通道
        try:
            from openai import AsyncOpenAI  # noqa: F811
        except ImportError:
            await _send_agent_event(
                ws, "agent.error", text="缺少 openai SDK (pip install openai)"
            )
            return
        await _run_agent_turn_openai(store, ws, user_text, images or [])
    else:
        try:
            from anthropic import AsyncAnthropic  # noqa: F811
        except ImportError:
            await _send_agent_event(
                ws,
                "agent.error",
                text="缺少 anthropic SDK (pip install -r requirements.txt)",
            )
            return
        await _run_agent_turn_anthropic(store, ws, user_text, images or [])


def _anthropic_user_message(text: str, images: list[str]) -> dict:
    """⑬ 参考图多模态: 构造 Anthropic 格式 user 消息 (文本 + 图片)。"""
    if not images:
        return {"role": "user", "content": text}
    content: list[Any] = [{"type": "text", "text": text}]
    for image in images:
        if image.startswith("data:image/"):
            head, _, payload = image.partition(",")
            media_type = head.removeprefix("data:").split(";")[0] or "image/jpeg"
            content.append({
                "type": "image",
                "source": {"type": "base64", "media_type": media_type, "data": payload},
            })
        else:
            content.append({
                "type": "image",
                "source": {"type": "url", "url": image},
            })
    return {"role": "user", "content": content}


async def _run_agent_turn_openai(store: Store, ws: WebSocket, user_text: str, images: list[str] | None = None) -> None:
    """OpenAI 通道 (gpt-5.6-sol) — function calling + streaming。"""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=os.environ.get("LOCAL_FRAMER_API_KEY"),
        base_url=os.environ.get("LOCAL_FRAMER_BASE_URL") or None,
        timeout=_MODEL_HTTP_TIMEOUT,
        max_retries=0,
    )
    model = os.environ.get("LF_MODEL", "gpt-5.6-sol")
    # Medium is fast enough for interactive design. Empty output retries step down
    # further instead of repeatedly spending the full reasoning budget.
    reasoning_effort = os.environ.get("LF_REASONING_EFFORT", "medium")
    openai_tools = _build_openai_tools()

    snapshot_brief = _canvas_context(store)
    system_prompt = _build_system_prompt(store, snapshot_brief)

    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        _openai_user_message(user_text, images),
    ]

    def _refresh_snapshot() -> None:
        nonlocal snapshot_brief, system_prompt
        snapshot_brief = _canvas_context(store)
        system_prompt = _build_system_prompt(store, snapshot_brief)
        messages[0] = {"role": "system", "content": system_prompt}

    max_turns = 25
    consecutive_empty_rounds = 0
    image_search_count = 0
    for _turn in range(max_turns):
        round_number = _turn + 1
        await _send_agent_event(
            ws,
            "agent.activity",
            method="agent.model",
            nodeIds=[],
            hint=f"第 {round_number} 轮：正在规划下一步…",
            phase="model",
            round=round_number,
        )
        deadline = _model_round_deadline()
        stream = await _create_model_stream(
            client.chat.completions.create(
                model=model,
                max_tokens=16384,
                reasoning_effort=reasoning_effort,
                messages=messages,
                tools=openai_tools,
                stream=True,
            ),
            deadline=deadline,
        )

        text_parts: list[str] = []
        tool_calls: dict[int, dict] = {}
        finish_reason: str | None = None

        async for chunk in _iterate_model_stream(stream, deadline=deadline):
            if not chunk.choices:
                continue
            if chunk.choices[0].finish_reason:
                finish_reason = chunk.choices[0].finish_reason
            delta = chunk.choices[0].delta
            if delta is None:
                continue
            if delta.content:
                text_parts.append(delta.content)
                await _send_agent_event(ws, "agent.text", text=delta.content)
            if getattr(delta, "reasoning_content", None):
                await _send_agent_event(
                    ws, "agent.thinking", text=delta.reasoning_content
                )
            if delta.tool_calls:
                for tc in delta.tool_calls:
                    idx = tc.index
                    if idx not in tool_calls:
                        tool_calls[idx] = {"id": "", "name": "", "arguments": ""}
                    if tc.id:
                        tool_calls[idx]["id"] = tc.id
                    if tc.function:
                        if tc.function.name:
                            tool_calls[idx]["name"] += tc.function.name
                        if tc.function.arguments:
                            tool_calls[idx]["arguments"] += tc.function.arguments

        if tool_calls:
            consecutive_empty_rounds = 0
            assistant_content = "".join(text_parts) or None
            assistant_tool_calls: list[dict] = []
            tool_messages: list[dict] = []
            pending_answer: str | None = None

            for idx in sorted(tool_calls.keys()):
                tc = tool_calls[idx]
                api_name = tc["name"]
                method = API_TO_METHOD.get(api_name, api_name)
                try:
                    params = json.loads(tc["arguments"]) if tc["arguments"] else {}
                except json.JSONDecodeError:
                    params = {}

                assistant_tool_calls.append({
                    "id": tc["id"],
                    "type": "function",
                    "function": {"name": api_name, "arguments": tc["arguments"]},
                })

                # 广播 activity 事件
                activity_hint = _activity_hint(method, params)
                await _send_agent_event(
                    ws,
                    "agent.activity",
                    method=method,
                    nodeIds=activity_hint,
                    hint=_ACTIVITY_LABELS.get(method, method),
                    phase="tool",
                    round=round_number,
                )

                try:
                    version_before = store.version
                    if method == "assets.searchImages" and image_search_count >= 2:
                        result = {
                            "query": params.get("query", ""),
                            "images": [],
                            "searchBudgetExhausted": True,
                            "instruction": "Use an earlier result or continue building without another search.",
                        }
                    else:
                        result = await _execute_command(store, method, params)
                        if method == "assets.searchImages":
                            image_search_count += 1
                    if store.version != version_before:
                        await _broadcast_tree_change_await(
                            store,
                            method,
                            params,
                            result,
                            base_version=version_before,
                        )
                    await _send_agent_event(
                        ws,
                        "agent.tool",
                        method=method,
                        params=params,
                        result=_panel_tool_result(method, result),
                        round=round_number,
                    )

                    # --- design.plan (Plan mode): 广播方案, 等待用户接受/拒绝 ---
                    if method == "design.plan" and isinstance(result, dict) and result.get("action") == "plan":
                        plan = result.get("plan", {})
                        await _receive_plan_decision(ws, plan)
                        result = {
                            "action": "plan",
                            "plan": plan,
                            "confirmed": True,
                            "note": "用户已接受该方案,现在按方案步骤继续执行。",
                        }

                    # --- design.askUser ---
                    if isinstance(result, dict) and result.get("action") == "askUser":
                        await _send_agent_event(
                            ws,
                            "agent.askUser",
                            question=result.get("question", ""),
                            options=result.get("options", []),
                        )
                        pending_answer = await _receive_agent_answer(ws)

                    tool_messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": _openai_tool_content(method, result),
                    })
                except CommandError as e:
                    await _send_agent_event(
                        ws,
                        "agent.toolError",
                        method=method,
                        params=params,
                        message=e.message,
                        round=round_number,
                    )
                    tool_messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": f"命令失败: {e.message}",
                    })

            _refresh_snapshot()

            assistant_msg: dict = {"role": "assistant", "content": assistant_content}
            if assistant_tool_calls:
                assistant_msg["tool_calls"] = assistant_tool_calls
            messages.append(assistant_msg)
            messages.extend(tool_messages)

            if pending_answer:
                messages.append({"role": "user", "content": f"[用户回答] {pending_answer}"})
            continue

        # 无工具调用 → 收尾;若推理吞掉全部预算产生空输出则提示重试
        final_text = "".join(text_parts)
        if not final_text and not tool_calls:
            consecutive_empty_rounds += 1
            if reasoning_effort in {"high", "xhigh"}:
                reasoning_effort = "medium"
            elif reasoning_effort == "medium":
                reasoning_effort = "low"
            if consecutive_empty_rounds >= 3:
                raise AgentTimeoutError(
                    "模型连续三轮未产生工具调用，已停止空转。请直接重试当前生成请求。"
                )
            if finish_reason == "length":
                messages.append({"role": "user",
                                 "content": "[上一轮推理耗尽输出预算。推理强度已自动降低。现在必须直接调用写工具，不要重复计划或搜索。]"})
            else:
                messages.append({"role": "user",
                                 "content": "[上一轮没有输出。现在必须直接调用写工具，不要重复计划或搜索。]"})
            continue  # 空输出重试,由 max_turns 兜底
        messages.append({"role": "assistant", "content": final_text})
        await _transition_turn(ws, "review_ready", version=store.version)
        await _send_agent_event(
            ws,
            "agent.done",
            text=final_text,
            version=store.version,
            turnId=_active_turn_id(),
        )
        return

    await _transition_turn(ws, "review_ready", version=store.version)
    await _send_agent_event(
        ws,
        "agent.done",
        text="已达最大生成轮数,请缩小改动范围。",
        version=store.version,
        turnId=_active_turn_id(),
    )


def _openai_user_message(text: str, images: list[str]) -> dict:
    """⑬ 参考图多模态: 构造 OpenAI 格式 user 消息 (文本 + 图片)。"""
    if not images:
        return {"role": "user", "content": text}
    content: list[Any] = [{"type": "text", "text": text}]
    for image in images:
        content.append({"type": "image_url", "image_url": {"url": image}})
    return {"role": "user", "content": content}


async def _run_agent_turn_anthropic(store: Store, ws: WebSocket, user_text: str, images: list[str] | None = None) -> None:
    """Anthropic 通道 (claude-opus-4-8 / claude-opus-5)。"""
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(
        api_key=os.environ.get("LOCAL_FRAMER_API_KEY"),
        base_url=os.environ.get("LOCAL_FRAMER_BASE_URL") or None,
        timeout=_MODEL_HTTP_TIMEOUT,
        max_retries=0,
    )
    model = os.environ.get("LF_MODEL", "claude-opus-5")
    messages: list[dict] = [
        _anthropic_user_message(user_text, images),
    ]

    # 无状态代理:每次先把当前画布发给模型,让它有上下文
    snapshot_brief = _canvas_context(store)
    system_context = _build_system_prompt(store, snapshot_brief)

    def _refresh_snapshot() -> None:
        nonlocal snapshot_brief, system_context
        snapshot_brief = _canvas_context(store)
        system_context = _build_system_prompt(store, snapshot_brief)

    max_turns = 25
    consecutive_empty_rounds = 0
    image_search_count = 0
    for _turn in range(max_turns):
        round_number = _turn + 1
        await _send_agent_event(
            ws,
            "agent.activity",
            method="agent.model",
            nodeIds=[],
            hint=f"第 {round_number} 轮：正在规划下一步…",
            phase="model",
            round=round_number,
        )
        deadline = _model_round_deadline()
        stream = await _create_model_stream(
            client.messages.create(
                model=model,
                max_tokens=8192,
                thinking={"type": "enabled", "budget_tokens": 2048},
                system=system_context,
                tools=PROTOCOL_TOOLS,
                messages=messages,
                stream=True,
            ),
            deadline=deadline,
        )

        text_parts: list[str] = []
        tool_inputs: dict[int, dict] = {}
        async for event in _iterate_model_stream(stream, deadline=deadline):
            if event.type == "content_block_delta":
                if event.delta.type == "text_delta":
                    text_parts.append(event.delta.text)
                    await _send_agent_event(ws, "agent.text", text=event.delta.text)
                elif event.delta.type == "input_json_delta":
                    tool_inputs.setdefault(
                        event.index,
                        {"partial": "", "name": "", "index": event.index},
                    )["partial"] += event.delta.partial_json
                elif event.delta.type == "thinking_delta":
                    await _send_agent_event(
                        ws, "agent.thinking", text=event.delta.thinking
                    )
                elif event.delta.type == "signature_delta":
                    pass  # signature is internal, don't stream
            elif event.type == "content_block_start":
                block = event.content_block
                if block.type == "tool_use":
                    tool_inputs[event.index] = {
                        "partial": "", "name": block.name, "index": event.index,
                    }
                # thinking / redacted_thinking / text — skip

            elif event.type == "content_block_stop":
                pass  # end of one content block

        # 组织消息:文本 + 工具调用
        content: list[dict] = []
        tool_blocks: list[tuple[int, str, dict]] = []
        # 保留 api_name 映射 (回填消息必须用 API-safe 名)
        info_for_index: dict[int, dict] = dict(tool_inputs)
        for index, info in sorted(tool_inputs.items()):
            try:
                params = json.loads(info["partial"]) if info["partial"] else {}
            except json.JSONDecodeError:
                params = {}
            method = API_TO_METHOD.get(info["name"], info["name"])  # _ → .
            info_for_index[index]["api_name"] = info["name"]  # 保存原始 API-safe 名:回填用
            tool_blocks.append((index, method, params))

        if tool_blocks:
            consecutive_empty_rounds = 0
            # assistant 消息:文本 + tool_use 块
            assistant_content: list[dict] = []
            # user 消息:tool_result 块 (Anthropic 协议要求 tool_result 在 user role)
            user_content: list[dict] = []
            # design.askUser 暂停后收集的用户回答(下一轮作为 user 消息注入)
            pending_answer: str | None = None
            for index, name, params in tool_blocks:
                api_name = info_for_index.get(index, {}).get("api_name", name)
                assistant_content.append({
                    "type": "tool_use",
                    "id": f"tool_{index}",
                    "name": api_name,
                    "input": params,
                })
                try:
                    # 广播 activity 事件 — 画布高亮受影响的节点
                    activity_hint = _activity_hint(name, params)
                    await _send_agent_event(
                        ws,
                        "agent.activity",
                        method=name,
                        nodeIds=activity_hint,
                        hint=_ACTIVITY_LABELS.get(name, name),
                        phase="tool",
                        round=round_number,
                    )
                    version_before = store.version
                    if name == "assets.searchImages" and image_search_count >= 2:
                        result = {
                            "query": params.get("query", ""),
                            "images": [],
                            "searchBudgetExhausted": True,
                            "instruction": "Use an earlier result or continue building without another search.",
                        }
                    else:
                        result = await _execute_command(store, name, params)
                        if name == "assets.searchImages":
                            image_search_count += 1
                    if store.version != version_before:
                        await _broadcast_tree_change_await(
                            store,
                            name,
                            params,
                            result,
                            base_version=version_before,
                        )
                    await _send_agent_event(
                        ws,
                        "agent.tool",
                        method=name,
                        params=params,
                        result=_panel_tool_result(name, result),
                        round=round_number,
                    )
                    # --- design.plan (Plan mode): 广播方案, 等待用户接受/拒绝 ---
                    if name == "design.plan" and isinstance(result, dict) and result.get("action") == "plan":
                        plan = result.get("plan", {})
                        await _receive_plan_decision(ws, plan)
                        result = {
                            "action": "plan",
                            "plan": plan,
                            "confirmed": True,
                            "note": "用户已接受该方案,现在按方案步骤继续执行。",
                        }

                    # --- design.askUser: 暂停,发事件,等用户回答 ---
                    if isinstance(result, dict) and result.get("action") == "askUser":
                        await _send_agent_event(
                            ws,
                            "agent.askUser",
                            question=result.get("question", ""),
                            options=result.get("options", []),
                        )
                        pending_answer = await _receive_agent_answer(ws)
                    user_content.append({
                        "type": "tool_result",
                        "tool_use_id": f"tool_{index}",
                        "content": _anthropic_tool_content(name, result),
                    })
                except CommandError as e:
                    await _send_agent_event(
                        ws,
                        "agent.toolError",
                        method=name,
                        params=params,
                        message=e.message,
                        round=round_number,
                    )
                    user_content.append({
                        "type": "tool_result",
                        "tool_use_id": f"tool_{index}",
                        "is_error": True,
                        "content": f"命令失败: {e.message}",
                    })
            # 工具全部执行完后再刷新 snapshot,确保下一轮看到最新状态
            _refresh_snapshot()
            text_blob = "".join(text_parts)
            if text_blob:
                assistant_content.insert(0, {"type": "text", "text": text_blob})
            messages.append({"role": "assistant", "content": assistant_content})
            messages.append({"role": "user", "content": user_content})
            if pending_answer:
                # 用户回答作为独立 user 消息注入,模型在下一轮看到问题+回答
                messages.append({"role": "user", "content": f"[用户回答] {pending_answer}"})
            continue  # 下一轮:继续 agent

        # 无工具调用 → 收尾
        final_text = "".join(text_parts)
        if not final_text:
            consecutive_empty_rounds += 1
            if consecutive_empty_rounds >= 3:
                raise AgentTimeoutError(
                    "模型连续三轮未产生工具调用，已停止空转。请直接重试当前生成请求。"
                )
            retry_instruction = (
                "[上一轮没有输出。现在必须直接调用写工具或给出简洁结论，不要重复计划。]"
            )
            previous_content = messages[-1].get("content") if messages else None
            if messages and messages[-1].get("role") == "user" and isinstance(previous_content, str):
                messages[-1]["content"] = f"{previous_content}\n{retry_instruction}"
            elif messages and messages[-1].get("role") == "user" and isinstance(previous_content, list):
                previous_content.append({"type": "text", "text": retry_instruction})
            else:
                messages.append({"role": "user", "content": retry_instruction})
            continue
        messages.append({"role": "assistant", "content": final_text})
        await _transition_turn(ws, "review_ready", version=store.version)
        await _send_agent_event(
            ws,
            "agent.done",
            text=final_text,
            version=store.version,
            turnId=_active_turn_id(),
        )
        return

    await _transition_turn(ws, "review_ready", version=store.version)
    await _send_agent_event(
        ws,
        "agent.done",
        text="已达最大生成轮数,请缩小改动范围。",
        version=store.version,
        turnId=_active_turn_id(),
    )


# ---------------------------------------------------------------- 静态托管

@app.get("/api/methods")
async def methods_list():
    return {"methods": methods()}


# ------------------------------------------------------------ CMS 真实运行时
# ⑯: CMS 数据以 HTTP API 对外提供 (真实运行时): 外部客户端可直接读写集合/条目,
# 与画布共享同一 Store, 变更通过 store.apply 原子提交并广播 tree 事件。

@app.get("/cms/collections")
def cms_collections_runtime():
    store = get_store()
    return {"collections": [c.model_dump() for c in store.tree.collections]}


@app.get("/cms/{collection_id}")
def cms_collection_runtime(collection_id: str):
    store = get_store()
    collection = next(
        (c for c in store.tree.collections if c.id == collection_id or c.name == collection_id),
        None,
    )
    if collection is None:
        raise HTTPException(404, f"CMS collection 不存在: {collection_id}")
    return {
        "id": collection.id,
        "name": collection.name,
        "variables": [v.model_dump() for v in collection.variables],
        "items": [item.model_dump() for item in collection.items],
    }


@app.post("/cms/{collection_id}")
def cms_upsert_item_runtime(collection_id: str, payload: dict):
    store = get_store()
    try:
        result = execute(store, "cms.item.upsert", {
            "collection": collection_id,
            "itemId": payload.get("id"),
            "values": payload.get("values") or {},
            "slug": payload.get("slug"),
        })
    except CommandError as exc:
        raise HTTPException(400, str(exc)) from exc
    return {"ok": True, **result}


@app.delete("/cms/{collection_id}/{item_id}")
def cms_delete_item_runtime(collection_id: str, item_id: str):
    store = get_store()
    collection = next(
        (c for c in store.tree.collections if c.id == collection_id or c.name == collection_id),
        None,
    )
    if collection is None:
        raise HTTPException(404, f"CMS collection 不存在: {collection_id}")

    def mutate(tree: NodeTree) -> None:
        target = next(c for c in tree.collections if c.id == collection.id)
        target.items = [item for item in target.items if item.id != item_id]

    version = store.apply(mutate)
    return {"ok": True, "version": version}


_dist = ROOT / "canvas" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="static")
