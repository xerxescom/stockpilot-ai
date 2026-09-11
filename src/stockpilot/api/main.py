"""Phase 1 的 Web 入口：只提供健康检查，研究输入校验通过 CLI 运行。"""

from fastapi import FastAPI

app = FastAPI(title="StockPilot AI", version="0.1.0")


@app.get("/health")
def health() -> dict[str, str]:
    """说明应用可响应及当前能力，不代表行情可用或已经生成推荐。"""
    return {"status": "ok", "phase": "1", "capability": "offline_input_validation"}
