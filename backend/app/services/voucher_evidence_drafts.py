"""抽凭 AI 草稿：单笔检查记录与表级小结（spec voucher-evidence-recognition-ai 任务 7）。

两段文字都经登记任务 ``voucher.check_note`` / ``voucher.sample_summary`` 生成。
写入前用 ``ai_task_verifier`` 的事实校验：金额、日期、主体必须来自本次样本与账面。
笔数另核「N 笔」是否等于本次算出的样本笔数、关键项目全查笔数或异常笔数。
校验不过不改行、不改结论区。

错报上限只调用 ``sampling_methodology`` 的间隔与可信赖度系数，不另放一套泊松表。
有异常时不改行上的异常判定列和结论列，只返回现成处置入口（``VoucherDispositionButton`` /
``a13:push-misstatement``），不新建错报或调整分录。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal

from app.services.ai_task_executor import invoke_ai_task
from app.services.ai_task_registry import get_ai_task_spec
from app.services.ai_task_verifier import _fact_tokens, _normalize_number, verify_ai_output
from app.services.sampling_methodology import compute_mus_interval, reliability_factor
from app.services.voucher_sampling_ledger_rows import SUPPORT_KEYS

AI_DRAFT_PREFIX = "【AI 草稿】"
REVIEW_PENDING = "待复核"
CHECK_NOTE_TASK = "voucher.check_note"
SAMPLE_SUMMARY_TASK = "voucher.sample_summary"

#: 异常说明优先于支持性文件栏。行上没有的键不新造（页面保存会丢掉）。
_EXCEPTION_KEYS = ("abnormalDesc", "abnormalNote")
_COUNT_RE = re.compile(r"(?<![\d.])(\d+)\s*笔")
_YUAN_RE = re.compile(r"(?<![\d.])(\d+(?:\.\d+)?)\s*元")
_DISPOSITION = {
    "available": True,
    "component": "VoucherDispositionButton",
    "a13_event": "a13:push-misstatement",
    "adjustment_entry": "existing",
}


@dataclass(frozen=True)
class DraftWrite:
    written: bool
    text: str | None = None
    field: str | None = None
    reason: str | None = None
    disposition: dict | None = None


@dataclass(frozen=True)
class FactPack:
    """本次样本与账面里允许出现的事实。模型草稿只能引用这里的数字。"""

    line_text: str
    summary_text: str
    sample_count: int
    coverage: str
    key_full_count: int
    exception_count: int
    exception_amount: str
    upper_limit: str | None
    expand_sample: bool | None
    counts: frozenset[int]


def _dec(value) -> Decimal:
    try:
        number = Decimal(str(value if value not in (None, "") else 0))
    except Exception:
        return Decimal("0")
    return number if number.is_finite() else Decimal("0")


def _q2(value: Decimal) -> str:
    return format(value.quantize(Decimal("0.01"), rounding=ROUND_HALF_EVEN), "f")


def _money(value) -> str:
    return _q2(_dec(value))


def with_draft_prefix(text: str) -> str:
    body = (text or "").strip()
    if body.startswith(AI_DRAFT_PREFIX):
        return body
    return f"{AI_DRAFT_PREFIX}{body}"


def strip_draft_prefix(text: str) -> str:
    return (text or "").replace(AI_DRAFT_PREFIX, "").strip()


def _line_amounts(sample: dict) -> tuple[str, str | None, str | None]:
    book = _money(sample.get("book_amount"))
    document = sample.get("document_amount")
    doc = None if document in (None, "") else _money(document)
    stated = sample.get("difference")
    if stated not in (None, ""):
        diff = _money(stated)
    elif doc is not None and _dec(doc) != _dec(book):
        diff = _money(abs(_dec(doc) - _dec(book)))
    else:
        stated_error = sample.get("misstatement")
        diff = None if stated_error in (None, "", "0", "0.00") else _money(stated_error)
    return book, doc, diff


def _is_exception(sample: dict) -> bool:
    _book, doc, diff = _line_amounts(sample)
    if diff is not None and _dec(diff) != 0:
        return True
    if sample.get("counterparty_book") and sample.get("counterparty"):
        if str(sample["counterparty_book"]).strip() != str(sample["counterparty"]).strip():
            return True
    book_date = str(sample.get("book_date") or sample.get("voucher_date") or "")
    doc_date = str(sample.get("document_date") or "")
    if book_date and doc_date and doc_date > book_date:
        return True
    return bool(sample.get("exception"))


def mus_upper_limit(
    samples: list[dict],
    *,
    tolerable: str | None,
    confidence: float = 0.95,
    expected: str = "0",
) -> dict[str, str | None]:
    """MUS 错报上限。间隔与可信赖度系数只取 ``sampling_methodology``。

    组成与前端 ``projectMisstatement(..., 'mus')`` 相同：高值层错报不外推，
    常规层按污染率乘间隔，上限 = 推断额 + 基本准备 + 增量准备。
    没有可容忍错报时不算上限（不把 0 当成已经评价）。
    """
    interval = compute_mus_interval(tolerable or "0", confidence, expected or "0")
    empty = {
        "interval": interval,
        "projected": None,
        "basic_precision": None,
        "incremental_allowance": None,
        "upper_limit": None,
    }
    if _dec(interval) <= 0:
        return empty
    step = _dec(interval)
    base = _dec(str(reliability_factor(confidence, 0)))
    increment = _dec(str(reliability_factor(confidence, 1))) - base
    extra = increment - 1 if increment > 1 else Decimal("0")
    projected_sampling = Decimal("0")
    incremental = Decimal("0")
    known = Decimal("0")
    for sample in samples:
        book = _dec(sample.get("book_amount"))
        error = _dec(sample.get("misstatement"))
        if sample.get("high_value"):
            if error > 0:
                known += error
            continue
        if book <= 0 or error <= 0:
            tainting = Decimal("0")
        else:
            ratio = error / book
            tainting = Decimal("1") if ratio >= 1 else ratio
        contrib = tainting * step
        projected_sampling += contrib
        incremental += extra * contrib
    projected = projected_sampling + known
    if projected < 0:
        projected = Decimal("0")
    basic = base * step
    upper = _dec(_q2(projected)) + _dec(_q2(basic)) + _dec(_q2(incremental))
    return {
        "interval": interval,
        "projected": _q2(projected),
        "basic_precision": _q2(basic),
        "incremental_allowance": _q2(incremental),
        "upper_limit": _q2(upper),
    }


def _expand_label(expand: bool | None) -> str:
    if expand is True:
        return "需要扩大样本"
    if expand is False:
        return "不需要扩大样本"
    return "是否扩大样本无法判断"


def _line_block(sample: dict) -> str:
    book, doc, diff = _line_amounts(sample)
    parts = [
        f"凭证号 {sample.get('voucher_no') or '无'}",
        f"记账日期 {sample.get('book_date') or sample.get('voucher_date') or '无'}",
        f"账面金额 {book}",
    ]
    if doc is not None:
        parts.append(f"单据金额 {doc}")
    if diff is not None:
        parts.append(f"差额 {diff}")
    if sample.get("document_date"):
        parts.append(f"单据日期 {sample['document_date']}")
    if sample.get("counterparty"):
        parts.append(f"单据对方 {sample['counterparty']}")
    if sample.get("counterparty_book"):
        parts.append(f"账面对方 {sample['counterparty_book']}")
    notes: list[str] = []
    book_date = str(sample.get("book_date") or sample.get("voucher_date") or "")
    doc_date = str(sample.get("document_date") or "")
    if book_date and doc_date and doc_date > book_date:
        notes.append("发票日期晚于记账日")
    if sample.get("counterparty") and sample.get("counterparty_book"):
        if str(sample["counterparty"]).strip() != str(sample["counterparty_book"]).strip():
            notes.append("对方单位不符")
    if doc is not None and _dec(doc) != _dec(book):
        notes.append("金额与账面不一致")
    if notes:
        parts.append("差异：" + "、".join(notes))
    if sample.get("key_full_check"):
        parts.append("关键项目全查")
    return "，".join(parts)


def build_fact_pack(
    samples: list[dict] | None,
    books: list[dict] | None = None,
    *,
    population: str | None = None,
    tolerable: str | None = None,
    confidence: float = 0.95,
    expected: str = "0",
) -> FactPack:
    rows = [item for item in (samples or []) if isinstance(item, dict)]
    book_rows = [item for item in (books or []) if isinstance(item, dict)]
    exceptions = [item for item in rows if _is_exception(item)]
    exception_amount = sum((_dec(_line_amounts(item)[2] or 0) for item in exceptions), Decimal("0"))
    coverage = sum((_dec(item.get("book_amount")) for item in rows), Decimal("0"))
    key_full = sum(1 for item in rows if item.get("key_full_check"))
    mus = mus_upper_limit(rows, tolerable=tolerable, confidence=confidence, expected=expected)
    upper = mus["upper_limit"]
    expand: bool | None = None
    if upper is not None and tolerable not in (None, "") and _dec(tolerable) > 0:
        expand = _dec(upper) > _dec(tolerable)
    line_lines = [_line_block(item) for item in rows]
    for book in book_rows:
        line_lines.append(
            "整张凭证 "
            f"凭证号 {book.get('voucher_no') or '无'}，"
            f"日期 {book.get('voucher_date') or '无'}，"
            f"借贷合计 {_money(book.get('amount'))}（含其他分录，不是本行金额，不用于判断本行差异）"
            + (f"，对方 {book['counterparty']}" if book.get("counterparty") else "")
        )
    line_text = "\n".join(line_lines) if line_lines else "本次没有样本"
    summary_lines = [
        line_text,
        f"样本笔数：{len(rows)}",
        f"金额覆盖：{_q2(coverage)}",
        f"关键项目全查笔数：{key_full}",
        f"异常笔数：{len(exceptions)}",
        f"异常金额：{_q2(exception_amount)}",
        f"错报上限：{upper if upper is not None else '未计算'}",
        f"是否扩大样本：{_expand_label(expand)}",
    ]
    if population not in (None, ""):
        summary_lines.append(f"总体金额：{_money(population)}")
    if tolerable not in (None, ""):
        summary_lines.append(f"可容忍错报：{_money(tolerable)}")
    if upper is not None:
        summary_lines.append(f"抽样间隔：{mus['interval']}")
    counts = frozenset({len(rows), key_full, len(exceptions)})
    return FactPack(
        line_text=line_text,
        summary_text="\n".join(summary_lines),
        sample_count=len(rows),
        coverage=_q2(coverage),
        key_full_count=key_full,
        exception_count=len(exceptions),
        exception_amount=_q2(exception_amount),
        upper_limit=upper,
        expand_sample=expand,
        counts=counts,
    )


def _expand_claim(text: str) -> bool | None:
    if "不需要扩大样本" in text:
        return False
    if "需要扩大样本" in text:
        return True
    return None


def _counts_and_small_amounts(text: str, corpus: str, counts: frozenset[int]) -> str | None:
    bad_counts = sorted({int(item) for item in _COUNT_RE.findall(text)} - set(counts))
    corpus_numbers, _dates = _fact_tokens(corpus)
    bad_yuan: list[str] = []
    for raw in _YUAN_RE.findall(text):
        normalized = _normalize_number(raw)
        if normalized and normalized not in corpus_numbers:
            bad_yuan.append(raw)
    problems = [f"{item}笔" for item in bad_counts] + bad_yuan
    if not problems:
        return None
    return "草稿里的笔数或金额不在本次样本与账面中：" + "、".join(problems[:8])


def facts_accept(text: str, corpus: str, counts: frozenset[int], task_code: str) -> tuple[bool, str | None]:
    """金额、日期、主体走平台事实校验；「N 笔」和个位数金额再对一次样本。"""
    outcome = verify_ai_output(
        get_ai_task_spec(task_code),
        text,
        user_prompt=corpus,
        system_addendum=None,
        context_documents=(),
        allowed_facts=_date_parts(corpus),
    )
    if outcome.status != "passed":
        return False, outcome.message
    extra = _counts_and_small_amounts(text, corpus, counts)
    if extra:
        return False, extra
    return True, None


def _target_field(row: dict) -> str | None:
    for key in _EXCEPTION_KEYS:
        if key in row:
            return key
    for key in SUPPORT_KEYS:
        if key in row:
            return key
    return None


def _disposition(pack: FactPack, row: dict | None) -> dict | None:
    """有异常时只给出处置入口，不改行上的异常判定列或结论列（R3.6：不自动勾核对项、不代写结论）。

    原先会把 isAbnormal / checkConclusion / auditConclusion 等改成异常值，等于替人下了结论。
    """
    if pack.exception_count <= 0:
        return None
    return {**_DISPOSITION, "exception_count": pack.exception_count}


def apply_check_note(row: dict, text: str, pack: FactPack) -> DraftWrite:
    """校验通过才把带前缀的草稿写入异常说明或支持性文件栏。"""
    body = (text or "").strip()
    if not body:
        return DraftWrite(False, reason="模型未返回检查记录")
    ok, reason = facts_accept(body, pack.line_text, pack.counts, CHECK_NOTE_TASK)
    if not ok:
        return DraftWrite(False, reason=reason)
    field = _target_field(row)
    if field is None:
        return DraftWrite(False, reason="这张表没有异常说明或支持性文件栏")
    current = str(row.get(field) or "").strip()
    if AI_DRAFT_PREFIX in current:
        # 再生成会叠出第二段草稿；也不替换旧草稿（分不清哪部分是人改过的）
        return DraftWrite(False, reason="这一行已有未确认的 AI 草稿，请先确认或手工删改后再生成")
    prefixed = with_draft_prefix(body)
    stored = current if prefixed in current else (f"{current}\n{prefixed}".strip() if current else prefixed)
    row[field] = stored
    return DraftWrite(True, text=stored, field=field, disposition=_disposition(pack, row))


def confirm_check_note(row: dict) -> bool:
    """人确认后去掉前缀。没有草稿前缀则不改。"""
    changed = False
    for key in (*_EXCEPTION_KEYS, *SUPPORT_KEYS):
        if key not in row or AI_DRAFT_PREFIX not in str(row.get(key) or ""):
            continue
        row[key] = strip_draft_prefix(str(row.get(key) or ""))
        changed = True
    return changed


def apply_sample_summary(area: dict, text: str, pack: FactPack) -> DraftWrite:
    """校验通过才写入结论区，状态保持待复核。"""
    body = (text or "").strip()
    if not body:
        return DraftWrite(False, reason="模型未返回抽凭小结")
    ok, reason = facts_accept(body, pack.summary_text, pack.counts, SAMPLE_SUMMARY_TASK)
    if not ok:
        return DraftWrite(False, reason=reason)
    claim = _expand_claim(body)
    if claim is not None and claim is not pack.expand_sample:
        return DraftWrite(False, reason="小结里的扩大样本判断与错报上限不符")
    prefixed = with_draft_prefix(body)
    area["conclusion_message"] = prefixed
    area["conclusion_confirmed"] = False
    area["review_status"] = REVIEW_PENDING
    return DraftWrite(
        True,
        text=prefixed,
        field="conclusion_message",
        disposition=_disposition(pack, None),
    )


def confirm_sample_summary(area: dict) -> bool:
    """去掉结论区草稿前缀。状态仍是待复核，不代替人工确认抽样结论。"""
    message = str(area.get("conclusion_message") or "")
    if AI_DRAFT_PREFIX not in message:
        return False
    area["conclusion_message"] = strip_draft_prefix(message)
    area["review_status"] = REVIEW_PENDING
    area["conclusion_confirmed"] = False
    return True


def _date_parts(corpus: str) -> list[str]:
    """事实里凭证日期的年、月。模型常把日期写成「2025年1月至11月」，校验器按数字逐个认，需另外放行。"""
    _numbers, dates = _fact_tokens(corpus)
    parts: set[str] = set()
    for day in dates:
        year, month, _d = day.split("-")
        parts.update({year, str(int(month))})
    return sorted(parts)


async def _invoke(task_code: str, corpus: str, *, role: str, failed: str) -> tuple[str | None, str]:
    """返回 (正文, 失败原因)。模型没调成功时给出平台的原因，不说成事实校验不过。"""
    invocation = await invoke_ai_task(
        task_code,
        user_prompt=corpus,
        role=role,
        action="draft",
        temperature=0.1,
        verifier_facts=_date_parts(corpus),
    )
    result = invocation.result
    if not result.succeeded:
        if result.error_code == "unverified_fact_token":
            return None, f"{failed}：{result.error_message}"
        return None, result.error_message or failed
    return result.text, failed


async def generate_check_note(
    row: dict,
    samples: list[dict],
    books: list[dict] | None = None,
    *,
    role: str,
    population: str | None = None,
    tolerable: str | None = None,
    confidence: float = 0.95,
    expected: str = "0",
) -> DraftWrite:
    pack = build_fact_pack(
        samples, books, population=population, tolerable=tolerable,
        confidence=confidence, expected=expected,
    )
    text, reason = await _invoke(CHECK_NOTE_TASK, pack.line_text, role=role, failed="检查记录未通过事实校验，未写入")
    if not text:
        return DraftWrite(False, reason=reason)
    return apply_check_note(row, text, pack)


async def generate_sample_summary(
    area: dict,
    samples: list[dict],
    books: list[dict] | None = None,
    *,
    role: str,
    population: str | None = None,
    tolerable: str | None = None,
    confidence: float = 0.95,
    expected: str = "0",
) -> DraftWrite:
    pack = build_fact_pack(
        samples, books, population=population, tolerable=tolerable,
        confidence=confidence, expected=expected,
    )
    text, reason = await _invoke(SAMPLE_SUMMARY_TASK, pack.summary_text, role=role, failed="抽凭小结未通过事实校验，未写入")
    if not text:
        return DraftWrite(False, reason=reason)
    return apply_sample_summary(area, text, pack)
