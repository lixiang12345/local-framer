"""Small CDP-backed visual evidence provider for agent completion gates.

The editor's browser is the preferred renderer.  This fallback starts a
short-lived Chrome page against the same local app so MCP/CI turns still get
pixels and measured geometry when no canvas websocket is attached.
"""
from __future__ import annotations

import asyncio
import base64
import json
import os
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.request
from pathlib import Path
from typing import Any

import websockets


_DEFAULT_URL = "http://127.0.0.1:8177/"
_DEFAULT_TIMEOUT = 8.0


def _chrome_binary() -> str | None:
    candidates = (
        os.environ.get("CHROME_BIN"),
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/usr/bin/google-chrome",
        "/usr/bin/chromium",
        "/usr/bin/chromium-browser",
    )
    return next((candidate for candidate in candidates if candidate and Path(candidate).exists()), None)


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _json_url(url: str, timeout: float) -> list[dict[str, Any]]:
    with urllib.request.urlopen(url, timeout=timeout) as response:
        value = json.load(response)
    return value if isinstance(value, list) else []


async def _wait_page(port: int, deadline: float) -> dict[str, Any] | None:
    while time.monotonic() < deadline:
        try:
            pages = await asyncio.to_thread(_json_url, f"http://127.0.0.1:{port}/json", 0.5)
            page = next((item for item in pages if item.get("type") == "page" and item.get("webSocketDebuggerUrl")), None)
            if page:
                return page
        except Exception:
            pass
        await asyncio.sleep(0.08)
    return None


async def capture_active_page(
    *,
    page_id: str,
    breakpoint_id: str,
    url: str | None = None,
    timeout: float | None = None,
) -> dict[str, Any]:
    """Return ``{"layout": ..., "screenshot": ...}`` or a bounded error.

    This function intentionally has no dependency on the editor's React
    internals.  It measures the same ``data-node-id`` anchors used by the
    canvas layout reporter and clips the active page for the screenshot.
    """
    chrome = _chrome_binary()
    if not chrome:
        return {"error": "no-headless-browser", "message": "未找到可用的 Chrome headless 浏览器。"}
    target_url = url or os.environ.get("LF_HEADLESS_URL") or _DEFAULT_URL
    budget = max(1.0, min(float(timeout or _DEFAULT_TIMEOUT), 30.0))
    port = _free_port()
    profile = tempfile.mkdtemp(prefix="local-framer-headless-")
    process: subprocess.Popen[bytes] | None = None
    ws = None
    try:
        process = subprocess.Popen(
            [
                chrome,
                "--headless=new",
                "--disable-gpu",
                "--no-sandbox",
                "--hide-scrollbars",
                f"--remote-debugging-port={port}",
                f"--user-data-dir={profile}",
                target_url,
            ],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        deadline = time.monotonic() + budget
        page = await _wait_page(port, deadline)
        if page is None:
            return {"error": "headless-timeout", "message": "headless 浏览器未能打开本地画布。"}
        ws = await websockets.connect(page["webSocketDebuggerUrl"], max_size=20_000_000, open_timeout=1.5)
        sequence = 0

        async def command(method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
            nonlocal sequence
            sequence += 1
            await ws.send(json.dumps({"id": sequence, "method": method, "params": params or {}}))
            while True:
                remaining = max(0.2, deadline - time.monotonic())
                message = json.loads(await asyncio.wait_for(ws.recv(), timeout=remaining))
                if message.get("id") == sequence:
                    return message

        await command("Page.enable")
        await command("Runtime.enable")
        await command("Page.setDeviceMetricsOverride", {"width": 1440, "height": 1000, "deviceScaleFactor": 1, "mobile": False})
        await command("Page.navigate", {"url": target_url})

        selector = json.dumps(f'[data-node-id="{page_id}"]')
        for _ in range(35):
            probe = await command("Runtime.evaluate", {
                "expression": f"document.querySelector({selector}) ? document.readyState : ''",
                "returnByValue": True,
            })
            ready = ((probe.get("result") or {}).get("result") or {}).get("value")
            if ready == "complete":
                break
            await asyncio.sleep(0.08)

        expression = f"""(() => {{
          const root = document.querySelector({selector});
          if (!root) return {{error: 'active page not rendered'}};
          const nodes = {{}};
          document.querySelectorAll('[data-node-id]').forEach((el) => {{
            const id = el.getAttribute('data-node-id');
            if (!id) return;
            const r = el.getBoundingClientRect();
            nodes[id] = {{
              rect: {{x:r.x, y:r.y, width:r.width, height:r.height}},
              type: el.getAttribute('data-node-type') || undefined,
              clientWidth: el.clientWidth, clientHeight: el.clientHeight,
              scrollWidth: el.scrollWidth, scrollHeight: el.scrollHeight,
              overflowX: el.scrollWidth > el.clientWidth + 1,
              overflowY: el.scrollHeight > el.clientHeight + 1,
            }};
          }});
          const r = root.getBoundingClientRect();
          return {{page: {{x:r.x, y:r.y, width:r.width, height:r.height}}, nodes}};
        }})()"""
        measured = await command("Runtime.evaluate", {"expression": expression, "returnByValue": True})
        value = ((measured.get("result") or {}).get("result") or {}).get("value")
        if not isinstance(value, dict) or value.get("error"):
            return {"error": "headless-layout-failed", "message": "headless 浏览器未渲染 active page。"}
        raw_nodes = value.get("nodes") if isinstance(value.get("nodes"), dict) else {}
        layout = {
            "version": None,
            "currentVersion": None,
            "breakpointId": breakpoint_id,
            "stale": False,
            "nodes": raw_nodes,
            "overflow": [
                {"nodeId": node_id, "overflowX": raw.get("overflowX") is True, "overflowY": raw.get("overflowY") is True}
                for node_id, raw in raw_nodes.items()
                if isinstance(raw, dict) and (raw.get("overflowX") or raw.get("overflowY"))
            ],
            "totalNodes": len(raw_nodes),
            "measuredNodes": len(raw_nodes),
            "source": "headless",
        }
        root_rect = value.get("page") if isinstance(value.get("page"), dict) else {}
        clip = {
            "x": max(0, float(root_rect.get("x") or 0)),
            "y": max(0, float(root_rect.get("y") or 0)),
            "width": max(1, min(2048, float(root_rect.get("width") or 1))),
            "height": max(1, min(10000, float(root_rect.get("height") or 1))),
            "scale": 1,
        }
        shot = await command("Page.captureScreenshot", {"format": "jpeg", "quality": 82, "fromSurface": True, "captureBeyondViewport": True, "clip": clip})
        data = ((shot.get("result") or {}).get("data"))
        if not isinstance(data, str) or not data:
            return {"error": "headless-screenshot-failed", "message": "headless 浏览器未返回截图。"}
        image = base64.b64decode(data)
        if len(image) > 5_000_000:
            return {"error": "headless-screenshot-too-large", "message": "headless 截图超过大小上限。"}
        return {
            "layout": layout,
            "screenshot": {
                "imageDataUrl": f"data:image/jpeg;base64,{data}",
                "width": round(clip["width"]),
                "height": round(clip["height"]),
                "nodeId": page_id,
                "breakpointId": breakpoint_id,
                "source": "headless",
            },
        }
    except Exception as exc:
        return {"error": "headless-failed", "message": f"headless 视觉证据不可用: {type(exc).__name__}"}
    finally:
        if ws is not None:
            try:
                await ws.close()
            except Exception:
                pass
        if process is not None:
            process.terminate()
            try:
                await asyncio.to_thread(process.wait, 2)
            except Exception:
                process.kill()
        shutil.rmtree(profile, ignore_errors=True)
