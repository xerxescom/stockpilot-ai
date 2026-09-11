"""命令行入口：负责参数、文件读取和输出，不承担具体的研究校验规则。

示例：stockpilot validate tests/fixtures/research_input.json
"""

import argparse
import json
import sys
from io import TextIOWrapper
from pathlib import Path

from stockpilot.config import get_log_level
from stockpilot.logging import configure_logging, log_validation
from stockpilot.schemas.common import DataQualityIssue
from stockpilot.validation import make_result, validate_input


def main(argv: list[str] | None = None) -> int:
    """返回进程退出码：0=通过，1=输入校验失败，2=读取或配置错误。

    argv 为 None 时读取命令行参数；测试可直接传列表，无需每次创建子进程。
    """
    parser = argparse.ArgumentParser(description="StockPilot offline input validator")
    # 当前只有 validate 子命令，解析后 args.path 是 pathlib.Path 对象。
    subparsers = parser.add_subparsers(dest="command", required=True)
    validate_parser = subparsers.add_parser("validate", help="Validate a UTF-8 research JSON file")
    validate_parser.add_argument("path", type=Path)
    args = parser.parse_args(argv)

    try:
        logger = configure_logging(get_log_level())
    except ValueError as exc:
        # 配置错误意味着程序无法按预期启动，不属于研究输入的业务错误。
        print(str(exc), file=sys.stderr)
        return 2

    try:
        # utf-8-sig 同时兼容普通 UTF-8 和 Windows 编辑器可能写入的 UTF-8 BOM。
        raw_json = args.path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        # 文件没读成功，还没有可信 run_id。用固定说明，不回显系统异常细节。
        result = make_result(
            None,
            [
                DataQualityIssue(
                    issue_id="issue-1",
                    field="$",
                    category="io",
                    code="INPUT_READ_ERROR",
                    message="无法读取 UTF-8 输入文件，请检查路径、权限与编码",
                )
            ],
        )
        exit_code = 2
    else:
        # 只有文件读取成功才进入校验；结构失败和业务失败都返回退出码 1。
        result = validate_input(raw_json)
        exit_code = 0 if result["status"] == "valid" else 1

    # stdout 留给 JSON 结果，stderr 留给日志，管道读取结果时不会混入诊断消息。
    # 固定真实输出流的编码，避免 Windows 重定向时用本地编码写出中文。
    # 测试或调用方可能传入 StringIO 等文本流，它们无需配置字节编码。
    if isinstance(sys.stdout, TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    # 保留中文字符；ensure_ascii=False 不影响结果作为合法 JSON 被程序读取。
    print(json.dumps(result, ensure_ascii=False, indent=2))
    log_validation(logger, result)
    return exit_code


if __name__ == "__main__":
    # 将函数返回值交给操作系统，使脚本可以通过退出码判断本次验证是否成功。
    raise SystemExit(main())
