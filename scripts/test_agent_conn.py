# 连接测试:验证 agentrouter.org 网关的 key/baseurl 是否可用(不打印密钥)
import asyncio, os, sys

def load_env(path=".env"):
    # .env 优先于 shell 环境(否则残留的旧 env 会覆盖新配置)
    with open(path) as f:
        for line in f:
            line = line.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            k, v = line.split("=", 1)
            os.environ[k.strip()] = v.strip()

async def main():
    load_env()
    base = os.environ.get("LOCAL_FRAMER_BASE_URL", "")
    key = os.environ.get("LOCAL_FRAMER_API_KEY", "")
    print(f"base_url = {base}")
    print(f"api_key  = {'已设置(长度 %d)' % len(key) if key else '缺失'}")
    if not key:
        sys.exit(1)

    from anthropic import AsyncAnthropic
    client = AsyncAnthropic(
        api_key=key,
        base_url=base or None,
    )

    # 1) 列表模型 — 验证 baseurl + 鉴权
    try:
        models = await client.models.list(limit=5)
        names = [m.id for m in models.data]
        print(f"models.list OK → {len(names)} 个模型(前5): {', '.join(names[:5])}")
    except Exception as e:
        print(f"models.list 失败: {type(e).__name__}: {e}")
        sys.exit(1)

    # 2) 最小消息调用 — 验证能真正生成
    try:
        msg = await client.messages.create(
            model=os.environ.get("LF_MODEL", "claude-sonnet-4-5"),
            max_tokens=16,
            messages=[{"role": "user", "content": "reply with exactly: pong"}],
        )
        text = "".join(b.text for b in msg.content if b.type == "text")
        print(f"messages.create OK → {text!r} (model={msg.model}, usage={msg.usage})")
    except Exception as e:
        print(f"messages.create 失败: {type(e).__name__}: {e}")
        sys.exit(1)

asyncio.run(main())
