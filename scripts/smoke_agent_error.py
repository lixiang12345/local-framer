"""Agent 错误路径冒烟: 无 API key 时发 prompt, 应收到 agent.error 而非挂死。

用法: python scripts/smoke_agent_error.py [ws-url]
依赖: .venv (websockets), 需后端已在 8177 运行且未设置 LOCAL_FRAMER_API_KEY。
"""
import asyncio
import json
import os
import sys

import websockets

WS_URL = sys.argv[1] if len(sys.argv) > 1 else "ws://localhost:8177/ws/agent"


async def main() -> int:
    async with websockets.connect(WS_URL, max_size=50_000_000) as ws:
        await ws.send(json.dumps({"type": "prompt", "text": "生成一个导航栏"}))
        deadline = asyncio.get_event_loop().time() + 15
        while asyncio.get_event_loop().time() < deadline:
            try:
                msg = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            except asyncio.TimeoutError:
                print("FAIL: 15s 内未收到任何事件")
                return 1
            event = msg.get("event")
            print(f"  <- {event}: {msg.get('text', '')[:60]}")
            if event == "agent.error":
                print("OK: 无 key 时返回 agent.error, 前端可展示失败原因")
                return 0
            if event == "agent.done":
                print("UNEXPECTED: 无 key 不应成功")
                return 1
        print("FAIL: 超时")
        return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
