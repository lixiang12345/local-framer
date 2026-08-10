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
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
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


def get_store() -> Store:
    global _store
    if _store is None:
        path = os.environ.get("LF_STATE", str(DEFAULT_STATE))
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        _store = Store(data)
    return _store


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
        result = execute(store, body.method, body.params)
        coro = _broadcast_snapshot(store)
        if coro:
            await coro
        return {"ok": True, "result": result, "version": store.version}
    except CommandError as e:
        return {"ok": False, "error": {"code": e.code, "message": e.message}}


# ---------------------------------------------------------------- 广播

def _broadcast_snapshot(store: Store, skip: WebSocket | None = None) -> asyncio.Task | None:
    """Schedule a non-blocking broadcast. Returns the gather Task or None."""
    payload = json.dumps({
        "event": "tree.snapshot",
        "root": store.snapshot()["root"],
        "version": store.version,
        "breakpoints": [b.model_dump() for b in store.tree.breakpoints],
        "activeBreakpoint": store.tree.activeBreakpoint,
    }, ensure_ascii=False)

    async def _send(ws: WebSocket):
        try:
            await ws.send_text(payload)
        except Exception:
            _canvas_sockets.discard(ws)

    targets = [ws for ws in _canvas_sockets if ws is not skip]
    if not targets:
        return None
    # Return the gather coroutine — caller can choose fire-and-forget (create_task) or await directly
    return asyncio.gather(*[_send(ws) for ws in targets], return_exceptions=True)


async def _broadcast_snapshot_await(store: Store, skip: WebSocket | None = None) -> None:
    """Blocking broadcast — waits until all clients receive the snapshot. Use in agent loop."""
    coro = _broadcast_snapshot(store, skip)
    if coro:
        await coro


def _broadcast_agent(event: str, **data: Any) -> None:
    payload = json.dumps({"event": event, **data}, ensure_ascii=False)

    async def _send(ws: WebSocket):
        try:
            await ws.send_text(payload)
        except Exception:
            _canvas_sockets.discard(ws)

    for ws in list(_canvas_sockets):
        asyncio.create_task(_send(ws))


# ---------------------------------------------------------------- WS: 画布

@app.websocket("/ws/canvas")
async def ws_canvas(ws: WebSocket):
    await ws.accept()
    _canvas_sockets.add(ws)
    store = get_store()
    # 握手:发送当前快照
    await ws.send_text(json.dumps({
        "event": "tree.snapshot", "root": store.snapshot()["root"],
        "version": store.version,
        "breakpoints": [b.model_dump() for b in store.tree.breakpoints],
        "activeBreakpoint": store.tree.activeBreakpoint,
    }, ensure_ascii=False))
    try:
        while True:
            msg = json.loads(await ws.receive_text())
            if msg.get("method"):
                try:
                    result = execute(store, msg["method"], msg.get("params") or {})
                    coro = _broadcast_snapshot(store, skip=ws)
                    if coro:
                        await coro
                    await ws.send_text(json.dumps(
                        {"jsonrpc": "2.0", "id": msg.get("id"), "result": result},
                        ensure_ascii=False))
                except CommandError as e:
                    await ws.send_text(json.dumps({
                        "jsonrpc": "2.0", "id": msg.get("id"),
                        "error": {"code": e.code, "message": e.message},
                    }, ensure_ascii=False))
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
            await run_agent_turn(store, ws, msg.get("text", ""))
    except WebSocketDisconnect:
        pass


def _tree_outline(node: dict, depth: int = 0) -> dict:
    """节点树骨架摘要:只保留 id/name/type/children(截断),不超过 ~1500 chars。"""
    MAX_CHILDREN = 6
    MAX_DEPTH = 2
    outline: dict[str, Any] = {"id": node["id"], "name": node.get("name", ""), "type": node.get("type", "")}
    children = node.get("children", [])
    if children and depth < MAX_DEPTH:
        trimmed = children[:MAX_CHILDREN]
        outline["children"] = [_tree_outline(c, depth + 1) for c in trimmed]
        if len(children) > MAX_CHILDREN:
            outline["children"].append({"_more": len(children) - MAX_CHILDREN})
    elif children:
        outline["childCount"] = len(children)
    return outline


def _trim_tool_result(method: str, result: Any) -> str:
    """对 get_tree 类大 payload 工具结果截断。"""
    text = json.dumps(result, ensure_ascii=False, default=str)
    if method in ("canvas.get_tree", "component.list", "breakpoint.list"):
        return text[:4000]
    if method == "canvas.get_node":
        return text[:2000]
    return text[:8000]


_ACTIVITY_LABELS = {
    "node.create": "Creating element...",
    "node.update": "Adjusting...",
    "node.delete": "Removing element...",
    "node.clone": "Duplicating...",
    "component.insert": "Inserting component...",
    "design.applyTokens": "Applying theme...",
    "design.animate": "Adding animation...",
    "design.interaction": "Wiring interaction...",
    "icon.insert": "Placing icon...",
    "selection.set": "Selecting...",
    "history.undo": "Undoing...",
    "history.redo": "Redoing...",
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
    """构建 system prompt: base prompt + 组件库 + 设计 tokens + 树 outline。"""
    parts = [SYSTEM_PROMPT]

    # 可用组件库
    try:
        from src.local_framer.components import list_components as _lc
        comps = _lc()
        if comps:
            comp_lines = ["\n## AVAILABLE COMPONENTS"]
            for c in comps:
                comp_lines.append(f"- {c['id']}: {c.get('description', c['name'])}")
            parts.append("\n".join(comp_lines))
    except Exception:
        pass

    # 设计 tokens
    tokens_path = ROOT / "design_tokens" / "tokens.json"
    try:
        if tokens_path.exists():
            tokens = json.loads(tokens_path.read_text(encoding="utf-8"))
            tok_lines = ["\n## DESIGN TOKENS",
                         "These are the project's design tokens. Use them as your starting palette and scale.",
                         ""]
            # Colors
            c = tokens.get("colors", {})
            if isinstance(c, dict):
                dark = c.get("dark", {})
                if dark:
                    tok_lines.append("### Dark mode palette (active)")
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

    # 画布树
    parts.append("\n## CURRENT CANVAS\n" + json.dumps(snapshot_brief, ensure_ascii=False, default=str))
    return "\n\n".join(parts)


async def run_agent_turn(store: Store, ws: WebSocket, user_text: str) -> None:
    """一次 agent 对话轮:streaming 工具调用 → 执行 → 结果回传 → 直到收尾。"""
    try:
        await _run_agent_turn_inner(store, ws, user_text)
    except Exception as e:  # noqa: BLE001 — 任何异常都回传面板,不挂断连接
        import traceback
        traceback.print_exc()
        try:
            await ws.send_text(json.dumps(
                {"event": "agent.error", "text": f"agent 调用失败: {type(e).__name__}: {e}"},
                ensure_ascii=False))
        except Exception:
            pass


async def _run_agent_turn_inner(store: Store, ws: WebSocket, user_text: str) -> None:
    """Agent 对话轮 — 根据 LF_MODEL 选择 Anthropic 或 OpenAI 通道。"""
    model = os.environ.get("LF_MODEL", "claude-opus-5")
    has_key = bool(os.environ.get("LOCAL_FRAMER_API_KEY"))
    if not has_key:
        await ws.send_text(json.dumps(
            {"event": "agent.error",
             "text": "缺少 LOCAL_FRAMER_API_KEY (见 README 配置 Agent 密钥)"},
            ensure_ascii=False))
        return

    if model.startswith("gpt-") or model.startswith("o"):  # OpenAI 格式模型 → OpenAI 通道
        try:
            from openai import AsyncOpenAI  # noqa: F811
        except ImportError:
            await ws.send_text(json.dumps(
                {"event": "agent.error", "text": "缺少 openai SDK (pip install openai)"},
                ensure_ascii=False))
            return
        await _run_agent_turn_openai(store, ws, user_text)
    else:
        try:
            from anthropic import AsyncAnthropic  # noqa: F811
        except ImportError:
            await ws.send_text(json.dumps(
                {"event": "agent.error", "text": "缺少 anthropic SDK (pip install -r requirements.txt)"},
                ensure_ascii=False))
            return
        await _run_agent_turn_anthropic(store, ws, user_text)


async def _run_agent_turn_openai(store: Store, ws: WebSocket, user_text: str) -> None:
    """OpenAI 通道 (gpt-5.6-sol) — function calling + streaming。"""
    from openai import AsyncOpenAI

    client = AsyncOpenAI(
        api_key=os.environ.get("LOCAL_FRAMER_API_KEY"),
        base_url=os.environ.get("LOCAL_FRAMER_BASE_URL") or None,
    )
    model = os.environ.get("LF_MODEL", "gpt-5.6-sol")
    # 推理强度:low | medium | high | xhigh (Codex 端点支持 xhigh)
    reasoning_effort = os.environ.get("LF_REASONING_EFFORT", "xhigh")
    openai_tools = _build_openai_tools()

    snapshot = store.snapshot()
    snapshot_brief: dict = {"root": _tree_outline(snapshot["root"])}
    system_prompt = _build_system_prompt(store, snapshot_brief)

    messages: list[dict] = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": user_text},
    ]

    def _refresh_snapshot() -> None:
        nonlocal snapshot_brief, system_prompt
        s = store.snapshot()
        snapshot_brief = {"root": _tree_outline(s["root"])}
        system_prompt = _build_system_prompt(store, snapshot_brief)
        messages[0] = {"role": "system", "content": system_prompt}

    max_turns = 25
    for _turn in range(max_turns):
        stream = await client.chat.completions.create(
            model=model,
            max_tokens=8192,
            reasoning_effort=reasoning_effort,
            messages=messages,
            tools=openai_tools,
            stream=True,
        )

        text_parts: list[str] = []
        tool_calls: dict[int, dict] = {}
        finish_reason: str | None = None

        async for chunk in stream:
            if not chunk.choices:
                continue
            if chunk.choices[0].finish_reason:
                finish_reason = chunk.choices[0].finish_reason
            delta = chunk.choices[0].delta
            if delta is None:
                continue
            if delta.content:
                text_parts.append(delta.content)
                await ws.send_text(json.dumps(
                    {"event": "agent.text", "text": delta.content}, ensure_ascii=False))
            if getattr(delta, "reasoning_content", None):
                await ws.send_text(json.dumps(
                    {"event": "agent.thinking", "text": delta.reasoning_content}, ensure_ascii=False))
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
            assistant_content = "".join(text_parts) or None
            assistant_tool_calls: list[dict] = []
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
                await ws.send_text(json.dumps(
                    {"event": "agent.activity", "method": method, "nodeIds": activity_hint,
                     "hint": _ACTIVITY_LABELS.get(method, method)}, ensure_ascii=False))
                await asyncio.sleep(0.15)

                try:
                    result = execute(store, method, params)
                    await _broadcast_snapshot_await(store)
                    await ws.send_text(json.dumps(
                        {"event": "agent.tool", "method": method, "params": params,
                         "result": result}, ensure_ascii=False))

                    # --- design.askUser ---
                    if isinstance(result, dict) and result.get("action") == "askUser":
                        await ws.send_text(json.dumps(
                            {"event": "agent.askUser",
                             "question": result.get("question", ""),
                             "options": result.get("options", [])},
                            ensure_ascii=False))
                        while True:
                            reply = json.loads(await ws.receive_text())
                            if reply.get("type") == "answer":
                                pending_answer = reply.get("text", "")
                                break

                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": _trim_tool_result(method, result),
                    })
                except CommandError as e:
                    messages.append({
                        "role": "tool",
                        "tool_call_id": tc["id"],
                        "content": f"命令失败: {e.message}",
                    })

            _refresh_snapshot()

            assistant_msg: dict = {"role": "assistant", "content": assistant_content}
            if assistant_tool_calls:
                assistant_msg["tool_calls"] = assistant_tool_calls
            messages.append(assistant_msg)

            if pending_answer:
                messages.append({"role": "user", "content": f"[用户回答] {pending_answer}"})
            continue

        # 无工具调用 → 收尾;若推理吞掉全部预算产生空输出则提示重试
        final_text = "".join(text_parts)
        if not final_text and not tool_calls:
            if finish_reason == "length":
                messages.append({"role": "user",
                                 "content": "[上一轮推理耗尽输出预算,未产生任何结果。请直接调用工具或给出简洁结论,不要再长篇思考。]"})
            else:
                messages.append({"role": "user",
                                 "content": "[你上一轮未输出任何内容,请直接回复或调用工具。]"})
            continue  # 空输出重试,由 max_turns 兜底
        messages.append({"role": "assistant", "content": final_text})
        await ws.send_text(json.dumps(
            {"event": "agent.done", "text": final_text, "version": store.version},
            ensure_ascii=False))
        return

    await ws.send_text(json.dumps(
        {"event": "agent.done", "text": "已达最大生成轮数,请缩小改动范围。",
         "version": store.version}, ensure_ascii=False))


async def _run_agent_turn_anthropic(store: Store, ws: WebSocket, user_text: str) -> None:
    """Anthropic 通道 (claude-opus-4-8 / claude-opus-5)。"""
    from anthropic import AsyncAnthropic

    client = AsyncAnthropic(
        api_key=os.environ.get("LOCAL_FRAMER_API_KEY"),
        base_url=os.environ.get("LOCAL_FRAMER_BASE_URL") or None,
    )
    model = os.environ.get("LF_MODEL", "claude-opus-5")
    messages: list[dict] = [
        {"role": "user", "content": user_text},
    ]

    # 无状态代理:每次先把当前画布发给模型,让它有上下文
    snapshot = store.snapshot()
    snapshot_brief: dict = {"root": _tree_outline(snapshot["root"])}
    system_context = _build_system_prompt(store, snapshot_brief)

    def _refresh_snapshot() -> None:
        nonlocal snapshot_brief, system_context
        s = store.snapshot()
        snapshot_brief = {"root": _tree_outline(s["root"])}
        system_context = _build_system_prompt(store, snapshot_brief)

    max_turns = 25
    for _turn in range(max_turns):
        stream = await client.messages.create(
            model=model,
            max_tokens=8192,
            thinking={"type": "enabled", "budget_tokens": 2048},
            system=system_context,
            tools=PROTOCOL_TOOLS,
            messages=messages,
            stream=True,
        )

        text_parts: list[str] = []
        tool_inputs: dict[int, dict] = {}
        async for event in stream:
            if event.type == "content_block_delta":
                if event.delta.type == "text_delta":
                    text_parts.append(event.delta.text)
                    await ws.send_text(json.dumps(
                        {"event": "agent.text", "text": event.delta.text}, ensure_ascii=False))
                elif event.delta.type == "input_json_delta":
                    tool_inputs.setdefault(
                        event.index,
                        {"partial": "", "name": "", "index": event.index},
                    )["partial"] += event.delta.partial_json
                elif event.delta.type == "thinking_delta":
                    await ws.send_text(json.dumps(
                        {"event": "agent.thinking", "text": event.delta.thinking}, ensure_ascii=False))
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
                    await ws.send_text(json.dumps(
                        {"event": "agent.activity", "method": name, "nodeIds": activity_hint,
                         "hint": _ACTIVITY_LABELS.get(name, name)}, ensure_ascii=False))
                    # 短暂延迟让画布渲染高亮 (200ms)
                    await asyncio.sleep(0.15)
                    result = execute(store, name, params)
                    await _broadcast_snapshot_await(store)
                    await ws.send_text(json.dumps(
                        {"event": "agent.tool", "method": name, "params": params,
                         "result": result}, ensure_ascii=False))
                    # --- design.askUser: 暂停,发事件,等用户回答 ---
                    if isinstance(result, dict) and result.get("action") == "askUser":
                        await ws.send_text(json.dumps(
                            {"event": "agent.askUser",
                             "question": result.get("question", ""),
                             "options": result.get("options", [])},
                            ensure_ascii=False))
                        while True:
                            reply = json.loads(await ws.receive_text())
                            if reply.get("type") == "answer":
                                pending_answer = reply.get("text", "")
                                break
                    user_content.append({
                        "type": "tool_result",
                        "tool_use_id": f"tool_{index}",
                        "content": _trim_tool_result(name, result),
                    })
                except CommandError as e:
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
        messages.append({"role": "assistant", "content": final_text})
        await ws.send_text(json.dumps(
            {"event": "agent.done", "text": final_text, "version": store.version},
            ensure_ascii=False))
        return

    await ws.send_text(json.dumps(
        {"event": "agent.done", "text": "已达最大生成轮数,请缩小改动范围。",
         "version": store.version}, ensure_ascii=False))


# ---------------------------------------------------------------- 静态托管

@app.get("/api/methods")
async def methods_list():
    return {"methods": methods()}


_dist = ROOT / "canvas" / "dist"
if _dist.exists():
    app.mount("/", StaticFiles(directory=str(_dist), html=True), name="static")
