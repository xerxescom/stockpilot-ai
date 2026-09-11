"""最小配置：Phase 1 只需要日志级别，不提前引入模型或数据库配置。"""

import os


def get_log_level() -> str:
    """读取进程环境变量；未设置时使用 INFO，不自动加载 .env 文件。"""
    level = os.environ.get("STOCKPILOT_LOG_LEVEL", "INFO").upper()
    if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
        # 固定错误信息不包含用户填入的原始值，避免误填敏感内容后被输出。
        raise ValueError("STOCKPILOT_LOG_LEVEL must be DEBUG/INFO/WARNING/ERROR/CRITICAL")
    return level
