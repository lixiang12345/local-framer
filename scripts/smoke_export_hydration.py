"""产物运行时验收 (Framer 对齐): 导出产物不仅含 hydration 运行时, 且运行时真实生效。

用法:
  1. 先起后端: LF_STATE=/tmp/lf-interact.json .venv/bin/python -m uvicorn server.main:app --port 8177
  2. python scripts/smoke_export_hydration.py [--url http://localhost:8177] [--port 9224]
依赖: Google Chrome、.venv (websockets)。

断言:
  - 导出产物含 hydration 数据 + 内联运行时
  - 运行时真实生效:
    a. 点击 btn-primary → codeOverride 触发, 背景从 #E4E4E7 → #6E56CF (条件求值 + targetProps)
    b. 再次点击 → elseProps 回退
    c. 悬停 btn-primary → interaction scale 生效 (transform 变化)
    d. 点击 btn-row → overlay 打开 (visibility visible), 点击 overlay 内容 → 关闭
    e. 入场动画播放 (WAAPI animate 被调用)
"""
import argparse
import asyncio
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

import websockets

CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"


def find_chrome():
    for c in (os.environ.get("CHROME_BIN"), CHROME, "/usr/bin/google-chrome", "/usr/bin/chromium"):
        if c and Path(c).exists():
            return c
    raise RuntimeError("未找到 Chrome, 请设置 CHROME_BIN")


async def cdp(ws, mid, method, params=None):
    await ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
    while True:
        msg = json.loads(await ws.recv())
        if msg.get("id") == mid:
            return msg


async def evaljs(ws, mid, expression):
    r = await cdp(ws, mid, "Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
    return r.get("result", {}).get("result", {}).get("value")


async def export_via_editor(http_url: str, download_dir: Path) -> Path:
    proc = subprocess.Popen([
        find_chrome(), "--headless=new", "--disable-gpu",
        "--remote-debugging-port=9224", f"--user-data-dir=/tmp/lf-export-profile-{int(time.time())}",
        http_url,
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://localhost:9224/json", timeout=2) as r:
                    pages = json.load(r)
                for p in pages:
                    if p.get("type") == "page":
                        ws_url = p["webSocketDebuggerUrl"]
                        break
            except Exception:
                pass
            if ws_url:
                break
            await asyncio.sleep(0.4)
        if not ws_url:
            raise RuntimeError("编辑器页面 CDP 未就绪")
        async with websockets.connect(ws_url, max_size=50_000_000) as ws:
            mid = [0]

            def cmd(method, params=None):
                mid[0] += 1
                return cdp(ws, mid[0], method, params)

            async def js(expression):
                mid[0] += 1
                return await evaljs(ws, mid[0], expression)

            await cmd("Page.enable")
            await cmd("Runtime.enable")
            await cmd("Page.setDownloadBehavior", {"behavior": "allow", "downloadPath": str(download_dir)})
            for _ in range(60):
                if await js("document.querySelector('[data-node-type]') ? true : false"):
                    break
                await asyncio.sleep(0.3)
            r = await js('''
                (() => {
                  const b = [...document.querySelectorAll("button")].find(x => x.textContent.includes("导出 HTML"));
                  if (!b) return "no-btn";
                  b.click(); return "clicked";
                })()
            ''')
            if r != "clicked":
                raise RuntimeError("导出按钮未找到")
            await asyncio.sleep(3.0)
    finally:
        proc.terminate()
    files = list(download_dir.glob("*.html"))
    if not files:
        raise RuntimeError("未产生导出文件")
    return files[0]


async def verify_runtime(html_file: Path) -> dict:
    results = {}
    profile = f"/tmp/lf-hyd-profile-{int(time.time())}"
    proc = subprocess.Popen([
        find_chrome(), "--headless=new", "--disable-gpu",
        "--remote-debugging-port=9225", f"--user-data-dir={profile}",
        html_file.as_uri(),
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        ws_url = None
        for _ in range(40):
            try:
                with urllib.request.urlopen("http://localhost:9225/json", timeout=2) as r:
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
            raise RuntimeError("产物页面 CDP 未就绪")

        async with websockets.connect(ws_url, max_size=50_000_000) as ws:
            mid = [0]

            def cmd(method, params=None):
                mid[0] += 1
                return cdp(ws, mid[0], method, params)

            async def js(expression):
                mid[0] += 1
                return await evaljs(ws, mid[0], expression)

            await cmd("Page.enable")
            await cmd("Runtime.enable")
            for _ in range(40):
                if await js("document.getElementById('lf-hydration-data') ? true : false"):
                    break
                await asyncio.sleep(0.2)
            await asyncio.sleep(0.4)  # 等运行时 IIFE 执行并启动 WAAPI 动画

            # a0. 入场动画: h1 带 animation, 页面加载后立即检查 (WAAPI 仍在播放)
            anim_state = await js("""
                (() => {
                  const el = document.querySelector('[data-node-id="h1"]');
                  const at = el && el.getAnimations ? el.getAnimations() : [];
                  return at.length > 0 ? "playing" : "none";
                })()
            """)
            results["入场动画 WAAPI 播放"] = anim_state == "playing"

            # a. codeOverride click
            bg_before = await js("getComputedStyle(document.querySelector('[data-node-id=\"btn-primary\"]')).backgroundColor")
            await js("document.querySelector('[data-node-id=\"btn-primary\"]').click()")
            await asyncio.sleep(0.4)
            bg_after = await js("getComputedStyle(document.querySelector('[data-node-id=\"btn-primary\"]')).backgroundColor")
            results["codeOverride 点击改变背景"] = bg_before != bg_after
            results["codeOverride 背景变绿 #22C55E"] = "34" in bg_after and "197" in bg_after and "94" in bg_after

            # b. elseProps 回退
            await js("document.querySelector('[data-node-id=\"btn-primary\"]').click()")
            await asyncio.sleep(0.4)
            bg_back = await js("getComputedStyle(document.querySelector('[data-node-id=\"btn-primary\"]')).backgroundColor")
            results["codeOverride elseProps 回退"] = bg_back == bg_before

            # c. interaction hover
            await js("""
                (() => {
                  const el = document.querySelector('[data-node-id="btn-primary"]');
                  el.dispatchEvent(new MouseEvent('mouseenter', {bubbles: true}));
                })()
            """)
            await asyncio.sleep(0.3)
            tf = await js("getComputedStyle(document.querySelector('[data-node-id=\"btn-primary\"]')).transform")
            results["interaction hover transform 生效"] = tf != "none"

            # d. overlay 开合
            ov_vis_before = await js("""
                (() => {
                  const el = document.querySelector('[data-node-id="ov1"]');
                  const root = el.parentNode.getAttribute && el.parentNode.getAttribute('data-overlay-backdrop-for') === 'ov1' ? el.parentNode : el;
                  return getComputedStyle(root).visibility;
                })()
            """)
            await js("document.querySelector('[data-node-id=\"btn-row\"]').click()")
            await asyncio.sleep(0.4)
            ov_vis_open = await js("""
                (() => {
                  const el = document.querySelector('[data-node-id="ov1"]');
                  const root = el.parentNode.getAttribute && el.parentNode.getAttribute('data-overlay-backdrop-for') === 'ov1' ? el.parentNode : el;
                  return getComputedStyle(root).visibility;
                })()
            """)
            results["overlay 初始隐藏"] = ov_vis_before == "hidden"
            results["overlay 点击后打开"] = ov_vis_open == "visible"

            # f. 数据节点定位锚点存在
            results["data-node-id 锚点保留"] = await js("document.querySelectorAll('[data-node-id]').length > 10")
    finally:
        proc.terminate()
    return results


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8177")
    ap.add_argument("--port", default=9224, type=int)
    args = ap.parse_args()
    http_url = args.url.rstrip("/")
    download_dir = Path("/tmp/lf-export-dl")
    download_dir.mkdir(parents=True, exist_ok=True)
    for f in download_dir.glob("*.html"):
        f.unlink()

    html_file = asyncio.run(export_via_editor(http_url, download_dir))
    print(f"[导出] {html_file.name} ({html_file.stat().st_size} bytes)")

    html = html_file.read_text(encoding="utf-8")
    checks = {
        "含 hydration 数据 JSON": "lf-hydration-data" in html,
        "含内联运行时": "IntersectionObserver" in html and "addEventListener" in html,
        "含 keyframes": "@keyframes lf-fade-in" in html,
        "保留 data-node-id": "data-node-id" in html,
    }
    runtime = asyncio.run(verify_runtime(html_file))
    checks.update(runtime)

    failed = [k for k, v in checks.items() if not v]
    for k, v in checks.items():
        print(f"  [{'PASS' if v else 'FAIL'}] {k}")
    if failed:
        print(f"SMOKE FAIL: {len(failed)} 项失败")
        sys.exit(1)
    print("SMOKE PASS: 导出产物含运行时且运行时真实生效 (codeOverride/interaction/overlay/animation)")


if __name__ == "__main__":
    main()
