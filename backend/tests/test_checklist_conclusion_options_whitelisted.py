"""守卫：D1 / D2 前端写进 checklist_responses.conclusion 的取值必须 ⊆ 后端白名单。

背景（D1 修复方案 F1，2026-12-13）：D1-10 监盘核对区结论下拉的 4 个选项不在后端
`_do_batch_save` 的 D1- 白名单里 ⇒ 选任何一项保存都被整批 422 拒收。

判别口径：只管写进 **conclusion 字段** 的值。多数下拉写的是 remark（JSON 打包的行数据、
自由文本），不受白名单约束，不在这里登记。

登记方式（静态精确追踪做不到，所以用显式登记表 ``REGISTRY``）：
1. 新增一个把非 null 值写进 conclusion 的 D1 / D2 前端写入点时，在 ``REGISTRY`` 加一行：
   来源文件、取值来源（数组常量 / 类型联合 / 字面量）、写入的 item_id。
2. ``test_registry_covers_all_conclusion_writers`` 会扫描 D1 / D2 前端源码里「非 null 写 conclusion」
   的位置；出现了但所在文件没登记 ⇒ 红，逼着补登记。纯透传（把服务端行原样放回 Map）
   或零调用的通用 setter 登记在 ``SCAN_EXEMPT``，写明理由。
3. 后端白名单用 AST 从 ``checklist_responses.py`` 现读，不复制一份。
"""
from __future__ import annotations

import ast
import re
from dataclasses import dataclass
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
ROUTER = BACKEND / "app" / "routers" / "checklist_responses.py"
WP_SRC = REPO / "audit-platform" / "frontend" / "src" / "components" / "workpaper"


@dataclass(frozen=True)
class Entry:
    prefix: str  # 后端白名单分支前缀（"D1-" / "D2-"）
    file: str  # 相对 WP_SRC
    kind: str  # const_array | type_union | literal
    name: str  # 常量名 / 类型名；literal 时为必须出现在文件里的代码片段
    item_id: str  # 写入的 item_id（说明用）
    values: tuple[str, ...] = ()  # literal 时的取值
    writer: str = ""  # 真正组装保存参数的文件（与取值来源不同文件时填）

    @property
    def writer_file(self) -> str:
        return self.writer or self.file


REGISTRY: tuple[Entry, ...] = (
    Entry("D1-", "d1/D1TabInventoryCount.vue", "const_array", "CONCLUSION_OPTIONS",
          "D1-inventory-recon-conclusion", writer="composables/useD1InventoryCount.ts"),
    Entry("D1-", "composables/useD1PolicyCheck.ts", "type_union", "PolicyChangeFlag",
          "D1-policy-change-flag"),
    Entry("D1-", "composables/useD1PolicyCheck.ts", "type_union", "PolicyConclusion",
          "D1-policy-conclusion"),
    Entry("D1-", "composables/useD1Procedure.ts", "type_union", "ProcedureStatus",
          "D1-proc-{n}-status"),
    Entry("D1-", "composables/useD1Review.ts", "literal", "setLocal('D1-review-sign', 'Y'",
          "D1-review-sign", ("Y",)),
    Entry("D2-", "composables/useD2Review.ts", "literal", "setLocal('D2-review-sign', 'Y'",
          "D2-review-sign", ("Y",)),
    # C2~C15 循环整体结论（frontend-type-debt-zero 任务 34：「控制部分有效」曾不在
    # 后端白名单 ⇒ 选它保存整批 422；守卫登记防同型复发）
    Entry("C", "GtCControlTest.vue", "literal", 'value="控制有效"',
          "C{n}-cycle-conclusion", ("控制有效",)),
    Entry("C", "GtCControlTest.vue", "literal", 'value="控制部分有效"',
          "C{n}-cycle-conclusion", ("控制部分有效",)),
    Entry("C", "GtCControlTest.vue", "literal", 'value="控制无效"',
          "C{n}-cycle-conclusion", ("控制无效",)),
    # 偏差决策树步骤五按推导结果落 'true' / 'false'；原先不在白名单 ⇒ C2~C15 整批保存 422，
    # 真实项目从未保存成功（page-load-recovery-overdue-new-window 逐张巡检发现）
    Entry("C", "../../composables/useCControlTestData.ts", "literal", "conclusion: step5Derived ? 'true' : 'false'",
          "C{n}-dev-{m}-step5", ("true", "false")),
    # B50 风险评估：页面下拉写进 conclusion 的全部 {value,label} 选项。原先白名单只收 H/M/L、Y/N 与来源
    # ⇒ 业务循环、类别、拟信赖程度、应对方案、风险因素类型 / 影响层次、来源「函证」一保存整批 422
    # （spec page-4xx-and-open-without-write R4.5：打开 B50 后「保存带入的数据」实测 422）
    Entry("B50-", "composables/useB50RiskMatrix.ts", "option_array", "CYCLE_OPTIONS", "B50-T3-cycle-{行}"),
    Entry("B50-", "composables/useB50RiskMatrix.ts", "option_array", "CATEGORY_OPTIONS", "B50-T3-category-{行}"),
    Entry("B50-", "composables/useB50RiskMatrix.ts", "option_array", "CONTROL_RELIANCE_OPTIONS",
          "B50-T3-plan-{行}-reliance"),
    Entry("B50-", "composables/useB50RiskMatrix.ts", "option_array", "APPROACH_OPTIONS", "B50-T3-plan-{行}-approach"),
    Entry("B50-", "GtB50RiskAssessment.vue", "option_array", "SOURCE_OPTIONS", "B50-T1-factor-{n}-source"),
    Entry("B50-", "GtB50RiskAssessment.vue", "option_array", "FACTOR_TYPE_OPTIONS", "B50-T1-factor-{n}-type"),
    Entry("B50-", "GtB50RiskAssessment.vue", "option_array", "IMPACT_LAYER_OPTIONS", "B50-T1-factor-{n}-impact_layer"),
    Entry("B50-", "GtB50RiskAssessment.vue", "option_array", "FS_RISK_CATEGORY_OPTIONS", "B50-T2-fs-{n}-category"),
    Entry("B50-", "composables/useB50Approval.ts", "literal", "conclusion: 'Y'", "B50-approval-sign", ("Y",)),
)

# 扫描命中但不是「把新值写进 conclusion」的文件
SCAN_EXEMPT: dict[str, str] = {
    "composables/useD1FormData.ts": "toItem 把服务端行原样放回 Map；setFieldImmediate 全仓零调用",
    "composables/useD2FormData.ts": "setFieldImmediate 只透传调用方给的值，D2 页面零调用",
}


# ─── 后端白名单（AST 现读） ──────────────────────────────────────────────────


def _is_startswith(test: ast.expr, prefix: str) -> bool:
    """匹配 ``item.item_id.startswith(prefix)``，兼容三种分支写法。

    1. 普通字符串 ``startswith("D1-")``（If 的 test 直接是 Call）
    2. f-string ``startswith(f"C{n}-")``（C2~C15 控制测试，AST 是 JoinedStr）
    3. 生成器包一层 ``any(startswith(...) for n in range(...))``（同 2 的包裹形态）
    """
    if isinstance(test, ast.Call):
        func = test.func
        # 形态 1/2：直接 Call
        if isinstance(func, ast.Attribute) and func.attr == "startswith" and len(test.args) == 1:
            return _arg_matches(test.args[0], prefix)
        # 形态 3：any(...) 里包着 startswith
        if isinstance(func, ast.Name) and func.id == "any" and len(test.args) == 1:
            gen = test.args[0]
            if isinstance(gen, ast.GeneratorExp):
                elt = gen.elt
                if (
                    isinstance(elt, ast.Call)
                    and isinstance(elt.func, ast.Attribute)
                    and elt.func.attr == "startswith"
                    and len(elt.args) == 1
                ):
                    return _arg_matches(elt.args[0], prefix)
    return False


def _arg_matches(arg: ast.expr, prefix: str) -> bool:
    if isinstance(arg, ast.Constant):
        return arg.value == prefix
    if isinstance(arg, ast.JoinedStr) and prefix == "C":
        # f"C{n}-"：**第一个动态段（{n}）之前**的字面量段拼接须等于 prefix
        #（f'C{n}-' 的全部字面量段是 'C' 和 '-'，整体拼接 'C-' 恒不等于 prefix）
        literal_head = ""
        for v in arg.values:
            if isinstance(v, ast.Constant):
                literal_head += str(v.value)
            elif isinstance(v, ast.FormattedValue):
                break
            else:
                return False
        return literal_head == prefix
    return False


def backend_allowed(source: str, prefix: str) -> set[str]:
    """返回 ``item.item_id.startswith(prefix)`` 分支里 ``allowed = (...)`` 的取值集合。"""
    tree = ast.parse(source)
    for node in ast.walk(tree):
        if isinstance(node, ast.If) and _is_startswith(node.test, prefix):
            for stmt in node.body:
                if (
                    isinstance(stmt, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "allowed" for t in stmt.targets)
                    and isinstance(stmt.value, ast.Tuple)
                ):
                    return {e.value for e in stmt.value.elts if isinstance(e, ast.Constant)}
    raise AssertionError(f"checklist_responses.py 里找不到 {prefix} 分支的 allowed 白名单")


# ─── 前端取值提取 ────────────────────────────────────────────────────────────

_STR = re.compile(r"'([^'\\]*)'")


def _strip_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"(?m)^\s*//.*$", "", text)


def frontend_values(entry: Entry) -> set[str]:
    text = _strip_comments((WP_SRC / entry.file).read_text(encoding="utf-8"))
    if entry.kind == "const_array":
        m = re.search(rf"\bconst {entry.name}\b[^=]*=\s*\[(.*?)\]", text, flags=re.S)
        assert m, f"{entry.file} 找不到数组常量 {entry.name}"
        vals = set(_STR.findall(m.group(1)))
    elif entry.kind == "option_array":
        # `[{ value: 'D', label: '收入与应收循环' }, …]`：只取 value（label 是显示文字）
        m = re.search(rf"\bconst {entry.name}\b[^=]*=\s*\[(.*?)\]", text, flags=re.S)
        assert m, f"{entry.file} 找不到选项数组 {entry.name}"
        vals = set(re.findall(r"value:\s*'([^'\\]*)'", m.group(1)))
    elif entry.kind == "type_union":
        m = re.search(rf"\btype {entry.name}\s*=\s*([^\n]+)", text)
        assert m, f"{entry.file} 找不到类型 {entry.name}"
        vals = set(_STR.findall(m.group(1)))
    elif entry.kind == "literal":
        assert entry.name in text, f"{entry.file} 找不到写入片段 {entry.name!r}"
        vals = set(entry.values)
    else:  # pragma: no cover
        raise AssertionError(entry.kind)
    vals.discard("")  # 空串 = 清空；后端 `if item.conclusion and ...` 放行
    assert vals, f"{entry.file}:{entry.name} 取不到任何选项"
    return vals


def violations(router_source: str) -> list[str]:
    out: list[str] = []
    cache: dict[str, set[str]] = {}
    for e in REGISTRY:
        allowed = cache.setdefault(e.prefix, backend_allowed(router_source, e.prefix))
        missing = sorted(frontend_values(e) - allowed)
        if missing:
            out.append(f"{e.file}:{e.name}（{e.item_id}）不在 {e.prefix} 白名单: {missing}")
    return out


# ─── 用例 ────────────────────────────────────────────────────────────────────


def test_conclusion_options_subset_of_backend_whitelist() -> None:
    assert violations(ROUTER.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("entry", REGISTRY, ids=lambda e: f"{e.item_id}")
def test_mutation_drop_one_whitelist_value_turns_red(entry: Entry) -> None:
    """进程内删掉白名单里该登记项的一个取值 ⇒ 守卫必须报出来（不碰磁盘）。"""
    source = ROUTER.read_text(encoding="utf-8")
    value = sorted(frontend_values(entry))[0]
    allowed = backend_allowed(source, entry.prefix)
    assert value in allowed
    # 只删 prefix 分支里的那一处：定位分支起点后替换第一次出现。
    # 分支起点两种形态：普通字符串 startswith("D1-") 与 f-string startswith(f"C{n}-")。
    anchors = [f'item.item_id.startswith("{entry.prefix}")']
    if entry.prefix == "C":
        anchors.append('item.item_id.startswith(f"C{n}-")')
    start = min(source.index(a) for a in anchors if a in source)
    head, tail = source[:start], source[start:]
    mutated = head + tail.replace(f'"{value}",', "", 1)
    assert value not in backend_allowed(mutated, entry.prefix)
    assert any(entry.name in v for v in violations(mutated))


def _scan_files() -> list[Path]:
    files: list[Path] = []
    for p in WP_SRC.rglob("*"):
        if p.suffix not in (".ts", ".vue") or "__tests__" in p.parts:
            continue
        rel = p.relative_to(WP_SRC).as_posix()
        if (
            rel.startswith(("d1/", "d2/"))
            or re.match(r"composables/(use)?[dD][12][A-Z]", rel)
            or re.match(r"GtD[12][A-Z]", rel)
        ):
            files.append(p)
    # C 循环控制测试宿主（REGISTRY 里 C 前缀登记的 writer_file）
    files.append(WP_SRC / "GtCControlTest.vue")
    # B50 风险评估：页面与两个写 conclusion 的 composable
    files += [WP_SRC / "GtB50RiskAssessment.vue", WP_SRC / "composables/useB50RiskMatrix.ts",
              WP_SRC / "composables/useB50Approval.ts"]
    return files


# 「item_id … conclusion: <非 null>」同一对象字面量（不跨花括号）
_OBJ_WRITE = re.compile(r"item_id\s*:[^{}]{0,160}?\bconclusion\s*:\s*(?!null\b)[A-Za-z_'\"`]", re.S)
# setLocal(id, <非 null>, …)——跳过函数定义本身
_SETLOCAL_WRITE = re.compile(r"(?<!function )\bsetLocal\(\s*[^,()]+,\s*(?!null\b)[^,()\s]")


def test_registry_covers_all_conclusion_writers() -> None:
    registered = {e.writer_file for e in REGISTRY}
    unregistered: list[str] = []
    for p in _scan_files():
        text = _strip_comments(p.read_text(encoding="utf-8"))
        if not (_OBJ_WRITE.search(text) or _SETLOCAL_WRITE.search(text)):
            continue
        rel = p.relative_to(WP_SRC).as_posix()
        if rel not in registered and rel not in SCAN_EXEMPT:
            unregistered.append(rel)
    assert unregistered == [], (
        "这些文件把非 null 值写进 conclusion，但没在 REGISTRY 登记（或登记到 SCAN_EXEMPT 写明理由）: "
        f"{unregistered}"
    )


def test_scan_detects_registered_writers() -> None:
    """扫描器自检：登记表里的文件（除透传/字面量 setLocal 外）必须能被扫描命中，防扫描恒空假绿。

    C 循环宿主的写入形态是 el-option 字面量（kind=literal），不经
    _OBJ_WRITE / _SETLOCAL_WRITE 两条对象字面量模式 ⇒ 用 literal 片段单独验证命中。
    """
    hits = set()
    for p in _scan_files():
        text = _strip_comments(p.read_text(encoding="utf-8"))
        if _OBJ_WRITE.search(text) or _SETLOCAL_WRITE.search(text):
            hits.add(p.relative_to(WP_SRC).as_posix())
    for e in REGISTRY:
        if e.kind == "literal":
            assert e.name in _strip_comments((WP_SRC / e.file).read_text(encoding="utf-8")), (
                f"{e.file} 找不到 literal 片段 {e.name!r}"
            )
            hits.add(e.writer_file)
    assert {e.writer_file for e in REGISTRY} <= hits
