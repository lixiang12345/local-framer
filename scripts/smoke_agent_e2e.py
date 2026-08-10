"""真实模型端到端冒烟: Agent 在画布上生成设计, 验证完整链路。

用法: python scripts/smoke_agent_e2e.py [--prompt '...'] [--timeout 180]
前提: 后端已在 8177 运行, .env 配置了 LOCAL_FRAMER_API_KEY / LF_MODEL。
验证点:
  1. ws/agent 收到 agent.activity (回合开始)
  2. agent.tool 事件流 (工具调用被真实执行, 画布变更)
  3. agent.done (正常收尾)
  4. /api/state 中画布确有新节点
"""
import argparse
import asyncio
import json
import sys
import urllib.request

import websockets

WS_URL = "ws://localhost:8177/ws/agent"


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--prompt", default="创建一个 landing 页 Hero 区块: 深色背景、大标题、副标题、一个 CTA 按钮")
    parser.add_argument("--timeout", type=float, default=180)
    args = parser.parse_args()

    with urllib.request.urlopen("http://localhost:8177/api/state") as r:
        before = json.load(r)
    before_names = {c.get("name") for c in before["root"]["children"]}

    tool_calls: list[str] = []
    async with websockets.connect(WS_URL, max_size=50_000_000) as ws:
        await ws.send(json.dumps({"type": "prompt", "text": args.prompt}))
        deadline = asyncio.get_event_loop().time() + args.timeout
        done = False
        while asyncio.get_event_loop().time() < deadline:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=90))
            except asyncio.TimeoutError:
                print(f"FAIL: 30s 无事件, 已收 {len(tool_calls)} 个工具调用")
                return 1
            event = msg.get("event")
            if event == "agent.activity":
                print(f"  activity: {msg.get('hint', '')[:50]}")
            elif event == "agent.tool":
                m = msg.get("method", "")
                tool_calls.append(m)
                print(f"  tool: {m} → {str(msg.get('result', ''))[:80]}")
            elif event == "agent.error":
                print(f"FAIL: agent.error: {msg.get('text', '')}")
                return 1
            elif event == "agent.done":
                print(f"  done: {msg.get('text', '')[:60]}")
                done = True
                break
        if not done:
            print("FAIL: 未收到 agent.done")
            return 1

    with urllib.request.urlopen("http://localhost:8177/api/state") as r:
        after = json.load(r)
    after_names = {c.get("name") for c in after["root"]["children"]}
    new_nodes = after_names - before_names
    print(f"\n工具调用 {len(tool_calls)} 次: {tool_calls}")
    if not tool_calls:
        print("FAIL: 没有工具调用")
        return 1
    if not new_nodes:
        print("FAIL: 画布没有新增顶层节点")
        return 1
    print(f"OK: 真实模型端到端通过, 新增顶层节点: {sorted(new_nodes)}")
    print(f"    版本 {before.get('version')} → {after.get('version')}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
