"""D1 公式元数据 ↔ 前端 D1 页面实际计算的一致性守卫。

spec: d1-formula-management-and-save-integrity-closure R1.4；
数据源改为生成物（spec d1-formula-center-instance-driven R5.1，任务 5）：公式文字只写在前端函数旁的
JSDoc 标签里，``backend/data/formula_meta/d1.json`` 由 ``scripts/gen/gen_d1_formula_meta.py`` 扫描生成
（生成物 ↔ 标签逐字节一致由 ``test_d1_formula_meta_gen.py`` 守），本文件经
``d1_formula_instance.load_meta`` 读生成物 —— 与公式中心实际读的是同一份。

目录是给审计师看的「这张表怎么算」，写错比不写更糟（2026-12-09 实测 6 条与代码不符，
其中业务模式判定显示的正是已修掉的反向逻辑）。四条判据：

1. 函数在用：说明（``source``）里的驼峰标识符、以及条目的 ``symbol``，必须在该表页面的 import 闭包里被引用
   （D1 共享计算模块里只有定义不算）；``symbol`` 还必须在 ``owner`` 所指模块的代码里出现 —— 声明文件
   ``d1FormulaDeclarations.ts`` 只有注释，条目靠 ``@symbol`` / ``@owner`` 指到真正执行的模块，按那里判。
2. 文字 = 代码：带算法常数 / 分支的条目在 ``FORMULA_PIN`` 里按元数据 id 登记；元数据里**同 id 的
   ``formula``** 必须含片段，函数定义块（JSDoc + 函数体，只看实现）必须含代码片段。
3. 表全覆盖：``D1_SHEET_LABEL_MAP`` 每张表都有元数据条目或登记「无计算」。
4. 「无计算」可证伪：其页面闭包不得引用 D1 共享计算模块的导出函数。

手写目录 ``D1_CATALOG`` 已退役（任务 9），过渡期「手写目录 ≡ 元数据」对账一并删除；公式中心对 D1 只读生成物。
"""
from __future__ import annotations

import re
from functools import lru_cache
from pathlib import Path

import pytest

from app.routers.wp_surfaced_d1 import D1_NO_COMPUTATION_SHEETS, D1_SHARED_SHEETS
from app.services.formula_hub import d1_formula_instance as fi

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "audit-platform/frontend/src"
WP = SRC / "components/workpaper"
COMPOSABLES = WP / "composables"
DECLARATIONS = COMPOSABLES / "d1FormulaDeclarations.ts"

#: D1 共享计算模块：只在这里「定义」的函数不算页面在用
SHARED = {
    COMPOSABLES / "useD1FormulaEngine.ts",
    COMPOSABLES / "d1InspectionFormulas.ts",
    COMPOSABLES / "d1AdjudicationModel.ts",
    COMPOSABLES / "d1SharedFormulas.ts",
    COMPOSABLES / "templateChangeRate.ts",
}

#: sheet → 页面组件；宿主（全局勾稽告警）在每张表都挂着
SHEET_TAB = {
    "D1A": "d1/D1TabProcedure.vue",
    "D1-1": "d1/D1TabAdjudication.vue",
    "D1-2": "d1/D1TabDetailCategory.vue",
    "D1-3": "d1/D1TabDetailCustomer.vue",
    "D1-4": "d1/D1TabBadDebt.vue",
    "D1-5": "d1/D1TabAdjustment.vue",
    "D1-6": "d1/D1TabBusinessMode.vue",
    "D1-7": "d1/D1TabMemoReconciliation.vue",
    "D1-8": "d1/D1TabEndorsementDetail.vue",
    "D1-9": "d1/D1TabInterestCheck.vue",
    "D1-10": "d1/D1TabInventoryCount.vue",
    "D1-11": "d1/D1TabRelatedPartyCheck.vue",
    "D1-12": "d1/D1TabPledgeCheck.vue",
    "D1-13": "d1/D1TabVoucherCheck.vue",
    "D1-14": "d1/D1TabPolicyCheck.vue",
    "D1-15": "d1/D1TabEclCalc.vue",
    "D1-16": "d1/D1TabWriteoffCheck.vue",
    "附注上市": "d1/D1TabDisclosure.vue",
    "附注国企": "d1/D1TabDisclosure.vue",
}
HOST = "GtD1NotesReceivable.vue"

#: 元数据 id → [(元数据 formula 必含片段, 代码必含片段, 代码所在符号（缺省 = 该条目的 symbol）)]。
#: 第一项是「目录片段」：比对对象是元数据里**同 id 的 formula**（不再是手写目录）；只钉算法常数 / 分支这类
#: 短片段，不复写整句公式文字（整句只在前端标签里写一次，R4）。第二项「代码片段」取函数**实现**（不是注释），
#: 改了算式而标签没跟着改 ⇒ 红；规范化后比较（去空白、÷→/、−→-）。
FORMULA_PIN: dict[str, list[tuple[str, str, str | None]]] = {
    "d1-9.discount-interest": [("÷365", "days)/365", None)],
    "d1-9.discount-days": [("贴现日晚于到期日→负数", "return(maturity-discount)/86400000", None)],
    "d1-7.opening-balance": [("YEAR(收到票据日期)<YEAR(截止日期)", "memoYear(receivedDate)<memoYear(cutoffDate)?amount:0", None)],
    "d1-6.business-mode": [
        ("Q1=是∧Q2=否→收取合同现金流量和出售", "if(q1==='Y'&&q2==='N')returnD1_MODE_COLLECT_AND_SELL", None),
        ("Q1=是∧Q2=是→其他业务模式", "if(q1==='Y'&&q2==='Y')returnD1_MODE_OTHER", None),
        ("Q3=是∧Q4≠是→收取合同现金流量和出售", "if(q3==='Y'&&q4!=='Y')returnD1_MODE_COLLECT_AND_SELL", None),
    ],
    "d1-7.credit-rating-suggestion": [("其余→A", "return'A'", None)],
    "d1-4.current-unadjusted": [("期初未审+本期计提+其他增加-本期转回-本期核销-其他减少（含收回）",
                                 "priorUnadjusted+provision-recovery-reversal-writeOff+other", None)],
    "d1-15.pull-from-d1-4": [
        ("期初未审+本期计提+其他增加-本期转回-本期核销-其他减少（含收回）",
         "priorUnadjusted+provision-recovery-reversal-writeOff+other", "calcBadDebtEndBalance"),
        ("+账项调整+重分类", "calcAuditedAmount(currentUnadjusted,parseNum(r.currentAje),parseNum(r.currentRje))",
         "parseD1_4Rows"),
    ],
    "note.movement-ending": [("收回或转回-核销-转销-其他变动", "prior+provision-reversal-writeOff-transfer-other", None)],
    "d1-2.current-unadjusted": [("期初未审+本期增加-本期减少", "priorUnadjusted+increase-decrease", None)],
    "d1-7.unexpired-endorsed-discounted": [
        ("IF(到期日<截止日期,0,", "if(maturity<cutoff)return0", None),
        ("IF(流转日期<到期日,本期背书+本期贴现,0)", "transfer<maturity?endorsed+discounted:0", None),
    ],
    "d1-1.change-rate": [
        ("期初=0且审定>0→1", "if(prior===0)returncurrent>0?1:'N/A'", "calcTemplateChangeRate"),
        ("其他→变动额/期初审定数", "return(current-prior)/prior", "calcTemplateChangeRate"),
    ],
    "d1-12.pledge-warning": [(">0.5", "pledgeRatio.value>0.5", None)],
    "d1-15.difference": [("应计提-期末坏账准备账面余额", "returnshouldProvision-actualProvision", None)],
    "d1-15.should-provision": [("余额×损失率", "returnbalance*lossRate", None)],
    "d1-4.ecl-difference": [("ECL应计提合计-本表小计期末审定数", "eclTestTotal.value-subtotalRow.value.currentAudited", None)],
    "d1-5.balance-check": [("<0.005", "Math.abs(balanceDiff.value)<BALANCE_TOLERANCE", None)],
    "d1-15.provision-vs-d1-4": [("④期末坏账准备账面余额合计-D1-4期末审定合计", "diff:d1_15-d1_4", None)],
    # 对比基准取哪个数待用户确认（模板 D1-16 无此比较，D1 修复方案 F2）；先钉住现行比较式与「无基准不报」兜底
    "d1-16.writeoff-exceeds-provision": [
        ("ECL 本期计提 > 0", "if(eclTotal==null||eclTotal<=0)returnfalse", None),
        ("核销合计 > ECL 本期计提", "returnwriteoffTotal>eclTotal", None),
    ],
}

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
_CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")


_IMPORT_STMT_RE = re.compile(r"""\bimport\s+(?:type\s+)?(?:\{[^}]*\}|[\w$]+|\*\s+as\s+\w+)(?:\s*,\s*\{[^}]*\})?"""
                             r"""\s*from\s*['"][^'"]+['"]""", re.S)


def _uses_only(text: str) -> str:
    """找「用处」时剔注释与 import 语句：只 import 不调用、或只在注释里提到，都不算在用
    （2026-12-13 E1 守卫变异实测：页面改成内联算式后 import 行还留着函数名，不剔就假绿；
    剔掉后 D5 / D6 / D7 抓出 5 条引用已删 adjustmentTotals / 错用 calcChangeRate 的条目）。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?<![:'\"])//[^\n]*", "", text)
    return _IMPORT_STMT_RE.sub("", text)


def _norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("＝", "="), ("（", "（")):
        text = text.replace(a, b)
    return text


def _read(path: Path) -> str:
    return path.read_bytes().decode("utf-8")


def _resolve(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def _closure(entry: str, depth: int = 2) -> frozenset[Path]:
    start = (WP / entry).resolve()
    seen = {start}
    frontier = [start]
    for _ in range(depth):
        nxt = []
        for f in frontier:
            for spec in _IMPORT_RE.findall(_read(f)):
                hit = _resolve(f, spec)
                if hit and hit not in seen and hit.suffix in (".ts", ".vue"):
                    seen.add(hit)
                    nxt.append(hit)
        frontier = nxt
    return frozenset(seen)


def _sheet_files(sheet: str) -> frozenset[Path]:
    return _closure(SHEET_TAB[sheet]) | _closure(HOST, 1)


def _used_in(sheet: str, symbol: str) -> bool:
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    return any(pat.search(_uses_only(_read(f))) for f in _sheet_files(sheet) if f not in {s.resolve() for s in SHARED})


@lru_cache(maxsize=None)
def _modules_named(stem: str) -> tuple[Path, ...]:
    """前端里文件名（不含扩展名）= ``stem`` 的模块（``@owner`` 指向的执行模块）。"""
    return tuple(sorted(p for ext in ("ts", "vue") for p in SRC.rglob(f"{stem}.{ext}")
                        if "__tests__" not in p.parts and ".spec." not in p.name))


def _definition_block(symbol: str) -> str:
    """函数 / computed 的定义块：前置 JSDoc + 定义起 80 行。"""
    pat = re.compile(rf"(?:function\s+{symbol}\b|const\s+{symbol}\b)")
    d1_files = sorted(COMPOSABLES.glob("useD1*.ts")) + sorted(COMPOSABLES.glob("d1*.ts")) + [
        COMPOSABLES / "gCycleSourceEcl.ts", COMPOSABLES / "templateChangeRate.ts"] + sorted((WP / "d1").glob("*.vue"))
    for f in d1_files:
        text = _read(f)
        m = pat.search(text)
        if not m:
            continue
        head = text.rfind("/**", 0, m.start())
        start = head if head != -1 and m.start() - head < 3000 else m.start()
        lines = text[start:].split("\n")
        return "\n".join(lines[:80])
    raise AssertionError(f"前端找不到 {symbol} 的定义")


def _code_only(block: str) -> str:
    """去掉注释（`/** */`、`//`），只留实现 —— 片段必须出现在代码里，写在注释里不算。"""
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


def _meta() -> list[dict]:
    """生成物条目（与公式中心同一读取入口；每次现读，变异检验替换文件内容即生效）。"""
    return fi.load_meta()


def _meta_by_id() -> dict[str, dict]:
    return {e["id"]: e for e in _meta()}


def _sheet_entries():
    """（表, 元数据条目）—— 每条在它登记的每张表上各出一次（附注两版各自判一次）。"""
    for e in _meta():
        for sheet in e["sheets"]:
            yield sheet, e


def _meta_ids() -> list[str]:
    return [e["id"] for e in _meta()]


# ── 判据 1：函数在用 ──────────────────────────────────────────────────────────


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_cited_symbols_are_used_by_that_sheet(meta_id):
    e = _meta_by_id()[meta_id]
    symbols = list(dict.fromkeys([*_CAMEL_RE.findall(e["source"] or ""), e["symbol"]]))
    problems = [f"{sheet} 页面代码里没有 {s}" for sheet in e["sheets"] for s in symbols if not _used_in(sheet, s)]
    assert not problems, f"「{e['name']}」({meta_id})：" + "；".join(problems)


@pytest.mark.parametrize("meta_id", _meta_ids())
def test_symbol_lives_in_owner_module(meta_id):
    """``@symbol`` 必须出现在 ``@owner`` 模块的代码里（剔注释与 import）。声明文件条目据此证明不是空壳。"""
    e = _meta_by_id()[meta_id]
    modules = _modules_named(e["owner"])
    assert modules, f"{meta_id}：@owner {e['owner']} 在前端找不到对应模块"
    assert DECLARATIONS not in modules, f"{meta_id}：@owner 不能指回声明文件本身"
    pat = re.compile(rf"\b{re.escape(e['symbol'])}\b")
    assert any(pat.search(_uses_only(_read(p))) for p in modules), (
        f"{meta_id}：@symbol {e['symbol']} 不在 @owner {e['owner']} 的代码里（"
        f"{', '.join(p.relative_to(SRC).as_posix() for p in modules)}）")


def test_declaration_entries_carry_explicit_owner():
    """声明文件里的条目，owner 缺省值会是 ``d1FormulaDeclarations`` —— 出现即说明忘了写 @owner。"""
    lazy = [e["id"] for e in _meta() if e["file"].endswith("d1FormulaDeclarations.ts")
            and e["owner"] == DECLARATIONS.stem]
    assert not lazy, lazy


# ── 判据 2：文字 = 代码 ───────────────────────────────────────────────────────


def test_pinned_fragments_match_code_and_meta():
    meta = _meta_by_id()
    problems = []
    for meta_id, pins in FORMULA_PIN.items():
        e = meta.get(meta_id)
        if e is None:
            problems.append(f"FORMULA_PIN 的 {meta_id} 在元数据里不存在（标签删了或 id 改了，失效登记）")
            continue
        for formula_frag, code_frag, code_symbol in pins:
            owner = code_symbol or e["symbol"]
            if _norm(code_frag) not in _norm(_code_only(_definition_block(owner))):
                problems.append(f"[{meta_id}] 代码 {owner} 的实现不含「{code_frag}」（算式变了，标签要跟着改）")
            if _norm(formula_frag) not in _norm(e["formula"]):
                problems.append(f"[{meta_id}] 元数据 formula「{e['formula']}」不含「{formula_frag}」")
    assert not problems, "\n".join(problems)


# ── 判据 3：表全覆盖 ─────────────────────────────────────────────────────────


def _label_map_sheets() -> set[str]:
    label_map = _read(COMPOSABLES / "d1SheetLabels.ts")
    block = label_map[label_map.index("D1_SHEET_LABEL_MAP"):label_map.index("D1_INDEX_ROWS")]
    return set(re.findall(r"^\s*'?([^':\s]+)'?\s*:", block, re.M)) - {"D1_SHEET_LABEL_MAP"}


def test_every_sheet_has_entries_or_is_declared_without_computation():
    sheets = _label_map_sheets()
    assert len(sheets) == 19, sheets
    covered = {s for e in _meta() for s in e["sheets"]}
    assert all(target in covered for target in D1_SHARED_SHEETS.values())
    uncovered = sheets - covered - set(D1_NO_COMPUTATION_SHEETS) - set(D1_SHARED_SHEETS)
    assert not uncovered, f"这些表在公式管理里既无条目也未登记「无计算」：{sorted(uncovered)}"
    assert not covered & set(D1_NO_COMPUTATION_SHEETS), "登记「无计算」的表却有元数据条目"
    assert set(SHEET_TAB) == sheets


# ── 判据 4：「无计算」可证伪 ─────────────────────────────────────────────────


@pytest.mark.parametrize("sheet", sorted(D1_NO_COMPUTATION_SHEETS))
def test_no_computation_claim_is_falsifiable(sheet):
    exported = set()
    for f in SHARED:
        exported |= set(re.findall(r"export\s+(?:function|const)\s+(\w+)", _read(f)))
    shared = {s.resolve() for s in SHARED}
    hits = sorted({
        sym for f in _closure(SHEET_TAB[sheet]) if f not in shared
        for sym in exported if re.search(rf"\b{sym}\b", _read(f))
    })
    assert not hits, f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}"
