"""单股票实验的命令行处理；输出完整结果，并保存一份本地采集记录。"""

import json
import logging
import sys
from io import TextIOWrapper
from pathlib import Path

from pydantic import ValidationError

from stockpilot.data.daily_bars import fetch_daily_bars
from stockpilot.schemas.market import DailyBarsRequest


def run_fetch(path: Path, logger: logging.Logger) -> int:
    """0=取得合法行情，1=未取得可用行情，2=输入或本地保存失败。"""
    try:
        request = DailyBarsRequest.model_validate_json(
            path.read_text(encoding="utf-8-sig"), strict=True
        )
    except (OSError, UnicodeError):
        print("无法读取 UTF-8 请求文件", file=sys.stderr)
        return 2
    except ValidationError as exc:
        # 输入失败时还没联网；只输出字段和规则，不回显原始字段值。
        issues = [
            {"field": ".".join(map(str, error["loc"])) or "$", "message": error["msg"]}
            for error in exc.errors(include_input=False, include_context=False)
        ]
        payload = {"status": "error", "error_code": "INVALID_REQUEST", "issues": issues}
        exit_code = 2
    else:
        result = fetch_daily_bars(request)
        payload = result.model_dump(mode="json")
        exit_code = 0 if result.status == "ok" else 1
        # 这是本地实验记录，不是第二单元要实现的带哈希冻结快照。
        # 成功和失败都保存；UUID 文件名 + x 模式防止覆盖既有记录。
        output_path = Path("data/probes") / f"daily-bars-{result.collection_id}.json"
        try:
            output_path.parent.mkdir(parents=True, exist_ok=True)
            with output_path.open("x", encoding="utf-8") as file:
                json.dump(payload, file, ensure_ascii=False, indent=2, allow_nan=False)
        except OSError:
            print("采集结果未能保存到 data/probes，请检查本地目录权限", file=sys.stderr)
            exit_code = 2
        else:
            logger.info(json.dumps({"event": "daily_bars_saved", "path": str(output_path)}))
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    print(json.dumps(payload, ensure_ascii=False, indent=2, allow_nan=False))
    return exit_code
