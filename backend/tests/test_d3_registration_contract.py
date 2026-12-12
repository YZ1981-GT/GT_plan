"""D3 预收账款 注册契约测试

验证 d3-prepaid-accounts componentType 在三处正确注册：
1. wp_code_overrides.json: D3、D3-1~D3-7 全部 → 'd3-prepaid-accounts'
2. VALID_COMPONENT_TYPES: 包含 'd3-prepaid-accounts'

**Validates: Requirements 20.5, 20.6, 20.7**
"""

from __future__ import annotations

import json
from pathlib import Path


# ──────────────────────────────────────────────────────────────────────
# 加载配置
# ──────────────────────────────────────────────────────────────────────

_JSON_PATH = Path(__file__).resolve().parent.parent / "app" / "data" / "wp_code_overrides.json"


def _load_overrides() -> dict[str, str]:
    with open(_JSON_PATH, encoding="utf-8") as f:
        return json.load(f)


# ──────────────────────────────────────────────────────────────────────
# wp_code_overrides 契约
# ──────────────────────────────────────────────────────────────────────

# D3/D3-1/D3-2 映射为主组件
D3_MAIN_MAPPINGS: dict[str, str] = {
    "D3": "d3-prepaid-accounts",
    "D3-1": "d3-prepaid-accounts",
    "D3-2": "d3-prepaid-accounts",
}

# D3-3~D3-7 同样映射为主组件（2026-12-11 按现行 overrides 改写）：
# `1a4a9d335`（2026-07-10）有意把它们从 skip 改成 d3-prepaid-accounts —— 子码底稿单独打开时
# 也要进主组件并定位到自己的页签；原「skip」口径自那时起恒红。
D3_SUB_SHEET_MAPPINGS: dict[str, str] = {
    "D3-3": "d3-prepaid-accounts",
    "D3-4": "d3-prepaid-accounts",
    "D3-5": "d3-prepaid-accounts",
    "D3-6": "d3-prepaid-accounts",
    "D3-7": "d3-prepaid-accounts",
}


def test_d3_main_wp_codes_mapped_to_d3_prepaid_accounts():
    """D3/D3-1/D3-2 映射为 'd3-prepaid-accounts'

    Validates: Requirements 20.6
    """
    overrides = _load_overrides()
    for wp_code, expected in D3_MAIN_MAPPINGS.items():
        assert wp_code in overrides, f"{wp_code!r} 不在 wp_code_overrides.json 中"
        assert overrides[wp_code] == expected, (
            f"{wp_code!r}: 期望 {expected!r}, 实际 {overrides[wp_code]!r}"
        )


def test_d3_sub_sheets_mapped_to_main_component():
    """D3-3~D3-7 映射为 'd3-prepaid-accounts'（子码底稿进主组件、定位到自己的页签）

    Validates: Requirements 20.6
    """
    overrides = _load_overrides()
    for wp_code, expected in D3_SUB_SHEET_MAPPINGS.items():
        assert wp_code in overrides, f"{wp_code!r} 不在 wp_code_overrides.json 中"
        assert overrides[wp_code] == expected, (
            f"{wp_code!r}: 期望 {expected!r}, 实际 {overrides[wp_code]!r}"
        )


# ──────────────────────────────────────────────────────────────────────
# VALID_COMPONENT_TYPES 契约
# ──────────────────────────────────────────────────────────────────────


def test_d3_prepaid_accounts_in_valid_component_types():
    """'d3-prepaid-accounts' 在 VALID_COMPONENT_TYPES 白名单中

    Validates: Requirements 20.7
    """
    from app.services.wp_classification_service import VALID_COMPONENT_TYPES

    assert "d3-prepaid-accounts" in VALID_COMPONENT_TYPES, (
        "'d3-prepaid-accounts' 未在 VALID_COMPONENT_TYPES 中注册，"
        "validate_overrides 启动时将 raise ValueError 阻止 uvicorn 启动"
    )
