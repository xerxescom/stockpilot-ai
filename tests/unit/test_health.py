"""在进程内请求健康接口，验证 HTTP 状态及能力说明，无需监听端口。"""

import asyncio

import httpx

from stockpilot.api.main import app


def test_health_declares_only_current_capability():
    async def request():
        # 请求直接交给 app，testserver 只是构造 URL 的基址，不会访问外部服务器。
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            return await client.get("/health")

    # 普通 pytest 函数用 asyncio.run 执行异步请求，无需额外的异步测试插件。
    response = asyncio.run(request())
    assert response.status_code == 200
    assert response.json() == {
        "status": "ok",
        "phase": "1",
        "capability": "offline_input_validation",
    }
