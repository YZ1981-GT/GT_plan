"""公式元数据（``backend/data/formula_meta/{循环}.json``）的轻量读取：按元数据 id 取 ``name`` / ``formula``。

spec d1-formula-center-instance-driven 任务 6（R4.1）：推送规则的 ``source.formula_ref``、检查表来源标签
都引用同一份元数据 id，不再各写一份文字。生成物由 ``scripts/gen/gen_d1_formula_meta.py`` 从前端 JSDoc 标签扫描产出。

只依赖 json / pathlib：推送规则加载器（``formula_push.rules``）也引用本模块，不能拉起 formula_hub 其他模块。
元数据文件按循环代号命名（``D1`` → ``d1.json``）；没有该循环的文件 ⇒ 空索引（调用方据此报错或回退）。
"""
from __future__ import annotations

import json
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Any

META_DIR = Path(__file__).resolve().parents[3] / "data" / "formula_meta"


def meta_path(wp_code: str, meta_dir: Path | None = None) -> Path:
    return (meta_dir or META_DIR) / f"{wp_code.lower()}.json"


@lru_cache(maxsize=16)
def _index_cached(path: str, mtime_ns: int) -> Mapping[str, Mapping[str, Any]]:
    doc = json.loads(Path(path).read_text("utf-8"))
    return {str(e["id"]): e for e in doc.get("entries") or [] if isinstance(e, Mapping) and e.get("id")}


def meta_mtime_ns(wp_code: str, meta_dir: Path | None = None) -> int:
    """元数据文件修改时间（无文件 = 0）；推送规则缓存键带上它，生成物重写后规则重新解析。"""
    p = meta_path(wp_code, meta_dir)
    return p.stat().st_mtime_ns if p.exists() else 0


def meta_index(wp_code: str, meta_dir: Path | None = None) -> Mapping[str, Mapping[str, Any]]:
    """``{元数据 id: 条目}``（按文件 mtime 缓存）；没有该循环的元数据文件 ⇒ ``{}``。"""
    p = meta_path(wp_code, meta_dir)
    if not p.exists():
        return {}
    return _index_cached(str(p.resolve()), p.stat().st_mtime_ns)


def meta_formula(wp_code: str, meta_id: str, meta_dir: Path | None = None) -> str | None:
    entry = meta_index(wp_code, meta_dir).get(meta_id)
    text = entry.get("formula") if entry else None
    return text if isinstance(text, str) and text.strip() else None


def meta_name(wp_code: str, meta_id: str, part: int | None = None) -> str | None:
    """元数据 ``name``；``part`` = 按「 / 」拆开后的第几段（一条元数据并列登记两个值时，如「借方合计 / 贷方合计」）。

    id 不存在或段号越界 ⇒ ``None``（调用方回退字段名；守卫 ``test_d1_formula_text_single_source`` 拦漂移）。
    """
    entry = meta_index(wp_code).get(meta_id)
    name = entry.get("name") if entry else None
    if not isinstance(name, str) or not name.strip():
        return None
    if part is None:
        return name.strip()
    parts = [s.strip() for s in name.split(" / ")]
    return parts[part] if 0 <= part < len(parts) and parts[part] else None
