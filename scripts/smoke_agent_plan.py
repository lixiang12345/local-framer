"""真实模型 Plan mode 验收: 模型提交 design.plan → 用户接受 → 继续执行。

用法: python scripts/smoke_agent_plan.py [--prompt '...'] [--timeout 300]
前提: 后端 8177 + .env 配置真实模型; 使用独立 LF_STATE 以免污染仓库。
验证点:
  1. 若模型触发 design.plan → 收到 canvas.plan_request, 回传 accept
  2. 接受后模型继续 (agent.tool), 最终 agent.done
  3. 画布新增节点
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
    parser.add_argument("--prompt", default="把画布当前结构重构为三层布局: 顶栏 / 主体 / 底部。这是较大改动, 请先提交方案。")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()

    with urllib.request.urlopen("http://localhost:8177/api/state") as r:
        before = json.load(r)
    before_names = {c.get("name") for c in before["root"]["children"]}

    tool_calls: list[str] = []
    plan_seen = False
    async with websockets.connect(WS_URL, max_size=50_000_000) as ws:
        await ws.send(json.dumps({"type": "prompt", "text": args.prompt}))
        deadline = asyncio.get_event_loop().time() + args.timeout
        done = False
        while asyncio.get_event_loop().time() < deadline:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=90))
            except asyncio.TimeoutError:
                print(f"FAIL: 90s 无事件 (工具调用 {len(tool_calls)} 次)")
                return 1
            event = msg.get("event")
            if event == "agent.activity":
                print(f"  activity: {msg.get('hint', '')[:50]}")
            elif event == "canvas.plan_request":
                plan_seen = True
                plan = msg.get("plan", {})
                print(f"  PLAN_REQUEST: {plan.get('title', '')[:40]} | 步骤数 {len(plan.get('steps') or [])}")
                await ws.send(json.dumps({"type": "plan", "decision": "accept"}))
                print("  → 已接受方案")
            elif event == "agent.tool":
                m = msg.get("method", "")
                tool_calls.append(m)
                print(f"  tool: {m} → {str(msg.get('result', ''))[:70]}")
            elif event == "agent.error":
                print(f"FAIL: agent.error: {msg.get('text', '')[:120]}")
                return 1
            elif event == "agent.done":
                done = True
                print(f"  done: {msg.get('text', '')[:60]}")
                break
        if not done:
            print("FAIL: 未收到 agent.done")
            return 1

    with urllib.request.urlopen("http://localhost:8177/api/state") as r:
        after = json.load(r)
    new_nodes = {c.get("name") for c in after["root"]["children"]} - before_names
    print(f"\n工具调用 {len(tool_calls)} 次: {tool_calls[:10]}")
    print(f"Plan mode 触发: {'✓' if plan_seen else '— (模型未触发, 不算失败)'}")
    if not tool_calls:
        print("FAIL: 无工具调用")
        return 1
    if not new_nodes:
        print("FAIL: 画布无新增顶层节点")
        return 1
    print(f"OK: Plan mode 验收通过, 新增: {sorted(new_nodes)}, 版本 {before.get('version')} → {after.get('version')}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
