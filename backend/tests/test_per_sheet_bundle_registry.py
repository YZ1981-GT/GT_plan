"""整册登记守卫（spec trim-review-retro-improvements R3）。

``wp_account_host.PER_SHEET_BUNDLES`` 手工维护：按页签各存一张底稿的整册（前端按 ``wpIdMap[页签编码]`` 读写各子底稿
自己的 id）若满足同组件判据却漏登记，子底稿会被存量归一并入主底稿、写入被换成主底稿 id，整册页签读不到数据。
本守卫只读文件、不连库：由覆盖表求同组件组，由前端登记表找到组件文件，看组件及其直接引用的本地文件是否按页签取
底稿 id，与登记双向核对。
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path

from app.services.c_class_trim_profile import account_of_table
from app.services.wp_account_host import PER_SHEET_BUNDLES, same_account_component
from app.services.wp_code_override_loader import load_wp_code_overrides

ROOT = Path(__file__).resolve().parents[2]
ENTRIES_DIR = ROOT / "audit-platform" / "frontend" / "src" / "components" / "workpaper" / "registry" / "entries"
PER_SHEET_ID = re.compile(r"\b(?:wpIdMap|subWpIdMap)\b")
_ENTRY = re.compile(
    r"componentType:\s*'([^']+)',\s*component:\s*defineAsyncComponent\(\s*\(\)\s*=>\s*import\('([^']+)'\)\s*\)")
_LOCAL_IMPORT = re.compile(r"""(?:\bfrom\s+|\bimport\s*\(\s*)['"](\.{1,2}/[^'"]+)['"]""")


def same_component_groups(overrides: dict[str, str]) -> dict[str, set[str]]:
    groups: dict[str, set[str]] = defaultdict(set)
    for raw in overrides:
        code = str(raw).strip().upper()
        account = account_of_table(code)
        if account and account != code and same_account_component(code, account, overrides):
            groups[str(overrides[code])].add(code)
    return dict(groups)


def registry_files() -> dict[str, Path]:
    out: dict[str, Path] = {}
    for entry_file in sorted(ENTRIES_DIR.glob("*.ts")):
        for component_type, rel in _ENTRY.findall(entry_file.read_text(encoding="utf-8")):
            out[component_type] = (entry_file.parent / rel).resolve()
    return out


def _resolve(base: Path, rel: str) -> Path | None:
    target = (base.parent / rel).resolve()
    for cand in (target, target.with_suffix(".ts"), target.with_suffix(".vue"), target / "index.ts"):
        if cand.is_file() and cand.suffix in (".ts", ".vue"):
            return cand
    return None


def reads_per_sheet_ids(component: Path) -> bool:
    """组件本身或它直接引用的本地 .ts / .vue 里出现 ``wpIdMap`` / ``subWpIdMap``。"""
    text = component.read_text(encoding="utf-8")
    if PER_SHEET_ID.search(text):
        return True
    for rel in _LOCAL_IMPORT.findall(text):
        dep = _resolve(component, rel)
        if dep is not None and PER_SHEET_ID.search(dep.read_text(encoding="utf-8")):
            return True
    return False


def per_sheet_groups() -> set[str]:
    files = registry_files()
    return {comp for comp in same_component_groups(load_wp_code_overrides())
            if comp in files and reads_per_sheet_ids(files[comp])}


def test_registry_is_parsed():
    files = registry_files()
    assert len(files) > 150, "登记表解析不到组件（正则失效会让守卫恒绿）"
    assert files["b60-strategy"].name == "GtB60Bundle.vue" and files["b60-strategy"].is_file()
    assert files["d2-accounts-receivable"].is_file()


def test_detector_tells_bundle_from_ordinary_component():
    files = registry_files()
    assert reads_per_sheet_ids(files["b60-strategy"]) is True
    assert reads_per_sheet_ids(files["d2-accounts-receivable"]) is False
    groups = same_component_groups(load_wp_code_overrides())
    assert "B60-1" in groups["b60-strategy"] and "D2-6" in groups["d2-accounts-receivable"]


def test_per_sheet_bundles_match_frontend():
    """按页签取底稿 id 的同组件组 == ``PER_SHEET_BUNDLES``（漏登记、过期登记都报）。"""
    found = per_sheet_groups()
    missing = sorted(found - set(PER_SHEET_BUNDLES))
    stale = sorted(set(PER_SHEET_BUNDLES) - found)
    assert not missing, f"前端按页签取各子底稿 id、却没登记在 PER_SHEET_BUNDLES：{missing}"
    assert not stale, f"PER_SHEET_BUNDLES 登记了不是按页签取 id 的同组件组：{stale}"


def test_b60_hides_sheets_borrowed_from_b60_1():
    """B60 的底稿文件是 docx、没有自己的页签分类，按候选规则借用 B60-1 的分类；借来的数据表页签在 B60 上按名取不到网格，
    恒显示「数据尚未导入」⇒ 用复合键 ``B60-{页签名}`` skip（spec trim-review-retro-improvements R2）。
    依据离线分类缓存：分类表页签名改了（现为「B61-1…」，模板里是「B60-1…」）这里会报，复合键要跟着改。"""
    import json

    cache = json.loads((ROOT / "backend" / "data" / "acnr" / "sources" / "classification_cache.json")
                       .read_text(encoding="utf-8"))
    overrides = load_wp_code_overrides()
    assert not [r for r in cache if r.get("wp_code") == "B60"], "B60 有了自己的分类 ⇒ 复合键 skip 可能不再需要"
    borrowed = sorted({r["sheet_name"] for r in cache if r.get("wp_code") == "B60-1"
                       and r.get("sheet_name") not in ("底稿目录", "GT_Custom")})
    assert borrowed, "分类缓存里找不到 B60-1 的页签"
    assert [n for n in borrowed if overrides.get(f"B60-{n}") != "skip"] == []
