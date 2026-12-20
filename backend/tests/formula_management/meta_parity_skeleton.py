"""公式元数据 ↔ 前端页面计算的通用守卫骨架（spec formula-center-generalization-and-coverage C7，R6）。

非测试模块（文件名不以 ``test_`` 开头，pytest 不收集），供各科目守卫 import。从 D1 守卫
``test_d1_surfaced_catalog_parity.py`` 抽出的纯函数，按 :class:`SubjectGuardConfig` 参数化；元数据读
``backend/data/formula_meta/{code}.json``（与公式中心同一读取入口 ``formula_instance.load_meta``）。

判据（R6.1）：按 ``file`` 定位实现、算式钉死覆盖率、声明文件登记、页面常数登记、表全覆盖与「无计算」可证伪；
另有绑定完备性（R6.4）。各科目守卫只留数据表（PIN / 豁免 / 登记 / 阈值）与用例外壳。

读文件的函数都收 ``read`` 关键字参数：守卫把模块里的 ``_read`` 传进来，变异检验替换守卫的 ``_read``
即可让骨架读到内存里的变异文本（不写磁盘）。import 闭包只看 import 语句，按磁盘文本缓存。
"""
from __future__ import annotations

import importlib
import re
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field as dataclasses_field
from functools import lru_cache
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[3]
SRC = REPO / "audit-platform/frontend/src"
WORKPAPER_DIR = SRC / "components/workpaper"

Reader = Callable[[Path], str]


@dataclass(frozen=True)
class SubjectGuardConfig:
    subject: str
    #: 前端 components/workpaper
    workpaper_dir: Path
    #: 页签 → 页面组件（相对 workpaper_dir）
    sheet_tab: Mapping[str, str]
    #: 宿主组件（相对 workpaper_dir）；它的一层闭包挂在每张表上。
    #: 多宿主科目（如 F2 四宿主共用一个科目）传元组，一层闭包取并集。
    host: str | tuple[str, ...]
    #: 共享计算模块：只在这里「定义」的函数不算页面在用
    shared_modules: frozenset[Path]
    #: 跨表容器（相对 workpaper_dir）：每张表都共用，「无计算」证伪时排除，「函数在用」仍算
    cross_table_containers: frozenset[str]
    #: 登记「无计算」的表 → 理由
    no_computation: Mapping[str, str]
    #: 共用一份条目的表 → 被共用的表
    shared_sheets: Mapping[str, str]
    #: 声明文件（仓库根相对路径）；None = 本科目没有声明文件
    declaration_file: str | None
    #: 纯数值清洗工具函数名：登记「无计算」的页面闭包引用它们不算证伪失败
    #: （如 parseNum 只做「字符串 → number」转换，不派生新数值；spec g-cycle G1-9/G1-14 边界）
    no_computation_tool_symbols: frozenset[str] = frozenset()
    #: 页面组件用 ``@/`` 别名 import（L 系页面形态；False = 相对 import，I/F/G/H 系行为不变）。
    #: True 时闭包走 :func:`closure_with_alias`（spec l-cycle 波次 5.2：骨架原 _IMPORT_RE 只认
    #: 相对路径，L 系页面大范围 @/ 别名 ⇒ 判据 1 假红 48 例的根因）。
    alias_imports: bool = False
    #: 判据 1 豁免 id 集（跨表数据链条目：实现于共享 CrossSheet/Engine、结果写 checklist_responses
    #: 由推送或跨表消费，无单页签挂点——数据链形态差异非缺陷，登记须附理由注释。
    #: 照 source_identifier_problems 的 skip_ids 先例，spec l-cycle 波次 5.2）
    cited_exempt: frozenset[str] = frozenset()
    #: 「有计算、待搬标签」登记：表 → 理由。与「无计算」相反的第四态——页面闭包**确实引用了**
    #: 共享计算函数（明细/检查/分析页已实现计算），只是 @formula 标签尚未搬上、元数据没生成条目。
    #: 可证伪反判据：这些表闭包**必须**命中计算函数，命中为空即红（防失实登记回潮）；
    #: 搬完标签生成条目后，须把表从本登记移进正常覆盖（否则 sheet_coverage 判「登记待搬却有条目」红）。
    pending_tag_migration: Mapping[str, str] = dataclasses_field(default_factory=dict)
    repo: Path = REPO


def read_text(path: Path) -> str:
    return Path(path).read_bytes().decode("utf-8")


def load_meta(subject: str) -> list[dict[str, Any]]:
    """科目元数据生成物条目（``formula_instance.load_meta`` 按 mtime 缓存，生成物重写后自动重读）。"""
    from app.services.formula_hub.formula_instance import load_meta as _load
    from app.services.formula_hub.formula_subjects import meta_path

    return _load(meta_path(subject))


# ── 文本规范化 ────────────────────────────────────────────────────────────────

_IMPORT_RE = re.compile(r"""from\s+['"](\.{1,2}/[^'"]+)['"]""")
CAMEL_RE = re.compile(r"\b[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*\b")
_IMPORT_STMT_RE = re.compile(r"""\bimport\s+(?:type\s+)?(?:\{[^}]*\}|[\w$]+|\*\s+as\s+\w+)(?:\s*,\s*\{[^}]*\})?"""
                             r"""\s*from\s*['"][^'"]+['"]""", re.S)


def uses_only(text: str) -> str:
    """找「用处」时剔注释与 import 语句：只 import 不调用、或只在注释里提到，都不算在用
    （2026-12-13 E1 守卫变异实测：页面改成内联算式后 import 行还留着函数名，不剔就假绿；
    剔掉后 D5 / D6 / D7 抓出 5 条引用已删 adjustmentTotals / 错用 calcChangeRate 的条目）。"""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    text = re.sub(r"(?<![:'\"])//[^\n]*", "", text)
    return _IMPORT_STMT_RE.sub("", text)


def norm(text: str) -> str:
    text = re.sub(r"\s+", "", text)
    for a, b in (("÷", "/"), ("−", "-"), ("＝", "="), ("（", "（")):
        text = text.replace(a, b)
    return text


def code_only(block: str) -> str:
    """去掉注释（`/** */`、`//`），只留实现 —— 片段必须出现在代码里，写在注释里不算。"""
    block = re.sub(r"/\*.*?\*/", "", block, flags=re.S)
    return re.sub(r"//[^\n]*", "", block)


# ── import 闭包与「函数在用」──────────────────────────────────────────────────


def resolve_import(base: Path, spec: str) -> Path | None:
    target = (base.parent / spec).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def closure(workpaper_dir: Path, entry: "str | tuple[str, ...]", depth: int = 2) -> frozenset[Path]:
    """页面闭包。``entry`` 为元组 = 双入口页签（如 H3/H7 双计量模式的成本/公允两版组件），
    取各入口闭包并集（spec h-cycle-formula-second-tier-closure 波次 5）。"""
    if isinstance(entry, tuple):
        out: frozenset[Path] = frozenset()
        for one in entry:
            out |= closure(workpaper_dir, one, depth)
        return out
    start = (workpaper_dir / entry).resolve()
    seen = {start}
    frontier = [start]
    for _ in range(depth):
        nxt = []
        for f in frontier:
            for spec in _IMPORT_RE.findall(read_text(f)):
                hit = resolve_import(f, spec)
                if hit and hit not in seen and hit.suffix in (".ts", ".vue"):
                    seen.add(hit)
                    nxt.append(hit)
        frontier = nxt
    return frozenset(seen)


def _sheet_closure(workpaper_dir: Path, entry, depth: int = 2) -> frozenset[Path]:
    """页签入口闭包：``sheet_tab`` 值可为单入口字符串或**多入口元组**（双计量模式，如 H3-1/H7-1
    的成本 / 公允两版组件都要进页面闭包，spec h-cycle-formula-second-tier-closure 波次 5）。
    元组入口逐个算闭包再并起来，替代守卫侧 monkeypatch ``sheet_files`` 的写法——判据 1 走的
    ``_files_for`` 不经过 ``sheet_files``，patch 不生效曾致 26 例 TypeError（2026-12-18 实测）。"""
    if isinstance(entry, str):
        return closure(workpaper_dir, entry, depth)
    files: set[Path] = set()
    for one in entry:
        files |= closure(workpaper_dir, one, depth)
    return frozenset(files)


def sheet_files(cfg: SubjectGuardConfig, sheet: str) -> frozenset[Path]:
    return _sheet_closure(cfg.workpaper_dir, cfg.sheet_tab[sheet]) | closure(cfg.workpaper_dir, cfg.host, 1)

def _files_for(cfg: SubjectGuardConfig, sheet: str, with_host: bool = True) -> frozenset[Path]:
    """页面闭包文件集：按 ``cfg.alias_imports`` 选相对 / 别名版（宿主一层闭包无别名问题，恒原版）。"""
    page = (closure_with_alias(cfg.workpaper_dir, cfg.sheet_tab[sheet])
            if cfg.alias_imports else _sheet_closure(cfg.workpaper_dir, cfg.sheet_tab[sheet]))
    if not with_host:
        return page
    return page | closure(cfg.workpaper_dir, cfg.host, 1)


def used_in(cfg: SubjectGuardConfig, sheet: str, symbol: str, *, read: Reader = read_text) -> bool:
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    shared = {s.resolve() for s in cfg.shared_modules}
    return any(pat.search(uses_only(read(f))) for f in _files_for(cfg, sheet) if f not in shared)


def cited_symbol_problems(cfg: SubjectGuardConfig, entry: Mapping[str, Any], *, read: Reader = read_text,
                          backend_owned: Mapping[str, Any] | None = None) -> list[str]:
    """判据 1：说明里的驼峰标识符与条目 ``symbol`` 必须在它登记的每张表的页面闭包里被引用。

    ``backend_owned``（id → 登记）里已登记的条目跳过——后端实现条目前端没有挂点（spec
    d3-formula-center-onboarding-pilot C7 / R8.3）；None = 读模块级 :data:`BACKEND_OWNED`。"""
    if backend_owned is None:
        backend_owned = BACKEND_OWNED
    if entry["id"] in backend_owned or entry["id"] in cfg.cited_exempt:
        return []
    symbols = list(dict.fromkeys(
        [*CAMEL_RE.findall(entry["source"] or ""), *( [entry["symbol"]] if entry.get("symbol") else [] )]))
    return [f"{sheet} 页面代码里没有 {s}" for sheet in entry["sheets"] for s in symbols
            if not used_in(cfg, sheet, s, read=read)]


@lru_cache(maxsize=None)
def modules_named(src: Path, stem: str) -> tuple[Path, ...]:
    """前端里文件名（不含扩展名）= ``stem`` 的模块（``@owner`` 指向的执行模块）。"""
    return tuple(sorted(p for ext in ("ts", "vue") for p in src.rglob(f"{stem}.{ext}")
                        if "__tests__" not in p.parts and ".spec." not in p.name))


def owner_problems(cfg: SubjectGuardConfig, entry: Mapping[str, Any], *, read: Reader = read_text,
                   backend_owned: Mapping[str, Any] | None = None) -> list[str]:
    """``@symbol`` 必须出现在 ``@owner`` 模块的代码里（剔注释与 import）；``@owner`` 不能指回声明文件。

    ``backend_owned`` 已登记的条目跳过（后端实现条目 owner 是 ``backend:`` 前缀，前端没有对应模块）。"""
    if backend_owned is None:
        backend_owned = BACKEND_OWNED
    if entry["id"] in backend_owned:
        return []
    src = cfg.workpaper_dir.parent.parent
    meta_id, owner, symbol = entry["id"], entry["owner"], entry["symbol"]
    modules = modules_named(src, owner)
    if not modules:
        return [f"{meta_id}：@owner {owner} 在前端找不到对应模块"]
    if cfg.declaration_file and (cfg.repo / cfg.declaration_file).resolve() in {p.resolve() for p in modules}:
        return [f"{meta_id}：@owner 不能指回声明文件本身"]
    if not symbol:
        return []  # 取数类条目无 @symbol（L2-2 整批），owner 挂点存在即过
    pat = re.compile(rf"\b{re.escape(symbol)}\b")
    if any(pat.search(uses_only(read(p))) for p in modules):
        return []
    return [f"{meta_id}：@symbol {symbol} 不在 @owner {owner} 的代码里（"
            f"{', '.join(p.relative_to(src).as_posix() for p in modules)}）"]


def lazy_owner_ids(cfg: SubjectGuardConfig, meta: Iterable[Mapping[str, Any]]) -> list[str]:
    """声明文件里的条目，owner 缺省值会是声明文件名 —— 出现即说明忘了写 @owner。"""
    if not cfg.declaration_file:
        return []
    stem = Path(cfg.declaration_file).stem
    return [e["id"] for e in meta if e["file"] == cfg.declaration_file and e["owner"] == stem]


# ── 判据 2：文字 = 代码（按 file 定位实现）───────────────────────────────────


def definition_block_in(texts: Mapping[str, str], symbol: str, file: str) -> str:
    """函数 / computed 的定义块：前置 JSDoc + 定义起 80 行。``texts`` = {仓库根相对路径: 文件文本}，
    只取 ``texts[file]``，其余文件里有同名声明也不看 —— 通用名（``summaryRow``、``sumAmount``）因此不会取错文件
    （spec d1-formula-center-value-and-binding-closure R1.5）。"""
    pat = re.compile(rf"(?:function\s*\*?\s*{re.escape(symbol)}\b|(?:export\s+)?(?:const|let)\s+{re.escape(symbol)}\b)")
    text = texts[file]
    m = pat.search(text)
    assert m, f"{file} 里找不到 {symbol} 的定义"
    head = text.rfind("/**", 0, m.start())
    # 只认紧贴声明的 JSDoc（结束符与声明之间只有空白 / export）：否则会把上方别的声明的注释当头，
    # 80 行窗口落在无关代码上、够不到本声明的实现（.vue 宿主 globalAlerts 实测）
    attached = head != -1 and re.fullmatch(r"\s*(?:export\s+)?", text[text.find("*/", head) + 2:m.start()]) is not None
    start = head if attached and m.start() - head < 3000 else m.start()
    lines = text[start:].split("\n")
    return "\n".join(lines[:80])


def definition_block(cfg: SubjectGuardConfig, symbol: str, file: str, *, read: Reader = read_text) -> str:
    """只在 ``file``（仓库根相对路径，与元数据 ``file`` 同格式）里找声明；找不到即失败，不回退到别的文件。"""
    path = cfg.repo / file
    assert path.is_file(), f"{symbol} 的定义文件不存在：{file}"
    return definition_block_in({file: read(path)}, symbol, file)


PinTarget = str | tuple[str, str] | None


def pin_target(code_symbol: PinTarget, entry: Mapping[str, Any]) -> tuple[str, str]:
    """PIN 第三项 → (符号, 文件)：缺省 = 条目的 symbol / file；写符号名 = 条目 file 里的另一个符号；
    写 (符号, 文件) = 算式在别的文件里（如共享计算模块）。"""
    if code_symbol is None:
        return entry["symbol"], entry["file"]
    if isinstance(code_symbol, tuple):
        return code_symbol
    return code_symbol, entry["file"]


def pin_fragment_problems(cfg: SubjectGuardConfig, meta_by_id: Mapping[str, Mapping[str, Any]],
                          pin: Mapping[str, list[tuple[str, str, PinTarget]]], *,
                          read: Reader = read_text) -> list[str]:
    """PIN 每条：同 id 元数据 ``formula`` 含目录片段，定义块实现（剔注释）含代码片段；规范化后比较。"""
    problems = []
    for meta_id, pins in pin.items():
        e = meta_by_id.get(meta_id)
        if e is None:
            problems.append(f"FORMULA_PIN 的 {meta_id} 在元数据里不存在（标签删了或 id 改了，失效登记）")
            continue
        for formula_frag, code_frag, code_symbol in pins:
            owner, file = pin_target(code_symbol, e)
            if norm(code_frag) not in norm(code_only(definition_block(cfg, owner, file, read=read))):
                problems.append(f"[{meta_id}] 代码 {owner}（{file}）的实现不含「{code_frag}」（算式变了，标签要跟着改）")
            if norm(formula_frag) not in norm(e["formula"]):
                problems.append(f"[{meta_id}] 元数据 formula「{e['formula']}」不含「{formula_frag}」")
    return problems


# ── 判据 2b：PIN 覆盖率 ───────────────────────────────────────────────────────

#: PIN 候选：分类为「计算」或「logic_check」、且 formula 含运算符（含映射箭头 → ⇒：纯映射分支的改动同样要钉住返回值）
OPERATOR = re.compile(r"[+\-−×÷*/<>≤≥≠Σ→⇒]|\bIF\(|\bMAX\(|\bMIN\(")


def pin_candidates(meta: Iterable[Mapping[str, Any]]) -> set[str]:
    """元数据里该钉算式的条目 id：分类为「计算」/「logic_check」且 formula 含运算符。"""
    return {e["id"] for e in meta
            if e.get("category") in ("计算", "logic_check") and OPERATOR.search(e.get("formula") or "")}


def pin_coverage(candidates: set[str], pinned: set[str], exempt: Mapping[str, str]) -> tuple[float, list[str]]:
    """覆盖判定（纯函数）：返回（覆盖率, 问题清单），问题逐条点名 id。

    - 覆盖率 = 候选中已钉的数量 ÷ 候选总数（豁免不算覆盖；无候选记 1.0）；
    - 缺口 = 候选 − 已钉 − 豁免；
    - 过期豁免 = 豁免里已被钉住的、或已不是候选的；豁免理由为空也算问题。"""
    coverage = len(candidates & pinned) / len(candidates) if candidates else 1.0
    problems = [f"{i}：含运算的公式既没在 FORMULA_PIN 钉片段，也没在 PIN_EXEMPT 写理由"
                for i in sorted(candidates - pinned - set(exempt))]
    problems += [f"PIN_EXEMPT 的 {i} 已在 FORMULA_PIN 钉住（过期豁免，删掉豁免）" for i in sorted(set(exempt) & pinned)]
    problems += [f"PIN_EXEMPT 的 {i} 已不是 PIN 候选（分类或 formula 变了 / id 已删，过期豁免）"
                 for i in sorted(set(exempt) - candidates)]
    problems += [f"PIN_EXEMPT 的 {i} 没写理由" for i, reason in sorted(exempt.items()) if not reason.strip()]
    return coverage, problems


def pin_coverage_problems(meta: Iterable[Mapping[str, Any]], pin: Mapping[str, Any], exempt: Mapping[str, str], *,
                          minimum: float | None = None) -> list[str]:
    """:func:`pin_coverage` 的问题清单；给了 ``minimum`` 时覆盖率不达标另记一条（点名未钉 id）。"""
    candidates = pin_candidates(meta)
    coverage, problems = pin_coverage(candidates, set(pin), exempt)
    if minimum is not None and coverage < minimum:
        problems.insert(0, f"FORMULA_PIN 覆盖率 {coverage:.3f} < {minimum}（候选 {len(candidates)}，"
                           f"未钉：{sorted(candidates - set(pin))}）")
    return problems


# ── 判据 2c：页面编制提示常数 ─────────────────────────────────────────────────


def guidance_constant_in(text: str, const: str) -> bool:
    """``const`` 以数字边界出现在 ``text`` 里：前面不是数字或「数字.」，后面不是数字或「.数字」——
    「365」不被「1365」「365.25」命中，「0.5」不被「0.05」「0.55」「10.5」命中；句末的「365。」照常命中。"""
    return re.search(rf"(?<!\d)(?<!\d\.){re.escape(const)}(?!\.?\d)", text) is not None


def guidance_page_problems(pin: Mapping[str, list[tuple[str, str]]], texts: Mapping[str, str]) -> list[str]:
    """``texts`` = {相对 components/workpaper 的文件: 文件文本}。常数在剔除注释（``//``、``/* */``、``<!-- -->``）
    后的页面文本里查找；问题逐条点名 id、文件与常数。"""
    problems = []
    for meta_id, pins in pin.items():
        for file, const in pins:
            text = texts.get(file)
            if text is None:
                problems.append(f"[{meta_id}] GUIDANCE_PIN 登记的页面 {file} 不存在")
            elif not guidance_constant_in(uses_only(text), norm(const)):
                problems.append(f"[{meta_id}] 页面 {file} 剔除注释后找不到常数「{const}」（页面口径改了，元数据与登记要跟着改）")
    return problems


def guidance_meta_problems(pin: Mapping[str, list[tuple[str, str]]],
                           meta_by_id: Mapping[str, Mapping[str, Any]]) -> list[str]:
    """登记常数（规范化后）必须出现在同 id 元数据 formula（规范化后）里；问题点名 id、文件与常数。"""
    problems = []
    for meta_id, pins in pin.items():
        e = meta_by_id.get(meta_id)
        if e is None:
            problems.append(f"GUIDANCE_PIN 的 {meta_id} 在元数据里不存在（标签删了或 id 改了，失效登记）")
            continue
        for file, const in pins:
            if not guidance_constant_in(norm(e.get("formula") or ""), norm(const)):
                problems.append(f"[{meta_id}] 元数据 formula「{e.get('formula')}」不含页面 {file} 的常数「{const}」"
                                "（页面与公式文字口径不一致）")
    return problems


def guidance_texts(cfg: SubjectGuardConfig, pin: Mapping[str, list[tuple[str, str]]], *,
                   read: Reader = read_text) -> dict[str, str]:
    files = {f for pins in pin.values() for f, _ in pins}
    return {f: read(cfg.workpaper_dir / f) for f in files if (cfg.workpaper_dir / f).is_file()}


def guidance_problems(cfg: SubjectGuardConfig, meta: Iterable[Mapping[str, Any]],
                      pin: Mapping[str, list[tuple[str, str]]], *, read: Reader = read_text) -> list[str]:
    """页面侧 + 元数据侧两路问题合并。"""
    meta_by_id = {e["id"]: e for e in meta}
    return guidance_page_problems(pin, guidance_texts(cfg, pin, read=read)) + guidance_meta_problems(pin, meta_by_id)


# ── 声明文件登记 ──────────────────────────────────────────────────────────────

_JSDOC_RE = re.compile(r"/\*\*(?!\*)(.*?)\*/", re.S)  # 与生成器 _BLOCK_RE 同口径
_ID_TAG_RE = re.compile(r"^\s*\*?\s*@id\s+(\S+)", re.M)


def declaration_ids_in_text(text: str) -> set[str]:
    """声明文件文本里 JSDoc 块中 ``@id`` 标签的值（文件头说明里提到 id 但不写 ``@id`` 的不算）。"""
    return {m.group(1) for block in _JSDOC_RE.findall(text) for m in _ID_TAG_RE.finditer(block)}


def declaration_ids_in_meta(meta: Iterable[Mapping[str, Any]], declaration_file: str) -> set[str]:
    """元数据里 ``file`` 指向声明文件的条目 id。"""
    return {e["id"] for e in meta if e["file"] == declaration_file}


def declaration_registry_problems(text_ids: set[str], meta_ids: set[str], registry: Mapping[str, str], *,
                                  rerun_hint: str = "gen_formula_meta.py --write",
                                  skip_ids: frozenset[str] = frozenset()) -> list[str]:
    """两路 id 集合（解析声明文件文本 / 元数据 ``file`` 字段）各自与登记表键比较，并互相比较；
    返回问题清单（空 = 一致），每条点名 id。理由为空也算问题。

    ``skip_ids``（后端实现条目，:func:`backend_owned_problems` 的登记 id）不参与「未登记在 DECLARATION_REGISTRY」
    的比对——它们登记在 BACKEND_OWNED，不进本表；文本 ↔ 元数据一致性与空理由仍照查。"""
    problems = []
    keys = set(registry)
    for label, ids in (("声明文件文本", text_ids), ("元数据 file 指向声明文件的条目", meta_ids)):
        for i in sorted(ids - keys - skip_ids):
            problems.append(f"{label}里有 {i}，但未登记在 DECLARATION_REGISTRY（能挂到执行代码上就迁过去，不能迁就登记理由）")
        for i in sorted(keys - ids):
            problems.append(f"DECLARATION_REGISTRY 登记了 {i}，但{label}里没有（已迁走就删掉登记）")
    for i in sorted(text_ids ^ meta_ids):
        problems.append(f"{i}：声明文件文本与元数据不一致（生成物过期，重跑 {rerun_hint}）")
    for i, reason in registry.items():
        if not reason.strip():
            problems.append(f"DECLARATION_REGISTRY 的 {i} 没写理由")
    return problems


def declaration_problems(cfg: SubjectGuardConfig, meta: Iterable[Mapping[str, Any]], registry: Mapping[str, str], *,
                         read: Reader = read_text,
                         backend_owned: Mapping[str, Any] | None = None) -> list[str]:
    """声明文件 ↔ 登记表 ↔ 元数据三方一致；没有声明文件的科目，登记表必须为空、元数据不得指向声明文件。

    ``backend_owned`` 已登记的条目 id 跳过「未登记在 DECLARATION_REGISTRY」比对（见
    :func:`declaration_registry_problems` 的 ``skip_ids``）。"""
    if backend_owned is None:
        backend_owned = BACKEND_OWNED
    hint = f"gen_formula_meta.py --subject {cfg.subject} --write"
    if not cfg.declaration_file:
        return [f"{cfg.subject} 没有声明文件，DECLARATION_REGISTRY 却登记了 {i}" for i in sorted(registry)]
    text = read(cfg.repo / cfg.declaration_file)
    return declaration_registry_problems(declaration_ids_in_text(text),
                                         declaration_ids_in_meta(meta, cfg.declaration_file), registry,
                                         rerun_hint=hint, skip_ids=frozenset(backend_owned))


# ── 判据 3 / 4：表全覆盖与「无计算」可证伪 ─────────────────────────────────────


def sheet_coverage_problems(cfg: SubjectGuardConfig, meta: Iterable[Mapping[str, Any]],
                            sheets: Iterable[str] | None = None) -> list[str]:
    """``sheets``（缺省 = ``sheet_tab`` 的键）每张表都有元数据条目、或登记「无计算」/「待搬标签」、或共用别的表的条目。"""
    sheets = set(cfg.sheet_tab if sheets is None else sheets)
    covered = {s for e in meta for s in e["sheets"]}
    problems = [f"共用表 {src} 指向的 {target} 没有元数据条目" for src, target in sorted(cfg.shared_sheets.items())
                if target not in covered]
    uncovered = (sheets - covered - set(cfg.no_computation) - set(cfg.pending_tag_migration)
                 - set(cfg.shared_sheets))
    if uncovered:
        problems.append(f"这些表在公式管理里既无条目也未登记「无计算/待搬标签」：{sorted(uncovered)}")
    if covered & set(cfg.no_computation):
        problems.append(f"登记「无计算」的表却有元数据条目：{sorted(covered & set(cfg.no_computation))}")
    if covered & set(cfg.pending_tag_migration):
        problems.append(f"登记「待搬标签」的表已有元数据条目，请把它移出待搬清单："
                        f"{sorted(covered & set(cfg.pending_tag_migration))}")
    return problems


def no_computation_hits(cfg: SubjectGuardConfig, sheet: str, *, read: Reader = read_text) -> list[str]:
    """登记「无计算」的表：页面闭包（不含宿主、共享模块与跨表容器）引用到的共享计算模块导出函数。

    ``cfg.no_computation_tool_symbols`` 里的纯清洗工具（如 parseNum）不算命中——它们不派生新数值，
    只是「字符串 → number」转换（spec g-cycle G1-9/G1-14 边界）。"""
    exported: set[str] = set()
    for f in cfg.shared_modules:
        exported |= set(re.findall(r"export\s+(?:function|const)\s+(\w+)", read(f)))
    excluded = {s.resolve() for s in cfg.shared_modules}
    excluded |= {(cfg.workpaper_dir / c).resolve() for c in cfg.cross_table_containers}
    page = (closure_with_alias(cfg.workpaper_dir, cfg.sheet_tab[sheet])
            if cfg.alias_imports else closure(cfg.workpaper_dir, cfg.sheet_tab[sheet]))
    return sorted({
        sym for f in page if f not in excluded
        for sym in exported - cfg.no_computation_tool_symbols if re.search(rf"\b{sym}\b", read(f))
    })


def coverage_problems(cfg: SubjectGuardConfig, meta: Iterable[Mapping[str, Any]], *,
                      read: Reader = read_text) -> list[str]:
    """表全覆盖 + 每张「无计算」表可证伪 + 每张「待搬标签」表反证伪（有计算才允许登记待搬）。"""
    problems = sheet_coverage_problems(cfg, list(meta))
    for sheet in sorted(cfg.no_computation):
        hits = no_computation_hits(cfg, sheet, read=read)
        if hits:
            problems.append(f"{sheet} 登记为无计算，但页面引用了共享计算函数 {hits}")
    for sheet in sorted(cfg.pending_tag_migration):
        hits = no_computation_hits(cfg, sheet, read=read)
        if not hits:
            problems.append(f"{sheet} 登记为待搬标签（有计算），但页面闭包没引用共享计算函数——"
                            f"要么登记失实改回「无计算」，要么计算函数没进 shared_modules")
    return problems


# ── 说明文字不露标识符（公式中心「说明」列）──────────────────────────────────

#: 句中允许出现的英文词（至少 3 个字符才会被找出来）：技术术语与业务缩写，审计员认得；
#: SUM 是模板单元格公式里的 Excel 函数（「模板 K = B + SUM(F:G) − SUM(H:J)」照抄模板，审计员在模板里见过）
#: SUMIF 同理（K8-1 复现源模板用 SUMIF 按条件求和，审计员在 Excel 里认识）
SOURCE_TERM_WHITELIST = frozenset({"TB", "AJE", "RJE", "ECL", "CAS", "MUS", "SQL", "PDF", "LLM", "API", "UUID", "SUM", "SUMIF", "FV", "PD"})
_SOURCE_WORD_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]{2,}")
#: 模板单元格地址（I20、A28、B100）：照抄模板坐标，不是代码标识符
_CELL_REF_RE = re.compile(r"[A-Z]{1,3}\d{1,5}")


def split_trailing_symbols(text: str) -> tuple[str, list[str]]:
    """（说明文字, 结尾标识符列表）：与前端 ``formulaSurfacedRowView.splitDescription`` 同规则（结尾一组全角括号，
    按「、」「，」「,」「/」分段且每段都是 ASCII 标识符才拆），实现与实例服务追加后缀用的是同一个函数。"""
    from app.services.formula_hub.formula_instance import split_trailing_symbols as _split

    return _split(text)


def source_identifier_problems(meta: Iterable[Mapping[str, Any]], *,
                               whitelist: frozenset[str] = SOURCE_TERM_WHITELIST,
                               skip_ids: frozenset[str] = frozenset()) -> list[str]:
    """``source`` 去掉结尾标识符括号组后，剩余文字不得再有英文词（白名单术语除外）；问题点名 id。

    公式中心「说明」列只把结尾那组挪进悬浮提示，句中或夹在中文括号里的函数名审计员会直接看到 ——
    函数名一律挪到说明末尾的「（A、B）」里（不要删：判据 1 靠它查页面在用）。

    ``skip_ids``（后端实现条目，各科目 parity 守卫的 ``BACKEND_OWNED`` 登记）跳过：说明里的模块名是给
    维护者的可发现性线索（公式中心「数据链路」按模块追踪），且生成器的「声明 ↔ 元数据」逐字比对钉着
    声明文件不能单方面去掉。D3 两条 2026-12-17 已按用户拍板改平实中文，不回填豁免。"""
    problems = []
    for e in meta:
        if e.get("id") in skip_ids:
            continue
        text, _ = split_trailing_symbols(e.get("source") or "")
        words = [w for w in dict.fromkeys(_SOURCE_WORD_RE.findall(text))
                 if w not in whitelist and not _CELL_REF_RE.fullmatch(w)]
        if words:
            problems.append(f"{e['id']}：说明正文里有英文标识符 {words}（挪到说明末尾的「（A、B）」组里）")
    return problems


# ── 绑定完备性（R6.4）─────────────────────────────────────────────────────────


def binding_completeness_problems(subject: str, meta: Iterable[Mapping[str, Any]], realtime: Mapping[str, str], *,
                                  bindings: Any = None) -> list[str]:
    """每条元数据要么有 Value_Binding、要么有 Check_Binding、要么登记在 Realtime_Registry（id → 理由）。

    ``bindings`` 缺省 = ``formula_value_bindings.subject_bindings(subject)``（``SubjectBindings``）。另查三类过期 /
    无效登记：Realtime 里的 id 已有绑定、Realtime 里的 id 不在元数据、Realtime 理由为空；问题逐条点名 id。"""
    if bindings is None:
        from app.services.formula_hub.formula_value_bindings import subject_bindings

        bindings = subject_bindings(subject)
    value_ids = {b.meta_id for b in bindings.bindings}
    check_ids = set(bindings.check_bindings)
    bound = value_ids | check_ids
    ids = [e["id"] for e in meta]
    problems = [f"{subject} 的 {i}：既无值绑定、也无勾稽绑定、也不在 Realtime_Registry（登记绑定或写明只在前端算的理由）"
                for i in sorted(set(ids) - bound - set(realtime))]
    problems += [f"Realtime_Registry 的 {i} 已有{'值' if i in value_ids else '勾稽'}绑定（过期登记，删掉）"
                 for i in sorted(set(realtime) & bound)]
    problems += [f"Realtime_Registry 的 {i} 不在 {subject} 元数据里（标签删了或 id 改了，失效登记）"
                 for i in sorted(set(realtime) - set(ids))]
    problems += [f"Realtime_Registry 的 {i} 没写理由" for i, reason in sorted(realtime.items()) if not reason.strip()]
    return problems


#: 底稿 / 子表编码（D4、D7-2、G10A）：审计员认得，不算代码标识符
_REALTIME_CODE_RE = re.compile(r"[A-Z]{1,2}\d+(?:-\d+)?[A-Z]?")


def binding_coverage_problems(subject: str, meta: Iterable[Mapping[str, Any]], bindings: Any, *,
                              keys_fixture: Path | None = None,
                              backend_owned: Mapping[str, Any] | None = None) -> list[str]:
    """反向断言（rollout 复盘 P1-③，spec h-cycle 5.2）：键清单夹具非空时，三集合必须**覆盖全部**元数据 id。

    各科目 parity 守卫的 ``if not keys: assert BINDINGS == ()`` 是单向的（键空 ⇒ 无绑定），写入方建好、
    键清单刷新非空后，新增元数据 id 漏登记三集合不会有任何守卫报警。本判据补反方向：

    - ``keys_fixture`` 为 None 或空文件 ⇒ 返回空清单（保持原单分支语义，写入方未建的科目不受影响）；
    - 非空 ⇒ ``BINDINGS ∪ CHECK_BINDINGS ∪ REALTIME``（加 ``backend_owned`` 登记的后端实现条目）必须覆盖
      元数据全部 id，缺口逐条点名；
    - 互斥只查「同 id 同时有值绑定与勾稽绑定」这种真冲突（值与勾稽是两条独立展示链路）；
      REALTIME 与绑定重叠已由 :func:`binding_completeness_problems` 查（过期登记），这里不重复。

    2026-12-18 全 79 科目现扫（``tmp_h_task52/PROBE.txt``）：覆盖方向全部成立、真冲突 0 ⇒ 判据上线不制造新红。
    """
    if bindings is None:
        from app.services.formula_hub.formula_value_bindings import subject_bindings

        bindings = subject_bindings(subject)
    if keys_fixture is None or not Path(keys_fixture).is_file():
        return []
    keys = [ln for ln in Path(keys_fixture).read_text("utf-8").splitlines() if ln.strip()]
    if not keys:
        return []
    value_ids = {b.meta_id for b in bindings.bindings}
    check_ids = set(bindings.check_bindings)
    covered = value_ids | check_ids | set(bindings.realtime)
    if backend_owned:
        covered |= set(backend_owned)
    ids = {e["id"] for e in meta}
    problems = [f"{subject} 的 {i}：键清单 {keys_fixture.name} 非空（值来源已有记录），但既无值绑定、"
                f"也无勾稽绑定、也不在 Realtime_Registry / BACKEND_OWNED（登记绑定或写明只在前端算的理由）"
                for i in sorted(ids - covered)]
    problems += [f"{subject} 的 {i}：同时有值绑定与勾稽绑定（一个条目只能走一条展示链路，删掉一边）"
                 for i in sorted(value_ids & check_ids)]
    return problems


def realtime_reason_problems(realtime: Mapping[str, str]) -> list[str]:
    """REALTIME 理由（value_hint 悬浮显示给审计员）：不写英文标识符 / 空理由。

    允许 :data:`SOURCE_TERM_WHITELIST` 技术术语与底稿编码（``D4`` / ``D7-2`` / ``G10A``）；
    函数名 / 设计稿档位术语 / design 编号 / 值来源键名都会以英文标识符形式被点名。
    """
    bad: dict[str, list[str] | str] = {}
    for meta_id, reason in realtime.items():
        words = [w for w in _SOURCE_WORD_RE.findall(reason)
                 if w not in SOURCE_TERM_WHITELIST and not _REALTIME_CODE_RE.fullmatch(w)]
        if words or not reason.strip():
            bad[meta_id] = words or "空理由"
    return [f"REALTIME 理由含英文标识符：{meta_id} → {detail}" for meta_id, detail in sorted(bad.items())]
# ── 后端实现条目（spec d3-formula-center-onboarding-pilot C7 / R8.3）──────────

#: 后端实现条目登记表：元数据 id → (``"模块:属性"``, 理由)。骨架本身不含科目数据——
#: 各科目守卫侧登记后传参注入（或改本表）；空 dict 时零产出。
#: 值示例：``("app.services.formula_hub.d3_adjustment_bringin:plan", "统一刷新时按客户名带入调整")``
BACKEND_OWNED: dict[str, tuple[str, str]] = {}


def backend_owned_problems(meta: Iterable[Mapping[str, Any]],
                           backend_owned: Mapping[str, tuple[str, str]] | None = None) -> list[str]:
    """登记的后端实现条目逐条校验；问题点名 id。

    - 登记的 id 必须在元数据里（标签删了或 id 改了 ⇒ 失效登记）；
    - ``"模块:属性"`` 必须 importlib 可解析（模块存在且有该属性）；
    - 理由非空；
    - 元数据条目 ``owner`` 以 ``backend:`` 开头（否则该条目其实该走前端判据）。"""
    if backend_owned is None:
        backend_owned = BACKEND_OWNED
    by_id = {e["id"]: e for e in meta}
    problems = []
    for meta_id, (target, reason) in sorted(backend_owned.items()):
        entry = by_id.get(meta_id)
        if entry is None:
            problems.append(f"BACKEND_OWNED 登记的 {meta_id} 不在元数据里（标签删了或 id 改了，失效登记）")
            continue
        mod_name, _, attr = target.partition(":")
        if not mod_name or not attr:
            problems.append(f"{meta_id}：BACKEND_OWNED 登记「{target}」不是「模块:属性」形式")
        else:
            try:
                module = importlib.import_module(mod_name)
            except ImportError as exc:
                problems.append(f"{meta_id}：后端模块 {mod_name} 无法导入（{exc}）")
            else:
                if not hasattr(module, attr):
                    problems.append(f"{meta_id}：后端模块 {mod_name} 没有属性 {attr}（改名了要同步改 BACKEND_OWNED）")
        if not reason.strip():
            problems.append(f"BACKEND_OWNED 的 {meta_id} 没写理由")
        if not str(entry.get("owner") or "").startswith("backend:"):
            problems.append(f"{meta_id}：owner「{entry.get('owner')}」不以 backend: 开头（后端实现条目须写 backend:模块）")
    return problems

#: @/ 别名 import（Vue tsconfig paths：@/ = src/）。骨架原版 _IMPORT_RE 只认相对路径
#: （I/F/G 系页面全用相对 import），L 系页面（rollout 批 7 生成的）大范围用 @/ 别名
#: ⇒ 闭包抓不到 composable，判据 1 会假红（2026-12-18 L 波次 5.2 实测 48f 根因）。
_ALIAS_IMPORT_RE = re.compile(r"""from\s+['"]@/([^'"]+)['"]""")


def _resolve_alias(src_dir: Path, spec: str) -> Path | None:
    target = src_dir / spec
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file():
            return cand
    return None


@lru_cache(maxsize=None)
def closure_with_alias(workpaper_dir: Path, entry: "str | tuple[str, ...]", depth: int = 2) -> frozenset[Path]:
    """照 :func:`closure`（元组 = 各入口闭包并集），另解 ``@/`` 别名 import（src 根 = workpaper_dir 的上两级）。"""
    if isinstance(entry, tuple):
        out: frozenset[Path] = frozenset()
        for one in entry:
            out |= closure_with_alias(workpaper_dir, one, depth)
        return out
    start = (workpaper_dir / entry).resolve()
    src_root = workpaper_dir.parent.parent
    seen = {start}
    frontier = [start]
    for _ in range(depth):
        nxt = []
        for f in frontier:
            specs = _IMPORT_RE.findall(read_text(f)) + _ALIAS_IMPORT_RE.findall(read_text(f))
            for spec in specs:
                if spec.startswith("."):
                    hit = resolve_import(f, spec)
                else:
                    hit = _resolve_alias(src_root, spec)
                if hit and hit not in seen and hit.suffix in (".ts", ".vue"):
                    seen.add(hit)
                    nxt.append(hit)
        frontier = nxt
    return frozenset(seen)


def sheet_files_with_alias(cfg: SubjectGuardConfig, sheet: str) -> frozenset[Path]:
    """:func:`sheet_files` 的 @/ 别名版（L 系页面 import 形态；判据 1 /「无计算」证伪共用）。

    不改 :func:`sheet_files` 本身——I/F/G/H 系页面全相对 import，行为不变；L 系守卫传本函数。"""
    return closure_with_alias(cfg.workpaper_dir, cfg.sheet_tab[sheet]) | closure(cfg.workpaper_dir, cfg.host, 1)