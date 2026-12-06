"""formula_grammar.py — 公式 token 正则 + 函数名集 + arity 映射 + WP/PREV 解析器（单一来源）

所有使用公式 token 解析的模块统一从此处导入，避免多处重复定义。
两类正则：
  - 求值正则：formula_engine / report_engine 使用（TB / SUM_TB / ROW / SUM_ROW 参数间允许空白，见下）
  - 宽松模式（允许空格）：address_registry 使用

ACNR M1 扩展（R10.2, R10.5）：
  - parse_wp_formula(): 真实解析器，支持 WP()/PREV() 2 参与 3 参
  - ParsedFormula dataclass: 解析结果结构化表示
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from enum import Enum

# ═══════════════════════════════════════════════════════════════════════════════
# 求值 token 正则（formula_engine / report_engine 求值路径）
# ═══════════════════════════════════════════════════════════════════════════════

# 🔴 TB / SUM_TB / ROW / SUM_ROW 参数间允许空白（spec deliverable-trio-generation-accuracy，2026-10-16）：
# 库内公式有 `TB('1231', '期末余额')` 写法，AST 内核本就接受；旧「无空格」正则匹配不上 ⇒
# report_engine 的 L2 预载跳过该 token ⇒ 内核按空 tb_data **静默求 0**。真实库 soe_standalone
# 资产减值准备表 10 行、现金流量表补充资料 15 行、权益变动表 2 行因此恒为 0（安徽坏账准备 2,896 万导出 0）。
TB_PATTERN = re.compile(r"TB\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)")
SUM_TB_PATTERN = re.compile(r"SUM_TB\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)")
ROW_PATTERN = re.compile(r"ROW\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)")
SUM_ROW_PATTERN = re.compile(r"SUM_ROW\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)")
REPORT_PATTERN = re.compile(r"REPORT\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22]\)")
NOTE_PATTERN = re.compile(r"NOTE\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22]\)")
WP_PATTERN = re.compile(r"WP\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22](?:,[\x27\x22]([^\x27\x22]+)[\x27\x22])?\)")
PREV_PATTERN = re.compile(r"PREV\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22](?:,[\x27\x22]([^\x27\x22]+)[\x27\x22])?\)")
AUX_PATTERN = re.compile(r"AUX\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]*?)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22]\)")
ADJ_PATTERN = re.compile(r"ADJ\([\x27\x22]([^\x27\x22]+)[\x27\x22],[\x27\x22]([^\x27\x22]+)[\x27\x22]\)")

# 有序 token 列表（SUM_ROW/SUM_TB 必须在 ROW/TB 之前以避免部分匹配）
#
# 🔴 **新 token 一律追加到末尾**。`formula_engine.get_formula_account_codes`
# 按**硬编码下标**取 pattern（`_TOKEN_PATTERNS[1]` = SUM_TB、`[2]` = TB），
# 在前部插入会让它静默取到错误的 pattern。该下标契约由
# `test_adj_formula_function.test_token_patterns_index_contract` 钉住。
#
# 🔴 加入本列表的 token **必须**在 `formula_engine._execute_regex` 里有对应
# `elif token_name == ...` 分支 —— 该函数的 `val` 初值是 `Decimal("0")` 且循环
# 末尾无条件替换，缺分支的 token 会被**静默替换成 0**（与 report_engine 的
# 「PREV/NOTE/WP/AUX 一律置 0」是同一类陷阱，但那处是有意的、这处是失手）。
TOKEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SUM_ROW", SUM_ROW_PATTERN),
    ("SUM_TB", SUM_TB_PATTERN),
    ("TB", TB_PATTERN),
    ("ROW", ROW_PATTERN),
    ("REPORT", REPORT_PATTERN),
    ("PREV", PREV_PATTERN),
    ("AUX", AUX_PATTERN),
    ("NOTE", NOTE_PATTERN),
    ("WP", WP_PATTERN),
    ("ADJ", ADJ_PATTERN),
]

# ═══════════════════════════════════════════════════════════════════════════════
# 宽松 token 正则（address_registry，允许参数间可选空格）
# ═══════════════════════════════════════════════════════════════════════════════

RELAXED_FORMULA_PATTERNS: dict[str, re.Pattern[str]] = {
    'TB': re.compile(r"TB\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)"),
    'SUM_TB': re.compile(r"SUM_TB\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)"),
    'ROW': re.compile(r"ROW\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)"),
    'SUM_ROW': re.compile(r"SUM_ROW\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)"),
    'REPORT': re.compile(r"REPORT\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*\)"),
    'NOTE': re.compile(r"NOTE\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*(?:,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22])?\s*\)"),
    'WP': re.compile(r"WP\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*(?:,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22])?\s*\)"),
    'AUX': re.compile(r"AUX\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*(?:,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22])?\s*\)"),
    'PREV': re.compile(r"PREV\(\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22]\s*(?:,\s*[\x27\x22]([^\x27\x22]+)[\x27\x22])?\s*\)"),
    # 🔴 **ADJ 刻意不在本表内**（2026-09-28 实测后撤回，
    #    spec tb-adjustment-column-formula-closure Phase 1 Task 1.7）。
    #
    #    本表不只是「宽松正则」——它同时是 **ACNR 地址域函数集**：
    #    `address_registry.formula_ref_to_uri` 遍历它做公式↔URI 互转，
    #    `acnr/formula_validation._NON_WP_FUNCS` 由它派生。
    #    而 ADJ **没有 ACNR URI 等价**（`formula_ref_to_uri` 的 if/elif 链无 ADJ
    #    分支 ⇒ 返 None）：调整额是按 `(科目, 调整类型)` 聚合的实时汇总，
    #    不是一个可寻址的坐标。加进来只会让 ADJ 白跑两条 ACNR 消费路径。
    #
    #    ADJ 的求值靠 `TOKEN_PATTERNS` 里的严格 `ADJ_PATTERN`（上方），
    #    与本表无关。若将来给 ADJ 设计了地址语义，加进本表时**必须同步**
    #    给 `formula_ref_to_uri` 加分支，否则 `validate_formula_refs` 会对
    #    每条 ADJ 公式报「悬空引用」（uri=None 时才不报）。
}

# ═══════════════════════════════════════════════════════════════════════════════
# 函数名集合 + arity 映射
# ═══════════════════════════════════════════════════════════════════════════════

FORMULA_FUNCTION_NAMES: frozenset[str] = frozenset({
    "TB", "SUM_TB", "ROW", "SUM_ROW", "REPORT",
    "NOTE", "WP", "PREV", "AUX",
    "ABS", "ROUND", "MAX", "MIN", "IF",
})

# spec: unified-formula-registry Phase 1 · Task 3 → S1 ADR-FGR-01
# 从 formula_function_catalog 派生（单一真源）；保留 WP/PREV 的 [2,3] 多元形式。
def _build_formula_arity() -> dict[str, int | list[int] | None]:
    from app.services.formula_function_catalog import FUNCTIONS

    _MULTI_ARITY: dict[str, list[int]] = {"WP": [2, 3], "PREV": [2, 3]}
    out: dict[str, int | list[int] | None] = {}
    for f in FUNCTIONS:
        if "l1" in f.engines:
            out[f.name] = _MULTI_ARITY.get(f.name, f.arity_min)
    return out


FORMULA_ARITY: dict[str, int | list[int] | None] = _build_formula_arity()


# ═══════════════════════════════════════════════════════════════════════════════
# WP()/PREV() 真实解析器（ACNR M1, R10.2, R10.5）
#
# 按 grammar_v1.json 定义：
#   WP:   { arities: [2, 3], third_arg: "semantic_or_cell", roundtrip: true }
#   PREV: { arities: [2, 3], third_arg: "semantic_or_cell", roundtrip: true }
#
# 2 参 (custom_flat): WP('CUST-01', 'B7') 或 WP('D2', '明细表D2-2')
# 3 参 (standard):    WP('D2', '明细表D2-2', 'E100') 或 WP('D2', '明细表D2-2', '合计行-期末余额')
# ═══════════════════════════════════════════════════════════════════════════════


class FormulaProfile(str, Enum):
    """URI profile 类型，对应 grammar_v1.json uri_profiles。"""

    STANDARD = "standard"
    CUSTOM_FLAT = "custom_flat"


@dataclass(frozen=True, slots=True)
class ParsedFormula:
    """WP()/PREV() 解析结果。

    Attributes:
        func_name: 函数名（"WP" 或 "PREV"）
        args: 解析出的参数列表（去除引号后的纯字符串）
        arity: 参数个数（2 或 3）
        profile: URI profile 类型（"standard" 或 "custom_flat"）
    """

    func_name: str
    args: list[str] = field(default_factory=list)
    arity: int = 0
    profile: str = ""


class FormulaParseError(ValueError):
    """公式解析失败异常。"""

    pass


# ─── 词法分析（Tokenizer）────────────────────────────────────────────────────


class _TokenType(str, Enum):
    FUNC_NAME = "FUNC_NAME"  # WP / PREV
    LPAREN = "LPAREN"  # (
    RPAREN = "RPAREN"  # )
    COMMA = "COMMA"  # ,
    STRING = "STRING"  # 带引号的字符串值
    WS = "WS"  # 空白（跳过）
    EOF = "EOF"


@dataclass(slots=True)
class _Token:
    type: _TokenType
    value: str
    pos: int


def _tokenize(formula_ref: str) -> list[_Token]:
    """词法分析：将 formula_ref 字符串拆分为 token 序列。

    支持：
    - 函数名 WP / PREV（大小写不敏感匹配后规范化为大写）
    - 单引号字符串 '...'（支持 \\' 和 \\\\ 转义）
    - 双引号字符串 "..."（支持 \\" 和 \\\\ 转义）
    - 括号与逗号
    - 空白（跳过）
    """
    tokens: list[_Token] = []
    i = 0
    length = len(formula_ref)

    while i < length:
        ch = formula_ref[i]

        # 空白
        if ch in (" ", "\t", "\r", "\n"):
            i += 1
            continue

        # 函数名（WP / PREV）
        if ch.isalpha():
            start = i
            while i < length and formula_ref[i].isalpha():
                i += 1
            word = formula_ref[start:i].upper()
            if word in ("WP", "PREV"):
                tokens.append(_Token(_TokenType.FUNC_NAME, word, start))
            else:
                raise FormulaParseError(
                    f"位置 {start}: 不支持的函数名 '{formula_ref[start:i]}'，"
                    f"仅支持 WP/PREV"
                )
            continue

        # 左括号
        if ch == "(":
            tokens.append(_Token(_TokenType.LPAREN, "(", i))
            i += 1
            continue

        # 右括号
        if ch == ")":
            tokens.append(_Token(_TokenType.RPAREN, ")", i))
            i += 1
            continue

        # 逗号
        if ch == ",":
            tokens.append(_Token(_TokenType.COMMA, ",", i))
            i += 1
            continue

        # 字符串字面量（单引号或双引号）
        if ch in ("'", '"'):
            quote_char = ch
            start = i
            i += 1  # 跳过开始引号
            value_chars: list[str] = []
            while i < length:
                c = formula_ref[i]
                if c == "\\" and i + 1 < length:
                    # 转义字符
                    next_c = formula_ref[i + 1]
                    if next_c == quote_char:
                        value_chars.append(quote_char)
                        i += 2
                    elif next_c == "\\":
                        value_chars.append("\\")
                        i += 2
                    else:
                        value_chars.append(c)
                        i += 1
                elif c == quote_char:
                    # 结束引号
                    i += 1
                    break
                else:
                    value_chars.append(c)
                    i += 1
            else:
                raise FormulaParseError(
                    f"位置 {start}: 字符串未闭合（缺少匹配的 {quote_char}）"
                )
            tokens.append(_Token(_TokenType.STRING, "".join(value_chars), start))
            continue

        raise FormulaParseError(f"位置 {i}: 无法识别的字符 '{ch}'")

    tokens.append(_Token(_TokenType.EOF, "", length))
    return tokens


# ─── 语法分析（Parser）────────────────────────────────────────────────────────


def _parse_tokens(tokens: list[_Token]) -> ParsedFormula:
    """语法分析：从 token 序列构造 ParsedFormula。

    预期语法：FUNC_NAME '(' STRING (',' STRING)* ')'

    校验：
    - 必须有且仅有一个函数调用
    - 参数数量为 2 或 3
    - 函数名必须为 WP 或 PREV
    """
    pos = 0

    def current() -> _Token:
        return tokens[pos] if pos < len(tokens) else tokens[-1]

    def expect(tt: _TokenType) -> _Token:
        nonlocal pos
        tok = current()
        if tok.type != tt:
            raise FormulaParseError(
                f"位置 {tok.pos}: 期望 {tt.value}，实际为 '{tok.value}'"
            )
        pos += 1
        return tok

    # 解析函数名
    func_tok = expect(_TokenType.FUNC_NAME)
    func_name = func_tok.value

    # 解析左括号
    expect(_TokenType.LPAREN)

    # 解析参数列表
    args: list[str] = []
    if current().type == _TokenType.STRING:
        args.append(current().value)
        pos += 1
        while current().type == _TokenType.COMMA:
            pos += 1  # 跳过逗号
            if current().type != _TokenType.STRING:
                raise FormulaParseError(
                    f"位置 {current().pos}: 逗号后期望字符串参数，"
                    f"实际为 '{current().value}'"
                )
            args.append(current().value)
            pos += 1
    elif current().type != _TokenType.RPAREN:
        raise FormulaParseError(
            f"位置 {current().pos}: 期望字符串参数或右括号，"
            f"实际为 '{current().value}'"
        )

    # 解析右括号
    expect(_TokenType.RPAREN)

    # 应该到达 EOF
    if current().type != _TokenType.EOF:
        raise FormulaParseError(
            f"位置 {current().pos}: 函数调用后有多余内容 '{current().value}'"
        )

    # 校验 arity
    arity = len(args)
    if arity not in (2, 3):
        raise FormulaParseError(
            f"WP()/PREV() 仅支持 2 参或 3 参，实际提供了 {arity} 个参数"
        )

    # 确定 profile
    # 3 参 → standard（parent, sheet_name, cell|semantic）
    # 2 参 → 按 grammar_v1.json 规则：
    #   - 如果第一参匹配标准码 ^[A-S]\d 且第二参看起来是 sheet_name → standard sheet-level
    #   - 否则 → custom_flat
    #   注意：2 参 standard（sheet 级，无 cell）也是合法的
    #   根据 grammar_v1.json：standard wp_arity=[2,3], custom_flat wp_arity=[2]
    #   区分逻辑：2 参的 profile 判定依赖上下文（需 catalog），这里做最佳猜测
    if arity == 3:
        profile = FormulaProfile.STANDARD.value
    else:
        # 2 参：判断是 standard sheet-level 还是 custom_flat
        # 按 grammar_v1.json 规则：custom_flat 用于 CUST/单 sheet 自定义
        # standard 第二参是 sheet_name（中文或含 - 的编码），custom_flat 第二参是 cell（如 B7/E100）
        # 启发式：如果第二参看起来是 A1 坐标（1~3 字母 + 数字），倾向 custom_flat
        second_arg = args[1]
        _CELL_PATTERN = re.compile(r"^[A-Za-z]{1,3}\d+$")
        if _CELL_PATTERN.match(second_arg):
            profile = FormulaProfile.CUSTOM_FLAT.value
        else:
            # 第二参看起来是 sheet_name 或 sheet_code → standard (sheet-level)
            profile = FormulaProfile.STANDARD.value

    return ParsedFormula(
        func_name=func_name,
        args=args,
        arity=arity,
        profile=profile,
    )


# ─── 公开 API ────────────────────────────────────────────────────────────────


def parse_wp_formula(formula_ref: str) -> ParsedFormula:
    """解析 WP(...) 或 PREV(...) 公式引用，返回结构化结果。

    这是 ACNR M1 的核心解析器（R10.2, R10.5），支持：
    - 3 参 (standard): WP('D2', '明细表D2-2', 'E100')
    - 3 参 (standard semantic): WP('D2', '明细表D2-2', '合计行-期末余额')
    - 2 参 (custom_flat): WP('CUST-01', 'B7')
    - 2 参 (standard sheet-level): WP('D2', '明细表D2-2')
    - PREV 与 WP 相同的 2/3 参结构

    支持单引号和双引号字符串、参数间空白、转义字符。

    Args:
        formula_ref: 原始公式引用字符串，如 "WP('D2','明细表D2-2','E100')"

    Returns:
        ParsedFormula 实例

    Raises:
        FormulaParseError: 公式格式不合法

    Examples:
        >>> parse_wp_formula("WP('D2','明细表D2-2','E100')")
        ParsedFormula(func_name='WP', args=['D2', '明细表D2-2', 'E100'], arity=3, profile='standard')

        >>> parse_wp_formula("WP('CUST-01','B7')")
        ParsedFormula(func_name='WP', args=['CUST-01', 'B7'], arity=2, profile='custom_flat')

        >>> parse_wp_formula("PREV('D2', '明细表D2-2', '合计行-期末余额')")
        ParsedFormula(func_name='PREV', args=['D2', '明细表D2-2', '合计行-期末余额'], arity=3, profile='standard')
    """
    if not formula_ref or not formula_ref.strip():
        raise FormulaParseError("formula_ref 不能为空")

    formula_ref = formula_ref.strip()

    # 快速前置检查
    upper_ref = formula_ref.upper()
    if not (upper_ref.startswith("WP(") or upper_ref.startswith("PREV(")):
        raise FormulaParseError(
            f"仅支持 WP()/PREV() 函数，收到: '{formula_ref[:20]}...'"
        )

    tokens = _tokenize(formula_ref)
    return _parse_tokens(tokens)
