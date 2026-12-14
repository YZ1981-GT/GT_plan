#!/usr/bin/env python
# 参考副本：原样取自基准提交 3dabfe846 的 backend/scripts/gen/gen_d1_formula_meta.py
# （git show 3dabfe846:backend/scripts/gen/gen_d1_formula_meta.py，改动前的 D1 扫描器）。
# 只用于 test_formula_meta_gen_properties.py 的 Property 1 对照，不得被生产代码引用、不得修改；
# 除本段注释外与该提交逐字节一致。
"""扫描前端 D1 函数旁的 JSDoc 公式标签，生成 ``backend/data/formula_meta/d1.json``。

公式文字、分类、所属表只写在前端函数旁（spec d1-formula-center-instance-driven R2）。
本脚本只解析 ``/** ... */`` 注释块，**不解析函数体**；输出按「表 → @order → id」排序、无时间戳，内容不变则字节不变。

标签语法（一个注释块里可写多组，每组以 ``@formula`` 开头）::

    /**
     * 说明文字（与标签组之间空一行）
     *
     * @formula 期初未审 + 本期增加 − 本期减少      必填；公式文字
     * @name 期末未审数                            必填；项目名
     * @category 计算                              必填；取数 | 计算 | logic_check
     * @sheet D1-2                                 必填；可写多个（逗号 / 顿号分隔，或重复 @sheet）
     * @id d1-2.current-unadjusted                 必填；小写字母数字，以 . 或 - 连接，全 D1 唯一
     * @order 20                                   可选；表内显示顺序（正整数，按 10 递增留空位）
     * @template H = B + F − G                     可选；模板单元格公式，单独成字段（模板改版时单独校验）
     * @source 模板 H = B + F − G（calcCurrentUnadjusted）   可选；给审计师看的说明
     * @owner useD1DetailCategory                  可选；页面上执行这条公式的模块，缺省 = 标签所在文件名
     * @symbol eclDifference                       可选；缺省 = 注释块后紧跟的声明名
     * @expand noteType                            可选；noteType（按票据种类）| agingSegment（按账龄段）
     */

- 标签值可跨行：后续行不以 ``@`` 开头即为续行，遇空行、下一个标签或注释块结尾为止；
  续行与上一行拼接时，两侧边界字符都是中文 / 全角字符则直接拼接，否则加一个空格。
- 第一个 ``@formula`` 之前出现本规范的标签 ⇒ 报错（孤立标签）；其他 JSDoc 标签（@param 等）不影响。
- 不含 ``@formula`` 的注释块整块忽略。

显示顺序（公式中心表内条目顺序）：
- 生成物按 ``(首张表在 D1_SHEET_LABEL_MAP 中的位置, @order, id)`` 排序；实例服务再按「表 → @order」排，
  同一 ``@order`` 下保持生成物顺序。顺序只看 ``@order``，改 id 不改变顺序。
- ``@order`` 是**表内**序号：同一张表里不得重复（重复 ⇒ 报错）；跨表可以重复。
- 新条目落点：插到两条之间就取它们 ``@order`` 之间的数（如 20、30 之间取 25）；不写 ``@order`` ⇒
  排在该表所有写了 ``@order`` 的条目之后，多条之间按 id。

用法：``--write``（默认）写生成物；``--check`` 与生成物比对，漂移 exit 2 并点名新增 / 删除 / 改动的 id；
标签有错 exit 1。
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
REPO = BACKEND.parent
FRONTEND_SRC = REPO / "audit-platform" / "frontend" / "src"
OUTPUT_PATH = BACKEND / "data" / "formula_meta" / "d1.json"

#: 扫描范围（相对 FRONTEND_SRC）。d1FormulaDeclarations.ts 由 d1*.ts 覆盖。
SCAN_GLOBS: tuple[str, ...] = (
    "components/workpaper/composables/useD1*.ts",
    "components/workpaper/composables/d1*.ts",
    "components/workpaper/d1/**/*.ts",
    "components/workpaper/d1/**/*.vue",
    "components/workpaper/GtD1NotesReceivable.vue",
    "composables/d1*.ts",
)
#: 合法 sheet 取自前端 D1_SHEET_LABEL_MAP（单一来源）
SHEET_LABELS_FILE = "components/workpaper/composables/d1SheetLabels.ts"

VERSION = 1
CATEGORIES: tuple[str, ...] = ("取数", "计算", "logic_check")
EXPANDS: tuple[str, ...] = ("noteType", "agingSegment")
TAGS = frozenset({
    "formula", "name", "category", "sheet", "id", "order", "template", "source", "owner", "symbol", "expand",
})
REQUIRED: tuple[str, ...] = ("formula", "name", "category", "sheet", "id")
#: 生成物字段顺序
FIELDS: tuple[str, ...] = (
    "id", "sheets", "order", "name", "formula", "category", "source", "template_ref", "expand", "symbol", "owner",
    "file",
)

_BLOCK_RE = re.compile(r"/\*\*(?!\*)(.*?)\*/", re.S)
_VUE_SCRIPT_RE = re.compile(r"<script\b[^>]*>(.*?)</script>", re.S)
_TAG_RE = re.compile(r"^@([A-Za-z]+)(?:\s+(.*))?$")
_DECL_RE = re.compile(
    r"\s*(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s*\*?\s*([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*))"
)
_ID_RE = re.compile(r"^[a-z0-9]+(?:[.\-][a-z0-9]+)*$")
_ORDER_RE = re.compile(r"^[1-9]\d{0,5}$")
_IDENT_RE = re.compile(r"^[A-Za-z_$][\w$]*$")
_SHEET_SPLIT_RE = re.compile(r"[,，、\s]+")
_LABEL_MAP_RE = re.compile(r"D1_SHEET_LABEL_MAP[^=]*=\s*\{(.*?)\n\s*\}", re.S)
_LABEL_KEY_RE = re.compile(r"^\s*(?:'([^']+)'|\"([^\"]+)\"|([^\s:'\"]+))\s*:", re.M)


@dataclass
class ScanResult:
    entries: list[dict] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def _is_wide(ch: str) -> bool:
    return ord(ch) >= 0x2E80


def _join(prev: str, nxt: str) -> str:
    if not prev:
        return nxt
    if not nxt:
        return prev
    return prev + nxt if (_is_wide(prev[-1]) and _is_wide(nxt[0])) else f"{prev} {nxt}"


def _normalize_newlines(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def _regions(text: str, is_vue: bool) -> list[tuple[int, int]]:
    if not is_vue:
        return [(0, len(text))]
    return [m.span(1) for m in _VUE_SCRIPT_RE.finditer(text)]


def _block_lines(body: str) -> list[str]:
    out = []
    for raw in body.split("\n"):
        line = raw.strip()
        if line.startswith("*"):
            line = line[1:]
            if line.startswith(" "):
                line = line[1:]
        out.append(line.rstrip())
    return out


def _parse_block(body: str) -> tuple[list[dict[str, list[str]]], list[str]]:
    """一个注释块 → 标签组列表（每组 tag → 值列表）、错误列表。"""
    groups: list[dict[str, list[str]]] = []
    errors: list[str] = []
    cur: dict[str, list[str]] | None = None
    last: str | None = None
    for line in _block_lines(body):
        s = line.strip()
        m = _TAG_RE.match(s)
        if m:
            tag, val = m.group(1), (m.group(2) or "").strip()
            if tag == "formula":
                cur = {}
                groups.append(cur)
            if tag in TAGS:
                if cur is None:
                    errors.append(f"孤立标签 @{tag}（第一个 @formula 之前）")
                    last = None
                    continue
                cur.setdefault(tag, []).append(val)
                last = tag
            else:
                last = None  # 其他 JSDoc 标签：结束续行
        elif not s:
            last = None
        elif last is not None and cur is not None:
            cur[last][-1] = _join(cur[last][-1], s)
    return groups, errors


def parse_known_sheets(labels_text: str) -> list[str]:
    m = _LABEL_MAP_RE.search(_normalize_newlines(labels_text))
    if not m:
        return []
    return [next(g for g in km.groups() if g) for km in _LABEL_KEY_RE.finditer(m.group(1))]


def _group_to_entry(
    g: dict[str, list[str]], *, file: str, symbol_hint: str | None, known_sheets: set[str], where: str,
) -> tuple[dict | None, list[str]]:
    errs: list[str] = []
    for tag, vals in g.items():
        if tag != "sheet" and len(vals) > 1:
            errs.append(f"{where}：@{tag} 重复出现 {len(vals)} 次")
    for tag in REQUIRED:
        if not any(v.strip() for v in g.get(tag, [])):
            errs.append(f"{where}：缺少必填标签 @{tag}")

    def one(tag: str) -> str | None:
        vals = g.get(tag)
        return vals[0].strip() or None if vals else None

    entry_id = one("id")
    if entry_id and not _ID_RE.match(entry_id):
        errs.append(f"{where}：@id {entry_id!r} 不合规（小写字母数字，以 . 或 - 连接）")
    category = one("category")
    if category and category not in CATEGORIES:
        errs.append(f"{where}：@category {category!r} 不在白名单 {'|'.join(CATEGORIES)}")
    order_text = one("order")
    order: int | None = None
    if order_text is not None:
        if _ORDER_RE.match(order_text):
            order = int(order_text)
        else:
            errs.append(f"{where}：@order {order_text!r} 不是正整数")
    expand = one("expand")
    if expand and expand not in EXPANDS:
        errs.append(f"{where}：@expand {expand!r} 不在白名单 {'|'.join(EXPANDS)}")
    sheets: list[str] = []
    for val in g.get("sheet", []):
        for sheet in _SHEET_SPLIT_RE.split(val.strip()):
            if sheet and sheet not in sheets:
                sheets.append(sheet)
    for sheet in sheets:
        if sheet not in known_sheets:
            errs.append(f"{where}：@sheet {sheet!r} 不是 D1_SHEET_LABEL_MAP 里的表")
    symbol = one("symbol") or symbol_hint
    if symbol and not _IDENT_RE.match(symbol):
        errs.append(f"{where}：@symbol {symbol!r} 不是合法标识符")
    if errs:
        return None, errs
    entry = {
        "id": entry_id,
        "sheets": sheets,
        "order": order,
        "name": one("name"),
        "formula": one("formula"),
        "category": category,
        "source": one("source"),
        "template_ref": one("template"),
        "expand": expand,
        "symbol": symbol,
        "owner": one("owner") or Path(file).stem,
        "file": file,
    }
    return {k: entry[k] for k in FIELDS}, []


def scan_sources(sources: Mapping[str, str]) -> ScanResult:
    """sources：{相对仓库根的 posix 路径: 文件文本}。纯函数，便于在内存里做变异检验。"""
    result = ScanResult()
    labels_key = next((k for k in sources if k.endswith(SHEET_LABELS_FILE)), None)
    sheet_list = parse_known_sheets(sources[labels_key]) if labels_key else []
    known = set(sheet_list)
    if not known:
        result.errors.append(f"读不到 {SHEET_LABELS_FILE} 的 D1_SHEET_LABEL_MAP，无法校验 @sheet")
    seen: dict[str, str] = {}
    order_seen: dict[tuple[str, int], str] = {}
    for file in sorted(sources):
        text = _normalize_newlines(sources[file])
        for start, end in _regions(text, file.endswith(".vue")):
            for m in _BLOCK_RE.finditer(text, start, end):
                body = m.group(1)
                if "@formula" not in body:
                    continue
                line_no = text.count("\n", 0, m.start()) + 1
                where = f"{file}:{line_no}"
                groups, errs = _parse_block(body)
                result.errors.extend(f"{where}：{e}" for e in errs)
                decl = _DECL_RE.match(text, m.end(), end)
                hint = (decl.group(1) or decl.group(2)) if decl else None
                for g in groups:
                    entry, gerrs = _group_to_entry(g, file=file, symbol_hint=hint, known_sheets=known, where=where)
                    result.errors.extend(gerrs)
                    if entry is None:
                        continue
                    if entry["id"] in seen:
                        result.errors.append(f"{where}：@id {entry['id']!r} 重复（已在 {seen[entry['id']]}）")
                        continue
                    seen[entry["id"]] = where
                    if entry["order"] is not None:
                        dup = [s for s in entry["sheets"] if (s, entry["order"]) in order_seen]
                        for s in dup:
                            result.errors.append(
                                f"{where}：@order {entry['order']} 在 {s} 表内重复（已被 {order_seen[(s, entry['order'])]} 占用）"
                            )
                        for s in entry["sheets"]:
                            order_seen.setdefault((s, entry["order"]), entry["id"])
                    result.entries.append(entry)
    result.entries.sort(key=lambda e: sort_key(e, sheet_list))
    return result


def sort_key(entry: Mapping, sheet_list: list[str]) -> tuple:
    """生成物顺序：首张表在 D1_SHEET_LABEL_MAP 的位置 → 表内 @order（未写的殿后）→ id。"""
    first = entry["sheets"][0] if entry["sheets"] else ""
    rank = sheet_list.index(first) if first in sheet_list else len(sheet_list)
    order = entry.get("order")
    return (rank, order is None, order or 0, entry["id"])


def collect_sources(
    src_root: Path = FRONTEND_SRC, *, reader: Callable[[Path], str] | None = None,
) -> dict[str, str]:
    """按 SCAN_GLOBS 读取文件文本（跳过测试文件）。reader 可替换，供进程内变异检验。"""
    read = reader or (lambda p: p.read_bytes().decode("utf-8"))
    files: set[Path] = set()
    for pattern in SCAN_GLOBS:
        files.update(p for p in src_root.glob(pattern) if p.is_file())
    out: dict[str, str] = {}
    for path in sorted(files):
        rel = path.resolve().relative_to(REPO.resolve()).as_posix()
        if "/__tests__/" in rel or ".spec." in rel or ".test." in rel:
            continue
        out[rel] = read(path)
    return out


def render(entries: list[dict]) -> str:
    return json.dumps({"version": VERSION, "entries": entries}, ensure_ascii=False, indent=2) + "\n"


def diff_ids(existing_text: str, entries: list[dict]) -> tuple[list[str], list[str], list[str]]:
    """（新增, 删除, 改动）id；旧文件解析失败视为全部新增。"""
    try:
        old = {e["id"]: e for e in json.loads(existing_text).get("entries", [])}
    except (ValueError, AttributeError, KeyError, TypeError):
        old = {}
    new = {e["id"]: e for e in entries}
    added = sorted(set(new) - set(old))
    removed = sorted(set(old) - set(new))
    changed = sorted(i for i in set(new) & set(old) if new[i] != old[i])
    return added, removed, changed


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="生成 D1 公式元数据 backend/data/formula_meta/d1.json")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--write", action="store_true", help="写入模式（默认）")
    mode.add_argument("--check", action="store_true", help="检查模式：与生成物不一致 exit 2")
    parser.add_argument("--output", type=Path, default=OUTPUT_PATH, help="生成物路径")
    args = parser.parse_args(argv)

    result = scan_sources(collect_sources())
    if result.errors:
        print("D1 公式标签有错：", file=sys.stderr)
        for err in result.errors:
            print(f"  - {err}", file=sys.stderr)
        return 1
    content = render(result.entries)

    if args.check:
        if not args.output.exists():
            print(f"生成物不存在：{args.output}", file=sys.stderr)
            return 2
        existing = args.output.read_bytes().decode("utf-8")
        if existing == content:
            print(f"D1 公式元数据与前端标签一致（{len(result.entries)} 条）")
            return 0
        added, removed, changed = diff_ids(existing, result.entries)
        msg = ["D1 公式元数据与前端标签不一致，请运行 gen_d1_formula_meta.py --write"]
        if added:
            msg.append(f"  新增：{added}")
        if removed:
            msg.append(f"  删除：{removed}")
        if changed:
            msg.append(f"  改动：{changed}")
        if not (added or removed or changed):
            msg.append("  条目相同但文件字节不同（格式 / 顺序漂移）")
        print("\n".join(msg), file=sys.stderr)
        return 2

    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_bytes(content.encode("utf-8"))
    print(f"已生成 {args.output}（{len(result.entries)} 条）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
