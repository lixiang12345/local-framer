"""浏览器级导出验收: Chrome headless + CDP 点击「导出 HTML」按钮并断言产物。

用法:
  1. 先起后端: LF_STATE=canvas/state.json .venv/bin/python -m uvicorn server.main:app --port 8177
  2. python scripts/smoke_export_html.py [--url http://localhost:8177] [--port 9223]
依赖: Google Chrome、.venv (websockets)。
断言:
  - 画布节点已渲染 (data-node-type 存在)
  - 导出按钮点击后产生 .html 下载
  - 产物内联样式含关键属性 (justify-content 等, 驼峰失效回归)
  - Framer 对齐产物: 含 hydration 数据 JSON + 内联运行时 (data-node-id 保留供定位)
  - 无视口 translate+scale transform 污染
"""
import argparse
import asyncio
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def find_chrome() -> str | None:
    for candidate in (os.environ.get("CHROME_BIN"), CHROME, "/usr/bin/google-chrome", "/usr/bin/chromium"):
        if candidate and Path(candidate).exists():
            return candidate
    return None


async def cdp_click_export(ws_url: str, download_dir: Path) -> None:
    async with websockets.connect(ws_url, max_size=50_000_000) as ws:
        mid = 0

        async def cmd(method: str, params: dict | None = None) -> dict:
            nonlocal mid
            mid += 1
            await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            while True:
                msg = json.loads(await ws.recv())
                if msg.get("id") == mid:
                    return msg

        await cmd("Page.enable")
        await cmd("Runtime.enable")
        await cmd("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(download_dir)})
        for _ in range(40):
            r = await cmd("Runtime.evaluate", {
                "expression": "document.querySelector('[data-node-type]') ? true : false",
                "returnByValue": True,
            })
            if r["result"]["result"]["value"]:
                break
            await asyncio.sleep(0.3)
        r = await cmd("Runtime.evaluate", {"expression": '''
            (() => {
              const b = [...document.querySelectorAll("button")].find(x => x.textContent.includes("导出 HTML"));
              if (!b) return "no-btn";
              b.click(); return "clicked";
            })()
        ''', "returnByValue": True})
        if r["result"]["result"]["value"] != "clicked":
            raise RuntimeError("导出按钮未找到")
        await asyncio.sleep(2.5)


async def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://localhost:8177")
    parser.add_argument("--port", type=int, default=9223)
    parser.add_argument("--downloads", default="/tmp/lf-export-smoke")
    args = parser.parse_args()

    chrome = find_chrome()
    if not chrome:
        print("FAIL: 未找到 Chrome (设置 CHROME_BIN)")
        return 1
    download_dir = Path(args.downloads)
    download_dir.mkdir(parents=True, exist_ok=True)
    for old in download_dir.glob("*.html"):
        old.unlink()

    proc = subprocess.Popen([
        chrome, "--headless=new", "--disable-gpu",
        f"--remote-debugging-port={args.port}",
        f"--user-data-dir=/tmp/lf-export-profile", args.url,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://localhost:{args.port}/json", timeout=2) as r:
                    pages = json.load(r)
                for p in pages:
                    if p.get("type") == "page":
                        ws_url = p["webSocketDebuggerUrl"]
                        break
            except Exception:
                pass
            if ws_url:
                break
            time.sleep(0.4)
        if not ws_url:
            print("FAIL: CDP 页面未就绪")
            return 1
        await cdp_click_export(ws_url, download_dir)

        files = list(download_dir.glob("*.html"))
        if not files:
            print("FAIL: 未产生导出文件")
            return 1
        html = files[0].read_text(encoding="utf-8")
        styles = re.findall(r'style="([^"]+)"', html)
        checks = {
            "含 justify-content (驼峰回归)": "justify-content:" in html,
            "含 align-items": "align-items:" in html,
            "含 flex-direction": "flex-direction:" in html,
            "含 background-color": "background-color:" in html,
            "含 font-family": "font-family:" in html,
            "含 hydration 数据 JSON (lf-hydration-data)": "lf-hydration-data" in html,
            "含内联运行时 (Framer 对齐产物)": "IntersectionObserver" in html and "addEventListener" in html,
            "含动画 keyframes (产物可播放动画)": "@keyframes lf-fade-in" in html,
            "保留 data-node-id (运行时定位锚点)": "data-node-id" in html,
            "无视口 translate+scale 污染": "translate(" not in html or "scale(" not in html,
            "样式内联元素数 > 5": len(styles) > 5,
        }
        failed = [k for k, ok in checks.items() if not ok]
        for k, ok in checks.items():
            print(f"  {'✓' if ok else '✗'} {k}")
        if failed:
            print(f"FAIL: {failed}")
            return 1
        print(f"OK: 导出验收通过 ({files[0].name}, {len(html)//1024}KB, {len(styles)} 个元素内联样式)")
        return 0
    finally:
        proc.terminate()


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
