"""D~N 底稿表间关联清单（spec formula-hub-data-chain-closure R5.5）。

逐个公式推送登记的 D~N 主编码输出：

* ``audited_source``：后端审定合计从哪里读（``rows`` 行清单 / ``key`` 合计键 / ``by_mode`` 按模式 /
  ``unavailable`` 前端没有可读合计 / ``dynamic_rows`` / ``fixed_rows`` / ``sections`` / ``anchor`` 只有公式锚点）；
* ``linked``：是否已登记明细表 → 审定表行关联（``wp_table_linkage.json``）；
* ``detail_item`` / ``audited_items``：已关联时的明细行清单键与审定块键。

用法::

    python backend/scripts/gen/gen_wp_table_linkage_inventory.py          # 写 backend/data/wp_table_linkage_inventory.json
    python backend/scripts/gen/gen_wp_table_linkage_inventory.py --check  # 不写，与已提交产物不一致 exit 2
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(BACKEND))

OUT = BACKEND / "data" / "wp_table_linkage_inventory.json"
CYCLES = tuple("DEFGHIJKLMN")


def build() -> dict:
    from app.services.formula_hub.table_linkage import audited_items, detail_items, load_registry
    from app.services.formula_push.bindings import _REGISTRY
    from app.services.formula_push.bindings.balance_adj import _SPECS
    from app.services.formula_push.bindings.balance_adj_extract import (
        AUDITED_SOURCES, ByMode, Key, Rows, Unavailable,
    )

    linkage = load_registry()

    def source_kind(code: str) -> str:
        totals = AUDITED_SOURCES.get(code)
        if totals is not None:
            kinds = set()
            for src in (totals.receivable, totals.net):
                kinds.add({Rows: "rows", Key: "key", ByMode: "by_mode", Unavailable: "unavailable"}[type(src)])
            return "+".join(sorted(kinds))
        spec = _SPECS.get(code)
        if spec is not None:
            return "dynamic_rows" if spec.dynamic_rows else "sections" if spec.sections else "fixed_rows"
        return "anchor"

    entries = []
    for code in sorted((c for c in _REGISTRY if c[:1] in CYCLES), key=lambda c: (c[0], int(c[1:]))):
        entry = linkage.get(code)
        entries.append({
            "wp_code": code,
            "binding": str(_REGISTRY[code]).split(":", 1)[0].rsplit(".", 1)[-1] if isinstance(_REGISTRY[code], str) else "custom",
            "audited_source": source_kind(code),
            "linked": entry is not None,
            "detail_item": "+".join(detail_items(entry)) if entry else None,
            "audited_items": audited_items(entry) if entry else [],
        })
    counts = {
        "codes": len(entries),
        "linked": sum(e["linked"] for e in entries),
        "audited_unavailable": sum("unavailable" in e["audited_source"] for e in entries),
    }
    return {"_doc": "生成文件，勿手改；python backend/scripts/gen/gen_wp_table_linkage_inventory.py", "counts": counts,
            "entries": entries}


def render(data: dict) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n", 1)[0])
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    text = render(build())
    if args.check:
        current = OUT.read_bytes().decode("utf-8").replace("\r\n", "\n") if OUT.exists() else ""
        if current != text:
            print("D~N 底稿表间关联清单与仓库现状不一致，请重新生成", file=sys.stderr)
            return 2
        print("D~N 底稿表间关联清单与仓库现状一致")
        return 0
    OUT.write_bytes(text.encode("utf-8"))
    print(f"已写入 {OUT.relative_to(BACKEND.parent)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
