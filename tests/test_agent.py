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
    anthropic.AsyncAnthropic = lambda **kw: fake
    return fake


def test_agent_loop_executes_tools_and_finishes(store, monkeypatch):
    from server.main import _run_agent_turn_inner

    monkeypatch.setenv("ANTHROPIC_AUTH_TOKEN", "test-fake-key")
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


def test_agent_error_reports_without_crashing(store):
    from server.main import run_agent_turn

    anthropic.AsyncAnthropic = lambda **kw: (_ for _ in ()).throw(
        anthropic.PermissionDeniedError("blocked"))

    ws = FakeWS()
    import asyncio
    asyncio.run(run_agent_turn(store, ws, "test"))
    assert any(s["event"] == "agent.error" for s in ws.sent)


def _walk(n):
    yield n
    for c in n.children:
        yield from _walk(c)
