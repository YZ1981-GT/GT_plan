"""生成附注行标题库 ``backend/data/note_row_title_library.json``（单一来源：两版附注模板种子）。

附注表格按实际内容出行后，没有数的模板行不再留在附注里（spec disclosure-dynamic-rows-from-workpaper R8）。公式推送按行名
找行，行不在了就要知道「这张表本来有没有这一行、排在哪」——标题库给出每张表的模板行标题与顺序，推送找不到行时按标题库
补行、按模板顺序插回原位（R9）。

用法::

    python backend/scripts/gen/gen_note_row_title_library.py           # 生成
    python backend/scripts/gen/gen_note_row_title_library.py --check   # 与模板不一致 exit 2（CI / 守卫用）

输出幂等：内容不变不改文件。
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
DATA = BACKEND / "data"
OUT = DATA / "note_row_title_library.json"
TEMPLATES = ("soe", "listed")


def build() -> dict:
    lib: dict = {
        "_doc": "附注行标题库：每张模板表的行标题与顺序（由 gen_note_row_title_library.py 从 note_template_{soe,listed}.json "
                "生成，勿手改）。公式推送找不到行时按标题补行、按模板顺序插回（spec disclosure-dynamic-rows-from-workpaper R9）。",
        "templates": {},
    }
    for t in TEMPLATES:
        data = json.loads((DATA / f"note_template_{t}.json").read_text(encoding="utf-8"))
        sections: dict = {}
        for sec in data.get("sections") or []:
            number = str(sec.get("section_number") or "").strip()
            if not number:
                continue
            tables: dict = {}
            for tbl in sec.get("tables") or []:
                name = str(tbl.get("name") or "").strip()
                rows = []
                for row in tbl.get("rows") or []:
                    if not isinstance(row, dict):
                        continue
                    label = str(row.get("label") or "").strip()
                    if not label:
                        continue
                    item = {"label": label}
                    row_type = str(row.get("row_type") or "")
                    if row.get("is_total") or row_type in ("total", "subtotal"):
                        item["total"] = True
                    elif row_type and row_type != "data":
                        item["row_type"] = row_type
                    codes = [str(c) for c in (row.get("account_codes") or []) if str(c).strip()]
                    if codes:
                        item["account_codes"] = codes
                    rows.append(item)
                if name and rows and name not in tables:
                    tables[name] = rows
            if tables:
                sections[number] = tables
        lib["templates"][t] = sections
    return lib


def render(lib: dict) -> str:
    return json.dumps(lib, ensure_ascii=False, indent=1) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="生成附注行标题库")
    ap.add_argument("--check", action="store_true", help="只核对，不写；不一致 exit 2")
    args = ap.parse_args(argv)
    text = render(build())
    current = OUT.read_text(encoding="utf-8") if OUT.exists() else ""
    if args.check:
        if current != text:
            print(f"❌ {OUT.name} 与附注模板不一致，请运行 gen_note_row_title_library.py 重新生成")
            return 2
        print(f"✅ {OUT.name} 与附注模板一致")
        return 0
    if current != text:
        OUT.write_text(text, encoding="utf-8")
        print(f"已生成 {OUT}")
    else:
        print(f"{OUT.name} 无变化")
    return 0


if __name__ == "__main__":
    sys.exit(main())
