"""离线校验主流程：先检查 JSON/字段结构，再检查跨字段业务关系。

建议从 validate_input 开始读，再看 check_business_rules。
本模块不访问文件、网络或模型；CLI 读完文件后把 JSON 字符串传进来。
"""

import json
from datetime import timedelta, timezone
from uuid import UUID

from pydantic import TypeAdapter, ValidationError

from stockpilot.schemas.common import DataQualityIssue, EvidenceRef, ResearchInput

# 把 TypedDict 和其中的 Pydantic 模型组合成可执行的校验器，重复调用时复用。
# 同时读取 ResearchInput 上 @with_config 附加的配置；实际校验在 validate_json 时执行。
INPUT_ADAPTER = TypeAdapter(ResearchInput)
# 本阶段将研究日按 UTC+8 判断，避免运行机器的本地时区改变结果。
BEIJING = timezone(timedelta(hours=8))


def check_business_rules(data: ResearchInput) -> list[DataQualityIssue]:
    """接收已通过结构校验的数据，返回全部业务问题；空列表代表无问题。

    例如：C 的时间格式正确，但次日才被观察到，不适用于当天 20:30 的研究。
    调用方须先完成结构校验，这里不会重新解析字符串或检查缺失字段。
    """
    context = data["context"]
    issues: list[DataQualityIssue] = []

    def reject(field: str, code: str, message: str, evidence: EvidenceRef | None = None) -> None:
        """将问题追加到本次列表；不抛异常，以便一次报告多处业务错误。"""
        # 内部函数直接使用外层 issues，集中处理编号与证据上下文，避免重复代码。
        issues.append(
            DataQualityIssue(
                issue_id=f"issue-{len(issues) + 1}",
                field=field,
                category="business",
                code=code,
                message=message,
                evidence_id=evidence.evidence_id if evidence else None,
                source=evidence.source if evidence else None,
                first_observed_at=evidence.first_observed_at if evidence else None,
            )
        )

    # 先转为北京时间再取日期。例如 UTC 16:30 已经属于北京时间次日。
    if context.trade_date != context.as_of.astimezone(BEIJING).date():
        reject("context.trade_date", "TRADE_DATE_MISMATCH", "研究日必须等于截点的北京时间日期")
    # 只检查先后关系；是否周末、节假日要等引入真实交易日历后才能判断。
    if context.next_trade_date <= context.trade_date:
        reject("context.next_trade_date", "NEXT_DATE_NOT_LATER", "下一交易日必须晚于研究日")

    # 避免同一证据 ID 被重复引用，也避免同一 ID 指向两份不同内容。
    seen_ids: set[str] = set()
    for index, evidence in enumerate(data["evidence"]):
        prefix = f"evidence.{index}"  # 让错误能定位到原输入中的第几条证据。
        if evidence.evidence_id in seen_ids:
            reject(f"{prefix}.evidence_id", "DUPLICATE_EVIDENCE_ID", "证据 ID 重复", evidence)
        seen_ids.add(evidence.evidence_id)

        # 两个时间分别检查：已发布不等于系统已取得，不能只检查其中一个。
        # 使用 > 而非 >=：恰好等于 as_of 可以通过。带时区时间按实际时刻比较。
        for field in ("published_at", "first_observed_at"):
            if getattr(evidence, field) > context.as_of:
                reject(
                    f"{prefix}.{field}",
                    "EVIDENCE_AFTER_AS_OF",
                    "证据时间晚于本次研究截点",
                    evidence,
                )
        # 针对公开披露证据，观察早于该版本发布视为时间矛盾，需要修正输入。
        if evidence.first_observed_at < evidence.published_at:
            reject(
                f"{prefix}.first_observed_at",
                "OBSERVED_BEFORE_PUBLISHED",
                "首次观察时间不能早于该版本的发布时间",
                evidence,
            )
        # 一条证据可以涉及多家公司，只需与目标股票至少有一个交集。
        # 此处只能检查输入标签的关联，不能证明原文确实讨论了这些公司。
        if not set(evidence.symbols).intersection(context.symbols):
            reject(
                f"{prefix}.symbols",
                "SYMBOL_MISMATCH",
                "证据未关联本次研究的任何目标股票",
                evidence,
            )
    return issues


def make_result(run_id: str | None, issues: list[DataQualityIssue]) -> dict:
    """把成功和失败统一成同一种返回格式，方便 CLI 和测试读取。"""
    return {
        "status": "invalid" if issues else "valid",
        "run_id": run_id,
        "message": "输入验证失败" if issues else "输入验证通过（未生成股票推荐）",
        # json 模式将日期等对象转换为 JSON 可序列化的值；返回的仍是字典列表。
        "issues": [issue.model_dump(mode="json") for issue in issues],
    }


def _read_run_id(raw_json: str) -> str | None:
    """整份输入失败时，仍尝试保留一个格式合法的运行 ID，方便查日志。

    这只是诊断信息提取，不表示输入通过校验；任意原始字符串不会被当成 ID 输出。
    """
    try:
        value = json.loads(raw_json)["context"]["run_id"]
        return str(UUID(value)) if isinstance(value, str) else None
    except (ValueError, TypeError, KeyError):
        # JSON 损坏、顶层不是字典、字段缺失或 UUID 非法时，都使用空 ID。
        return None


def validate_input(raw_json: str) -> dict:
    """唯一校验入口：输入 JSON 文本，输出状态、运行 ID 和问题列表。"""
    try:
        # 第一步：严格解析。ISO 日期/时间字符串可转成对应对象，数字时间戳拒绝。
        # 成功后 context 和每项 evidence 已是模型对象，不再是未经校验的字典。
        data = INPUT_ADAPTER.validate_json(raw_json, strict=True)
    except ValidationError as exc:
        issues = []
        # 不携带原始字段值或异常上下文，避免错误信息泄漏输入内容。
        for index, error in enumerate(exc.errors(include_input=False, include_context=False)):
            # 将库的错误类型映射为项目原因代码和简短中文说明。
            error_type = error["type"]
            if error_type == "missing":
                code, message = "MISSING_FIELD", "缺少必填字段"
            elif error_type == "timezone_aware":
                code, message = "TIMEZONE_REQUIRED", "时间必须显式包含时区"
            elif error_type.startswith(("datetime", "date_")):
                code, message = "INVALID_TIME", "日期或时间格式非法"
            elif error_type == "json_invalid":
                code, message = "INVALID_JSON", "输入不是合法 JSON"
            elif error_type == "extra_forbidden":
                code, message = "UNKNOWN_FIELD", "存在契约未定义的字段"
            else:
                code, message = "INVALID_FIELD", "字段类型、格式或取值不符合契约"
            issues.append(
                DataQualityIssue(
                    issue_id=f"issue-{index + 1}",
                    # loc 如 ("evidence", 0, "source")；空路径用 $ 表示整个输入。
                    field=".".join(str(part) for part in error["loc"]) or "$",
                    category="structure",
                    code=code,
                    message=message,
                )
            )
        # 结构不合法就直接返回，不拿缺失或错误类型的数据继续做业务判断。
        return make_result(_read_run_id(raw_json), issues)
    # 第二步：字段都合法之后，再判断这些证据能否用于本次研究。
    return make_result(str(data["context"].run_id), check_business_rules(data))
