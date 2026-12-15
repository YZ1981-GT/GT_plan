"""C 类一键裁剪清单：页签编码与清单读取的唯一实现（spec c-class-one-click-trim R1）。

清单 ``backend/data/c_class_trim_profile.json`` 按科目逐张列出 D~N 模板页签的类型、说明与默认处理，
由 ``scripts/gen/gen_c_class_trim_profile.py`` 从模板生成（清单里已有条目的处理保留，模板增减页签时重新生成）。
生成器与 render 时都用 :func:`sheet_trim_key` 把页签名换成编码，同一张表在单独的底稿和合并册里是同一个键。
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROFILE_PATH = Path(__file__).resolve().parents[2] / "data" / "c_class_trim_profile.json"

INDEX_KEY = "底稿目录"
NOTE_LISTED_KEY = "附注上市"
NOTE_SOE_KEY = "附注国企"
#: 程序行键 ``K8A#6`` 的分隔符（表编码里不会出现）
PROGRAM_ROW_SEP = "#"
#: 弹窗里不能改的分类（裁剪留痕在程序表里；审定表、披露表、底稿目录每个科目都要有；子程序表随组）
LOCKED_CATEGORIES = frozenset({"program", "subprogram", "index", "audited", "disclosure"})
CYCLES = "DEFGHIJKLMN"

#: 旧页签 / 说明页的特征词：不进清单，也不会被裁剪。「底稿目录 (2)」是合并册里重复的目录页。
LEGACY_SHEET_TOKENS = (
    "GT_Custom", "修订说明", "参考", "示例", "删除", "修订前", "原版", "备份", "旧版", "提示",
    "首发业务解答", "IPO企业", "市场平均收益率", "回函情况汇编", "移至", "（原）", "(原)", "-原",
    "原底稿", "底稿目录 (",
)
#: 名称本身不带特征词、但属于其他科目旧版的页签
LEGACY_SHEET_NAMES = frozenset({"长期应付职工薪酬实质性程序表 L2A", "邮件传真回函核对记录F1-12"})

_CODE = r"[A-N]\d{1,2}(?:-\d{1,2}){0,2}A?"
_CODE_IN_NAME = re.compile(_CODE)
_CODE_FULL = re.compile(rf"^{_CODE}$")


def is_legacy_sheet(sheet_name: str | None) -> bool:
    name = str(sheet_name or "").strip()
    return not name or name in LEGACY_SHEET_NAMES or any(t in name for t in LEGACY_SHEET_TOKENS)


def sheet_trim_key(sheet_name: str | None) -> str | None:
    """页签名 → 清单键：编码（``审定表D2-1`` → ``D2-1``）、底稿目录、附注上市 / 附注国企；旧页签或取不到编码 → None。"""
    name = str(sheet_name or "").strip()
    if is_legacy_sheet(name):
        return None
    if name.startswith(INDEX_KEY):
        return INDEX_KEY
    if "附注披露" in name:
        if "上市" in name:
            return NOTE_LISTED_KEY
        return NOTE_SOE_KEY if ("国企" in name or "国有" in name) else None
    codes = _CODE_IN_NAME.findall(name)
    return codes[-1] if codes else None


def is_sheet_code(key: str | None) -> bool:
    return bool(key) and bool(_CODE_FULL.match(str(key)))


def program_row_key(table: str, seq: int | str) -> str:
    return f"{str(table).strip().upper()}{PROGRAM_ROW_SEP}{int(seq)}"


def account_of_table(table_code: str) -> str:
    """程序表编码 → 科目（``K8A`` → ``K8``，``D4-22A`` → ``D4``）。"""
    m = re.match(r"^([A-N]\d+)", str(table_code or "").strip().upper())
    return m.group(1) if m else ""


@dataclass(frozen=True)
class ProfileItem:
    """清单里一张可判定的表（编码键）或一个程序行（``K8A#6``）。底稿目录 / 附注键按科目重复、固定保留，不在其中。"""

    key: str
    account: str
    kind: str  # sheet | program_row
    category: str
    trim: bool
    note: str
    names: tuple[str, ...] = ()
    group: tuple[str, ...] = ()

    @property
    def locked(self) -> bool:
        return self.category in LOCKED_CATEGORIES


@dataclass(frozen=True)
class Profile:
    raw: dict[str, Any]
    items: dict[str, ProfileItem]

    @property
    def version(self) -> str:
        return str(self.raw.get("version") or "")

    @property
    def default_reason(self) -> str:
        return str(self.raw.get("default_reason") or "")

    @property
    def accounts(self) -> list[dict[str, Any]]:
        return list(self.raw.get("accounts") or [])

    def category_label(self, category: str) -> str:
        return str(((self.raw.get("categories") or {}).get(category) or {}).get("label") or category)

    def trimmable(self, key: str) -> bool:
        item = self.items.get(key)
        return item is not None and not item.locked


_CACHE: dict[str, tuple[float, Profile]] = {}


def parse_profile(raw: dict[str, Any]) -> Profile:
    items: dict[str, ProfileItem] = {}
    for account in raw.get("accounts") or []:
        code = str(account["code"])
        for sheet in account.get("sheets") or []:
            key = str(sheet["key"])
            if not is_sheet_code(key):
                continue
            if key in items:
                raise ValueError(f"C 类裁剪清单编码重复：{key}（{items[key].account} / {code}）")
            items[key] = ProfileItem(key, code, "sheet", str(sheet["category"]), bool(sheet.get("trim")),
                                     str(sheet.get("note") or ""), tuple(sheet.get("names") or ()),
                                     tuple(sheet.get("group") or ()))
        for row in account.get("program_rows") or []:
            key = str(row["key"])
            if key in items:
                raise ValueError(f"C 类裁剪清单程序行重复：{key}")
            items[key] = ProfileItem(key, code, "program_row", "program_row", bool(row.get("trim")),
                                     str(row.get("note") or ""), (str(row.get("content") or ""),))
    return Profile(raw, items)


def load_profile(path: Path = PROFILE_PATH) -> Profile:
    """读清单（按文件修改时间缓存；手工调整后不用重启）。读不到或格式错时抛错，调用方决定降级。"""
    mtime = path.stat().st_mtime
    cached = _CACHE.get(str(path))
    if cached is not None and cached[0] == mtime:
        return cached[1]
    profile = parse_profile(json.loads(path.read_text(encoding="utf-8")))
    _CACHE[str(path)] = (mtime, profile)
    return profile
