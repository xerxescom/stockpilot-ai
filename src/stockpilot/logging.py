"""将少量诊断字段写入 stderr，让日志与 stdout 的业务结果分开。"""

import json
import logging
import sys
from datetime import UTC, datetime


def configure_logging(level: str) -> logging.Logger:
    """配置项目自己的 logger，不修改 FastAPI 等库使用的根 logger。"""
    logger = logging.getLogger("stockpilot")
    # 测试可能多次调用 main；先清掉旧 handler，避免一条日志被重复输出。
    logger.handlers.clear()
    handler = logging.StreamHandler(sys.stderr)
    # 日志消息已经是完整 JSON，不再加文字前缀，保证每行可以直接解析。
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(level)
    logger.propagate = False  # 不再交给根 logger 输出第二遍。
    return logger


def log_validation(logger: logging.Logger, result: dict) -> None:
    """只记录运行 ID、状态和问题数等字段，不直接输出整个 result 或环境配置。"""
    logger.log(
        # WARNING 是日志级别；问题本身仍是 severity=error，输入不会因此被放行。
        logging.WARNING if result["issues"] else logging.INFO,
        json.dumps(
            {
                # 日志时间表示这次校验何时执行，与研究的信息截点 as_of 不同。
                "timestamp": datetime.now(UTC).isoformat(),
                "event": "input_validation",
                "run_id": result["run_id"],
                "status": result["status"],
                "issue_count": len(result["issues"]),
            }
        ),
    )
