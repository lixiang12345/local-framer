"""M4a agent 闭环测试:用假 LLM 流验证 工具调用→执行→广播→收尾。"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import anthropic  # noqa: E402
from src.local_framer.models import NodeTree  # noqa: E402
from src.local_framer.store import Store  # noqa: E402

# ---------------------------------------------------------------- 假 LLM

class FakeStream:
    def __init__(self, events):
        self._events = events

    def __aiter__(self):
        return self

    async def __anext__(self):
        try:
            return self._events.pop(0)
        except IndexError:
            raise StopAsyncIteration


def ev_text(text):
    return type("E", (), {"type": "content_block_delta",
                          "delta": type("D", (), {"type": "text_delta", "text": text})})()


def ev_tool_start(name, index):
    return type("E", (), {"type": "content_block_start", "index": index,
                          "content_block": type("B", (), {"type": "tool_use", "name": name})})()


def ev_tool_json(fragment, index):
    return type("E", (), {"type": "content_block_delta", "index": index,
                          "delta": type("D", (), {"type": "input_json_delta", "partial_json": fragment})})()


class FakeMessages:
    def __init__(self, streams):
        self._streams = list(streams)
        self.calls = []

    async def create(self, **kwargs):
        # 深拷贝消息快照:断言"模型当时收到什么"不随后续循环变化
        import copy
        self.calls.append({**kwargs, "messages": copy.deepcopy(kwargs["messages"])})
        return FakeStream(self._streams.pop(0) if self._streams else [])


class FakeAnthropic:
    def __init__(self, streams):
        self.messages = FakeMessages(streams)


class FakeWS:
    def __init__(self):
        self.sent: list[dict] = []

    async def send_text(self, text: str):
        self.sent.append(json.loads(text))


# ---------------------------------------------------------------- 测试

@pytest.fixture()
def store():
    data = json.loads((ROOT / "canvas" / "state.json").read_text(encoding="utf-8"))
    return Store(NodeTree.model_validate(data))


def _patch(streams):
    fake = FakeAnthropic(streams)
    def build_client(**kwargs):
        fake.client_kwargs = kwargs
        return fake

    anthropic.AsyncAnthropic = build_client
    return fake


def test_agent_loop_executes_tools_and_finishes(store, monkeypatch):
    from server.main import _run_agent_turn_inner

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    streams = [
        [  # 第一轮: design plan text + node.create 工具调用
            ev_text("Plan: create a single button with dark fill."),
            ev_tool_start("node.create", 1),
            ev_tool_json('{"type":"Frame",', 1),
            ev_tool_json('"props":{"name":"NewBtn","style":{"fill":"#123456"}}}', 1),
        ],
        [  # 第二轮: 收尾文本
            ev_text("Done. Button created."),
        ],
    ]
    fake = _patch(streams)
    ws = FakeWS()

    import asyncio
    asyncio.run(_run_agent_turn_inner(store, ws, "add a button"))

    events = [s["event"] for s in ws.sent]
    assert "agent.text" in events
    assert "agent.tool" in events
    assert "agent.done" in events

    # 工具调用的协议命令确实执行了:树里出现新节点
    new_nodes = [n for n in _walk(store.tree.root) if n.name == "NewBtn"]
    assert len(new_nodes) == 1
    assert new_nodes[0].style.fill == "#123456"

    # 模型确实收到过工具结果 (第二轮消息的倒数第二条应该是 user role 的 tool_result)
    second_call = fake.messages.calls[1]
    # assistant 消息（带 tool_use）后紧跟 user 消息（带 tool_result）
    messages = second_call["messages"]
    tool_result_msg = messages[-1]
    assert tool_result_msg["role"] == "user"
    assert any(b.get("type") == "tool_result" for b in tool_result_msg["content"])
    assert fake.client_kwargs["timeout"] > 0
    assert fake.client_kwargs["max_retries"] == 0


def test_agent_streams_tool_command_errors_before_recovery(store, monkeypatch):
    from server.main import _run_agent_turn_inner

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    streams = [
        [
            ev_tool_start("node_update", 1),
            ev_tool_json('{"nodeId":"missing","props":{"content":"x"}}', 1),
        ],
        [ev_text("Recovered after the invalid update.")],
    ]
    _patch(streams)
    ws = FakeWS()

    import asyncio
    asyncio.run(_run_agent_turn_inner(store, ws, "update the missing node"))

    error = next(event for event in ws.sent if event["event"] == "agent.toolError")
    assert error["method"] == "node.update"
    assert "不存在" in error["message"]
    assert ws.sent[-1]["event"] == "agent.done"


def test_agent_error_reports_without_crashing(store, monkeypatch):
    from server.main import run_agent_turn

    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    anthropic.AsyncAnthropic = lambda **kw: (_ for _ in ()).throw(
        anthropic.PermissionDeniedError("blocked"))

    ws = FakeWS()
    import asyncio
    asyncio.run(run_agent_turn(store, ws, "test"))
    assert any(s["event"] == "agent.error" for s in ws.sent)


def test_openai_tool_messages_are_ordered_and_have_no_artificial_sleep(store, monkeypatch):
    import openai
    from server import main

    def chunk(*, content=None, tool_calls=None, finish_reason=None):
        delta = type("Delta", (), {
            "content": content,
            "reasoning_content": None,
            "tool_calls": tool_calls or [],
        })()
        choice = type("Choice", (), {"finish_reason": finish_reason, "delta": delta})()
        return type("Chunk", (), {"choices": [choice]})()

    tool_call = type("ToolCall", (), {
        "index": 0,
        "id": "call_1",
        "function": type("Function", (), {
            "name": "node_create",
            "arguments": '{"type":"Frame","nodeId":"fast-node"}',
        })(),
    })()

    class FakeCompletions:
        def __init__(self):
            self.calls = []
            self.streams = [
                [chunk(tool_calls=[tool_call])],
                [chunk(content="Done", finish_reason="stop")],
            ]

        async def create(self, **kwargs):
            import copy
            self.calls.append({**kwargs, "messages": copy.deepcopy(kwargs["messages"])})
            return FakeStream(self.streams.pop(0))

    completions = FakeCompletions()
    fake_client = type("Client", (), {
        "chat": type("Chat", (), {"completions": completions})(),
    })()
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: fake_client)

    async def fail_sleep(*args, **kwargs):
        raise AssertionError("agent tool execution must not wait on a fixed sleep")

    monkeypatch.setattr(main.asyncio, "sleep", fail_sleep)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    ws = FakeWS()

    import asyncio
    asyncio.run(main._run_agent_turn_openai(store, ws, "create quickly"))

    second_turn = completions.calls[1]["messages"]
    assert [message["role"] for message in second_turn[-2:]] == ["assistant", "tool"]
    assert second_turn[-2]["tool_calls"][0]["id"] == "call_1"
    assert second_turn[-1]["tool_call_id"] == "call_1"
    assert store.get("fast-node") is not None


def test_openai_create_stall_is_bounded_and_reported(store, monkeypatch):
    import asyncio
    import openai
    from server import main

    class HangingCompletions:
        async def create(self, **kwargs):
            await asyncio.Event().wait()

    client_kwargs = {}
    fake_client = type("Client", (), {
        "chat": type("Chat", (), {"completions": HangingCompletions()})(),
    })()

    def build_client(**kwargs):
        client_kwargs.update(kwargs)
        return fake_client

    monkeypatch.setattr(openai, "AsyncOpenAI", build_client)
    monkeypatch.setattr(main, "_MODEL_CREATE_TIMEOUT", 0.01)
    monkeypatch.setattr(main, "_MODEL_ROUND_TIMEOUT", 1.0)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "gpt-5.6-sol")
    ws = FakeWS()

    asyncio.run(main.run_agent_turn(store, ws, "create a page"))

    assert client_kwargs["timeout"] > 0
    assert client_kwargs["max_retries"] == 0
    assert any(
        event["event"] == "agent.error" and "连接超时" in event["text"]
        for event in ws.sent
    )


def test_openai_stream_idle_is_bounded_and_reports_round(store, monkeypatch):
    import asyncio
    import openai
    from server import main

    def chunk(*, content=None):
        delta = type("Delta", (), {
            "content": content,
            "reasoning_content": None,
            "tool_calls": [],
        })()
        choice = type("Choice", (), {"finish_reason": None, "delta": delta})()
        return type("Chunk", (), {"choices": [choice]})()

    class StalledStream:
        def __init__(self):
            self.sent_first = False

        def __aiter__(self):
            return self

        async def __anext__(self):
            if not self.sent_first:
                self.sent_first = True
                return chunk(content="Starting")
            await asyncio.Event().wait()

    class FakeCompletions:
        async def create(self, **kwargs):
            return StalledStream()

    fake_client = type("Client", (), {
        "chat": type("Chat", (), {"completions": FakeCompletions()})(),
    })()
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: fake_client)
    monkeypatch.setattr(main, "_MODEL_STREAM_IDLE_TIMEOUT", 0.01)
    monkeypatch.setattr(main, "_MODEL_ROUND_TIMEOUT", 1.0)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "gpt-5.6-sol")
    ws = FakeWS()

    asyncio.run(main.run_agent_turn(store, ws, "create a page"))

    assert any(
        event["event"] == "agent.activity"
        and event.get("phase") == "model"
        and event.get("round") == 1
        for event in ws.sent
    )
    assert any(
        event["event"] == "agent.error" and "响应停滞" in event["text"]
        for event in ws.sent
    )


def test_network_tool_has_total_deadline(store, monkeypatch):
    import asyncio
    import time
    from server import main

    def stall(*args, **kwargs):
        time.sleep(0.05)
        return {"results": []}

    monkeypatch.setattr(main, "execute", stall)
    monkeypatch.setattr(main, "_NETWORK_TOOL_TIMEOUT", 0.01)

    with pytest.raises(main.AgentTimeoutError, match="素材检索超时"):
        asyncio.run(main._execute_command(store, "assets.searchImages", {"query": "bike"}))


def test_agent_websocket_send_is_bounded(monkeypatch):
    import asyncio
    from server import main

    class HangingWS:
        async def send_text(self, text):
            await asyncio.Event().wait()

    monkeypatch.setattr(main, "_WS_SEND_TIMEOUT", 0.01)

    with pytest.raises(main.AgentTimeoutError, match="发送超时"):
        asyncio.run(main._send_agent_event(HangingWS(), "agent.text", text="hello"))


def test_ws_agent_does_not_send_again_after_client_disconnect(store, monkeypatch):
    import asyncio
    from fastapi import WebSocketDisconnect
    from server import main

    class DisconnectedWS:
        def __init__(self):
            self.receive_count = 0
            self.send_count = 0

        async def accept(self):
            pass

        async def receive_text(self):
            self.receive_count += 1
            if self.receive_count == 1:
                return json.dumps({"type": "prompt", "text": "build"})
            raise RuntimeError("Cannot call receive once a disconnect message has been received")

        async def send_text(self, text):
            self.send_count += 1
            raise WebSocketDisconnect(code=1000)

    async def disconnected_turn(_store, ws, _text):
        await main._send_agent_event(ws, "agent.activity", hint="starting")

    ws = DisconnectedWS()
    monkeypatch.setattr(main, "get_store", lambda: store)
    monkeypatch.setattr(main, "_run_agent_turn_inner", disconnected_turn)

    asyncio.run(main.ws_agent(ws))

    assert ws.send_count == 1


def test_ws_agent_does_not_retry_after_send_timeout(store, monkeypatch):
    import asyncio
    from server import main

    class SlowWS:
        def __init__(self):
            self.receive_count = 0
            self.send_count = 0

        async def accept(self):
            pass

        async def receive_text(self):
            self.receive_count += 1
            if self.receive_count == 1:
                return json.dumps({"type": "prompt", "text": "build"})
            raise RuntimeError("socket closed")

        async def send_text(self, text):
            self.send_count += 1
            await asyncio.Event().wait()

    async def slow_turn(_store, ws, _text):
        await main._send_agent_event(ws, "agent.activity", hint="starting")

    ws = SlowWS()
    monkeypatch.setattr(main, "get_store", lambda: store)
    monkeypatch.setattr(main, "_run_agent_turn_inner", slow_turn)
    monkeypatch.setattr(main, "_WS_SEND_TIMEOUT", 0.01)

    asyncio.run(main.ws_agent(ws))

    assert ws.send_count == 1


def test_agent_turn_timeout_does_not_count_waiting_for_user(store, monkeypatch):
    import asyncio
    from server import main

    class DelayedAnswerWS(FakeWS):
        async def receive_text(self):
            await asyncio.sleep(0.03)
            return json.dumps({"type": "answer", "text": "continue"})

    async def wait_for_user(_store, ws, _text, _images=None):
        assert await main._receive_agent_answer(ws) == "continue"
        main._model_round_deadline()
        await main._send_agent_event(ws, "agent.done", text="continued")

    monkeypatch.setattr(main, "_run_agent_turn_inner", wait_for_user)
    monkeypatch.setattr(main, "_AGENT_TURN_TIMEOUT", 0.01)
    ws = DelayedAnswerWS()

    asyncio.run(main.run_agent_turn(store, ws, "ask me first"))

    # 等待用户回答的时间不计入回合预算 → 不产生超时 agent.error
    assert all(event["event"] != "agent.error" for event in ws.sent)
    assert ws.sent[-1]["event"] == "agent.done"


def test_successful_tool_round_resets_empty_round_counter(store, monkeypatch):
    import asyncio
    import openai
    from server import main

    def chunk(*, content=None, tool_calls=None):
        delta = type("Delta", (), {
            "content": content,
            "reasoning_content": None,
            "tool_calls": tool_calls or [],
        })()
        choice = type("Choice", (), {"finish_reason": None, "delta": delta})()
        return type("Chunk", (), {"choices": [choice]})()

    def tool_call(call_id, node_id):
        return type("ToolCall", (), {
            "index": 0,
            "id": call_id,
            "function": type("Function", (), {
                "name": "node_create",
                "arguments": json.dumps({"type": "Frame", "nodeId": node_id}),
            })(),
        })()

    class FakeCompletions:
        def __init__(self):
            self.calls = 0
            self.streams = [
                [],
                [chunk(tool_calls=[tool_call("call_1", "after-empty-1")])],
                [],
                [chunk(tool_calls=[tool_call("call_2", "after-empty-2")])],
                [],
                [chunk(content="Done")],
            ]

        async def create(self, **kwargs):
            self.calls += 1
            return FakeStream(self.streams.pop(0))

    completions = FakeCompletions()
    fake_client = type("Client", (), {
        "chat": type("Chat", (), {"completions": completions})(),
    })()
    monkeypatch.setattr(openai, "AsyncOpenAI", lambda **kwargs: fake_client)
    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "gpt-5.6-sol")
    ws = FakeWS()

    asyncio.run(main._run_agent_turn_openai(store, ws, "build despite intermittent empties"))

    assert completions.calls == 6
    assert store.get("after-empty-1") is not None
    assert store.get("after-empty-2") is not None
    assert ws.sent[-1]["event"] == "agent.done"


def test_agent_creates_nested_section_in_one_tool_round(store, monkeypatch):
    import asyncio
    from server.main import _run_agent_turn_inner

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    nested_params = {
        "type": "Stack",
        "nodeId": "section-one-call",
        "props": {
            "name": "Section/OneCall",
            "children": [
                {"id": "section-title", "type": "Text", "name": "Title", "content": "Fast"},
                {"id": "section-body", "type": "Text", "name": "Body", "content": "One subtree"},
            ],
        },
    }
    streams = [
        [
            ev_tool_start("node.create", 1),
            ev_tool_json(json.dumps(nested_params), 1),
        ],
        [ev_text("Done")],
    ]
    fake = _patch(streams)
    ws = FakeWS()
    version_before = store.version

    asyncio.run(_run_agent_turn_inner(store, ws, "build one complete section"))

    section = store.get("section-one-call")
    assert section is not None
    assert [child.id for child in section.children] == ["section-title", "section-body"]
    assert len(fake.messages.calls) == 2
    assert store.version == version_before + 1
    tool_event = next(event for event in ws.sent if event["event"] == "agent.tool")
    assert set(tool_event["result"]["createdNodeIds"]) == {
        "section-one-call", "section-title", "section-body",
    }


def test_anthropic_retries_one_empty_round_before_finishing(store, monkeypatch):
    import asyncio
    from server.main import _run_agent_turn_anthropic

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    fake = _patch([[], [ev_text("Recovered")]])
    ws = FakeWS()

    asyncio.run(_run_agent_turn_anthropic(store, ws, "finish the page"))

    assert len(fake.messages.calls) == 2
    assert ws.sent[-1]["event"] == "agent.done"
    assert ws.sent[-1]["text"] == "Recovered"


def _walk(n):
    yield n
    for c in n.children:
        yield from _walk(c)


def test_system_prompt_forbids_text_fill_and_nested_default_frame_confusion():
    from src.local_framer.tools import SYSTEM_PROMPT

    assert "style.text.color" in SYSTEM_PROMPT
    assert "style.fills" in SYSTEM_PROMPT
    assert "1440x900" in SYSTEM_PROMPT
    assert "Root sections must use fill width" in SYSTEM_PROMPT


def test_plan_rejected_rolls_back_turn(store, monkeypatch):
    """P2: 模型提交 design.plan, 用户拒绝 → 抛 _PlanRejected (由 run_agent_turn 回滚)。"""
    import asyncio
    from server import main as server_main
    from server.main import run_agent_turn

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")

    class RejectPlanWS(FakeWS):
        def __init__(self):
            super().__init__()
            self.decided = False

        async def receive_text(self):
            if not self.decided:
                self.decided = True
                return json.dumps({"type": "plan", "decision": "reject", "reason": "换个方案"})
            await asyncio.sleep(30)  # 不应再被读取 (回合已终止)

    plan_params = {
        "title": "重构导航", "summary": "把导航收进固定容器",
        "steps": [{"description": "创建容器", "method": "node.create"}],
    }

    # --- 拒绝路径: ws 在 _canvas_sockets 时等待用户, 拒绝则抛 _PlanRejected ---
    ws_reject = RejectPlanWS()
    server_main._canvas_sockets.add(ws_reject)
    try:
        async def reject():
            with pytest.raises(server_main._PlanRejected):
                await server_main._receive_plan_decision(
                    ws_reject, {"title": "重构导航", "summary": "s", "steps": [{"description": "d"}]})
        asyncio.run(reject())
        assert ws_reject.sent[0]["event"] == "canvas.plan_request"
    finally:
        server_main._canvas_sockets.discard(ws_reject)

    # --- 接受路径: 完整 run_agent_turn, 模型 plan 后继续建节点 ---
    class AcceptPlanWS(FakeWS):
        async def receive_text(self):
            return json.dumps({"type": "plan", "decision": "accept"})

    _patch([[
        ev_tool_start("design.plan", 1),
        ev_tool_json(json.dumps(plan_params), 1),
        ev_tool_start("node.create", 2),
        ev_tool_json(json.dumps({"type": "Frame", "nodeId": "nav-shell", "props": {"name": "NavShell"}}), 2),
    ], [ev_text("按方案执行完成")]])
    ws_accept = AcceptPlanWS()
    server_main._canvas_sockets.add(ws_accept)
    try:
        asyncio.run(run_agent_turn(store, ws_accept, "按方案重构导航"))
    finally:
        server_main._canvas_sockets.discard(ws_accept)

    assert store.get("nav-shell") is not None
    assert ws_accept.sent[-1]["event"] == "agent.done"


def test_plan_waits_on_agent_socket_without_canvas_membership(store):
    """The approval gate must not depend on the UI canvas socket registry."""
    import asyncio
    from server import main as server_main

    class AcceptPlanWS(FakeWS):
        async def receive_text(self):
            return json.dumps({"type": "plan", "decision": "accept"})

    ws = AcceptPlanWS()
    # A real agent connection is separate from /ws/canvas. The old implementation
    # returned immediately here and silently bypassed the approval card.
    asyncio.run(server_main._receive_plan_decision(
        ws,
        {"turnId": "turn-1", "title": "Build", "summary": "s", "steps": []},
    ))
    assert ws.sent and ws.sent[0]["event"] == "canvas.plan_request"


def test_failed_turn_rolls_back_writes_and_reports_recovery(store, monkeypatch):
    """A provider failure after a write cannot leave a half-completed turn."""
    import asyncio
    from server import main as server_main
    from server.main import run_agent_turn
    from src.local_framer.models import Node

    baseline = store.snapshot()

    async def write_then_fail(current_store, _ws, _text, _images=None):
        current_store.apply(lambda tree: tree.root.children.append(
            Node(id="partial-turn", type="Frame", name="Partial turn")))
        raise RuntimeError("provider failed after tool execution")

    monkeypatch.setattr(server_main, "_run_agent_turn_inner", write_then_fail)
    ws = FakeWS()
    asyncio.run(run_agent_turn(store, ws, "build a page"))

    assert store.snapshot()["root"] == baseline["root"]
    assert any(event["event"] == "agent.error" for event in ws.sent)
    assert any("回滚" in event.get("text", "") for event in ws.sent)


def test_second_concurrent_turn_gets_structured_busy(store, monkeypatch):
    """DA-001: 回合锁 — Plan 等待期间,第二个 Agent 连接收到结构化 busy。"""
    import asyncio
    from server import main as server_main
    from server.main import run_agent_turn

    class GatedPlanWS(FakeWS):
        def __init__(self):
            super().__init__()
            self.reached_wait = None
            self.gate = None

        async def receive_text(self):
            self.reached_wait.set()
            await self.gate.wait()
            return json.dumps({"type": "plan", "decision": "accept"})

    calls = {"n": 0}

    async def inner(current_store, ws, text, images=None):
        calls["n"] += 1
        if calls["n"] == 1:
            await server_main._receive_plan_decision(
                ws, {"title": "Build", "summary": "s", "steps": []}
            )

    monkeypatch.setattr(server_main, "_run_agent_turn_inner", inner)

    async def scenario():
        ws1 = GatedPlanWS()
        ws1.reached_wait = asyncio.Event()
        ws1.gate = asyncio.Event()
        ws2 = FakeWS()

        turn_a = asyncio.create_task(run_agent_turn(store, ws1, "build a page"))
        await asyncio.wait_for(ws1.reached_wait.wait(), timeout=2)

        # A 正在 awaiting_plan — 第二个连接的回合不能执行,收到 busy
        await run_agent_turn(store, ws2, "sneak in a write")
        assert [e["event"] for e in ws2.sent] == ["agent.busy"]
        assert ws2.sent[0]["turnId"] == "turn-1"
        assert ws2.sent[0]["state"] == "awaiting_plan"

        ws1.gate.set()
        await asyncio.wait_for(turn_a, timeout=2)

        # 锁已释放:第三个回合正常开始 (不再 busy)
        ws3 = FakeWS()
        await run_agent_turn(store, ws3, "next turn")
        assert all(e["event"] != "agent.busy" for e in ws3.sent)
        assert any(
            e["event"] == "turn.state" and e["state"] == "executing"
            for e in ws3.sent
        )

    asyncio.run(scenario())


def test_turn_lifecycle_states_on_success(store, monkeypatch):
    """DA-001: 成功回合发出 preparing→executing→review_ready,agent.done 带 turnId。"""
    import asyncio
    from server.main import run_agent_turn

    monkeypatch.setenv("LOCAL_FRAMER_API_KEY", "test-fake-key")
    monkeypatch.setenv("LF_MODEL", "claude-opus-5")
    _patch([[ev_text("Done.")]])
    ws = FakeWS()

    asyncio.run(run_agent_turn(store, ws, "hello"))

    states = [
        (e["turnId"], e["state"]) for e in ws.sent if e["event"] == "turn.state"
    ]
    assert states == [
        ("turn-1", "preparing"),
        ("turn-1", "executing"),
        ("turn-1", "review_ready"),
    ]
    done = [e for e in ws.sent if e["event"] == "agent.done"]
    assert done and done[-1]["turnId"] == "turn-1"


def test_turn_lock_released_after_failed_turn(store, monkeypatch):
    """DA-001/DA-002: 失败回合发 rolled_back 终态并释放锁,turnId 单调递增。"""
    import asyncio
    from server import main as server_main
    from server.main import run_agent_turn

    calls = {"n": 0}

    async def flaky_inner(current_store, ws, text, images=None):
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")

    monkeypatch.setattr(server_main, "_run_agent_turn_inner", flaky_inner)

    ws1 = FakeWS()
    asyncio.run(run_agent_turn(store, ws1, "first"))
    assert any(
        e["event"] == "turn.state" and e["state"] == "rolled_back" for e in ws1.sent
    )
    assert any(e["event"] == "agent.error" for e in ws1.sent)

    ws2 = FakeWS()
    asyncio.run(run_agent_turn(store, ws2, "second"))
    assert all(e["event"] != "agent.busy" for e in ws2.sent)
    assert any(
        e["event"] == "turn.state" and e["turnId"] == "turn-2" for e in ws2.sent
    )
