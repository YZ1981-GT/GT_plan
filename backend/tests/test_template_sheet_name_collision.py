"""模板页签去空白后重名，编制指引会整本拒绝（spec page-4xx-and-open-without-write R4.1）。

编制指引按去掉全部空白的页签名做身份判重（`guidance_runtime_facts.normalize_render_sheet_facts`），
render-config 清册里出现两张归一后同名的页签就抛 `ValueError` ⇒ 按页签 422、整本 503。
A14-2 模板里「A14-2企业层面控制缺陷评价   」（A14-4 页签的拷贝残留）与「A14-2企业层面控制缺陷评价」
就是这样，所有项目的 A14-2 编制指引都打不开。

守卫：模板库每个底稿模板里，归一后同名的页签组至多留一张不被 render-config 跳过
（`wp_code_overrides.json` 的复合键 `{编码}-{页签名}` 或裸页签名 → `skip`）。
"""

from __future__ import annotations

import json
import re
import zipfile
from collections import defaultdict
from pathlib import Path
from xml.etree import ElementTree

BACKEND = Path(__file__).resolve().parents[1]
TEMPLATE_ROOT = BACKEND / "wp_templates"
OVERRIDES = json.loads((BACKEND / "app" / "data" / "wp_code_overrides.json").read_text(encoding="utf-8"))
_NS = {"m": "http://schemas.openxmlformats.org/spreadsheetml/2006/main"}
_CODE_RE = re.compile(r"^([A-Z]\d+(?:-\d+)*[A-Z]?)")


def _sheet_names(path: Path) -> list[str]:
    with zipfile.ZipFile(path) as zf:
        root = ElementTree.fromstring(zf.read("xl/workbook.xml"))
    return [el.get("name", "") for el in root.iterfind("m:sheets/m:sheet", _NS)]


def _normalized(name: str) -> str:
    return re.sub(r"\s+", "", name)


def _skipped(wp_code: str, sheet: str) -> bool:
    return OVERRIDES.get(f"{wp_code}-{sheet}") == "skip" or OVERRIDES.get(sheet) == "skip"


def _templates() -> list[Path]:
    return sorted(
        p for p in TEMPLATE_ROOT.rglob("*.xlsx")
        if "_reference" not in p.parts and not p.name.startswith("~$")
    )


def _offenders() -> list[str]:
    out: list[str] = []
    for path in _templates():
        m = _CODE_RE.match(path.stem)
        if not m:
            continue
        wp_code = m.group(1)
        try:
            names = _sheet_names(path)
        except (zipfile.BadZipFile, KeyError, ElementTree.ParseError):
            continue
        groups: dict[str, list[str]] = defaultdict(list)
        for name in names:
            groups[_normalized(name)].append(name)
        for group in groups.values():
            kept = [n for n in group if not _skipped(wp_code, n)]
            if len(group) > 1 and len(kept) > 1:
                out.append(f"{path.relative_to(TEMPLATE_ROOT)}: {[repr(n) for n in kept]}")
    return out


def test_scan_covers_template_library() -> None:
    files = _templates()
    assert len(files) > 300, f"模板库只扫到 {len(files)} 个文件，路径可能错了"
    assert any(p.stem.startswith("A14-2") for p in files)


def test_no_unskipped_sheet_name_collision() -> None:
    offenders = _offenders()
    assert not offenders, (
        "以下模板有去空白后重名的页签，编制指引会整本拒绝；在 wp_code_overrides.json 用"
        "`{编码}-{页签名}` → skip 跳过多余那张：\n" + "\n".join(offenders)
    )


def test_a14_2_copy_residue_is_skipped_and_real_sheet_kept() -> None:
    names = _sheet_names(next(p for p in _templates() if p.stem.startswith("A14-2")))
    residue = "A14-2企业层面控制缺陷评价   "
    assert residue in names and residue.strip() in names
    assert _skipped("A14-2", residue)
    assert not _skipped("A14-2", residue.strip())
