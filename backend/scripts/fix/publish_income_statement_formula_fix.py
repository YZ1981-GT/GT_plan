#!/usr/bin/env python
"""利润表全局公式修正（四套准则），经公式管理全局发布通道发布。默认只预览，``--apply`` 才发布。

修正内容（2026-11-30【测试】安徽实测：利润表净利润 11,866,028.87 ≠ 试算表审定损益净额 −12,595,659.04）：
- IS-002 营业成本 = SUM_TB('6401~6499') 含 6403 税金及附加，与 IS-003 重复扣减 ⇒ 拆成 6401~6402 + 6404~6499
- IS-019 营业利润把信用 / 资产减值损失（正数）按「加」⇒ 改减，并补上漏掉的净敞口套期收益 IS-014
- 「其中」项取了父项全额（利息费用 / 利息收入 = 整个财务费用、终止确认收益 = 整个投资收益）、每股收益取科目、
  其他综合收益取不存在的 3102 ⇒ 改手工输入行
- 国企布局下半段（IS-040~IS-073）利润总额 / 净利润 / 综合收益总额为空或取错 ⇒ 引用上半段同名合计
- 上市 IS-050 综合收益总额 = 所得税 ⇒ ROW('IS-031')；现金流附表 CFSS-002 净利润取了营业利润 ⇒ ROW('IS-024')；
  国企单体权益变动表 EQ-006 综合收益总额取了利息费用 ⇒ ROW('IS-031')

每条带「期望旧值」：库里当前全局定义不是这个值（已被人改过或已修过）就跳过并列出，不覆盖。
发布后跟随全局的项目报表行标过期，报表页重算后生效；有本项目改动的进「待确认」。

用法（仓库根，后端须已启动；账号 admin，可用 GT_E2E_USER / GT_E2E_PASSWORD 覆盖）::

    .venv\\Scripts\\python.exe backend/scripts/fix/publish_income_statement_formula_fix.py           # 预览
    .venv\\Scripts\\python.exe backend/scripts/fix/publish_income_statement_formula_fix.py --apply   # 发布
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.error
import urllib.request

STDS = ("soe_standalone", "soe_consolidated", "listed_standalone", "listed_consolidated")
SOE = ("soe_standalone", "soe_consolidated")
LISTED = ("listed_standalone", "listed_consolidated")

_HEAD = ("ROW('IS-001') - ROW('IS-002') - ROW('IS-003') - ROW('IS-004') - ROW('IS-005') - ROW('IS-006') - ROW('IS-007') "
         "+ ROW('IS-010') + ROW('IS-011') ")
OLD_OP = _HEAD + "+ ROW('IS-015') + ROW('IS-016') + ROW('IS-017') + ROW('IS-018')"
NEW_OP = _HEAD + "+ ROW('IS-014') + ROW('IS-015') - ROW('IS-016') - ROW('IS-017') + ROW('IS-018')"
INPUT = None  # 改为手工输入行

#: (报表类型, 行次, 适用准则, 期望旧公式, 新公式, 理由)
PLAN: list[tuple[str, str, tuple[str, ...], str | None, str | None, str]] = [
    ("income_statement", "IS-002", STDS, "SUM_TB('6401~6499','本期发生额')",
     "SUM_TB('6401~6402','本期发生额') + SUM_TB('6404~6499','本期发生额')", "营业成本不含 6403 税金及附加"),
    ("income_statement", "IS-019", STDS, OLD_OP, NEW_OP, "减值损失为正数应减；补净敞口套期收益"),
    ("income_statement", "IS-008", STDS, "TB('6603','本期发生额')", INPUT, "其中项不取整个财务费用"),
    ("income_statement", "IS-009", STDS, "TB('6603','本期发生额')", INPUT, "利息收入不是财务费用"),
    ("income_statement", "IS-013", STDS, "TB('6111','本期发生额')", INPUT, "其中项不取整个投资收益"),
    ("income_statement", "IS-026", SOE, "TB('6603','本期发生额')", INPUT, "其中项不取整个财务费用"),
    ("income_statement", "IS-027", SOE, "TB('6603','本期发生额')", INPUT, "利息收入不是财务费用"),
    ("income_statement", "IS-033", SOE, "TB('6111','本期发生额')", INPUT, "其中项不取整个投资收益"),
    ("income_statement", "IS-040", SOE, None, "ROW('IS-019')", "营业利润取上半段"),
    ("income_statement", "IS-044", SOE, "SUM_ROW('IS-041','IS-043')", "ROW('IS-022')", "利润总额取上半段"),
    ("income_statement", "IS-046", SOE, None, "ROW('IS-024')", "净利润取上半段"),
    ("income_statement", "IS-048", SOE, None, "ROW('IS-046')", "归属于母公司所有者的净利润"),
    ("income_statement", "IS-051", SOE, None, "ROW('IS-046') - ROW('IS-052')", "持续经营净利润"),
    ("income_statement", "IS-053", SOE, "TB('3102','本期发生额')", "ROW('IS-030')", "其他综合收益取上半段"),
    ("income_statement", "IS-073", SOE, "TB('6801','本期发生额')", "ROW('IS-031')", "综合收益总额取上半段"),
    ("income_statement", "IS-077", SOE, "TB('6901','本期发生额')", INPUT, "每股收益不是科目取数"),
    ("income_statement", "IS-078", SOE, "TB('6902','本期发生额')", INPUT, "每股收益不是科目取数"),
    ("income_statement", "IS-030", STDS, "TB('3102','本期发生额')", INPUT, "其他综合收益改手工（3102 不存在）"),
    ("income_statement", "IS-050", LISTED, "TB('6801','本期发生额')", "ROW('IS-031')", "综合收益总额取上半段"),
    ("cash_flow_supplement", "CFSS-002", ("soe_consolidated",) + LISTED, "ROW('IS-019')", "ROW('IS-024')",
     "净利润不是营业利润"),
    ("equity_statement", "EQ-006", ("soe_standalone",), "ROW('IS-026')", "ROW('IS-031')", "综合收益总额不是利息费用"),
]
NOTE = "利润表公式修正：营业成本不含税金及附加、减值损失按减项、利润链与跨表引用对齐"


def changes_for(std: str) -> list[tuple[str, str, str | None, str | None, str]]:
    return [(rt, code, old, new, why) for rt, code, stds, old, new, why in PLAN if std in stds]


class Api:
    def __init__(self, base: str) -> None:
        self.base, self.token = base.rstrip("/"), ""

    def call(self, method: str, path: str, body: object = None) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.token:
            headers["Authorization"] = "Bearer " + self.token
        req = urllib.request.Request(self.base + path, method=method, headers=headers,
                                     data=json.dumps(body).encode() if body is not None else None)
        try:
            with urllib.request.urlopen(req, timeout=600) as resp:
                return json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            return {"http": exc.code, "body": exc.read().decode("utf-8", "replace")[:2000]}


def build_changes(slots: dict[str, dict], std: str) -> tuple[list[dict], list[str]]:
    changes, skipped = [], []
    for rt, code, old, new, why in changes_for(std):
        key = f"{rt}:{code}"
        slot = slots.get(key)
        if slot is None:
            skipped.append(f"{key}：无此行")
            continue
        definition = dict(slot.get("definition") or {})
        if (definition.get("formula") or None) != old:
            skipped.append(f"{key}：当前 {definition.get('formula')!r} 不是期望旧值，跳过")
            continue
        definition["formula"] = new
        if new is None:
            definition["formula_source"], definition["formula_category"] = "input", None
        else:
            definition["formula_category"] = definition.get("formula_category") or "auto_calc"
        definition["formula_description"] = why
        changes.append({"slot_key": key, "definition": definition, "expected_version": slot["version"],
                        "label": slot.get("label") or ""})
    return changes, skipped


def main() -> int:
    ap = argparse.ArgumentParser(description="利润表全局公式修正（默认只预览）")
    ap.add_argument("--apply", action="store_true", help="发布（不带只预览）")
    ap.add_argument("--base", default=os.environ.get("GT_E2E_BASE", "http://127.0.0.1:9980"))
    args = ap.parse_args()
    api = Api(args.base)
    login = api.call("POST", "/api/auth/login", {"username": os.environ.get("GT_E2E_USER", "admin"),
                                                 "password": os.environ.get("GT_E2E_PASSWORD", "admin123")})
    if "data" not in login:
        print("登录失败", login)
        return 1
    api.token = login["data"]["access_token"]
    failed = False
    for std in STDS:
        got = api.call("GET", f"/api/formula-settings/report/global?scope={std}")
        if "data" not in got:
            print(f"[{std}] 取全局定义失败", got)
            failed = True
            continue
        slots = {s["slot_key"]: s for s in got["data"]["slots"]}
        changes, skipped = build_changes(slots, std)
        print(f"\n[{std}] 待改 {len(changes)} 行，跳过 {len(skipped)} 行")
        for c in changes:
            print(f"  · {c['slot_key']} → {c['definition']['formula'] or '（手工输入）'}")
        for s in skipped:
            print(f"  - {s}")
        if not changes:
            continue
        preview = api.call("POST", "/api/formula-settings/report/global/preview", {"scope": std, "changes": changes})
        if "data" not in preview:
            print("  预览失败", preview)
            failed = True
            continue
        if not args.apply:
            continue
        result = api.call("POST", "/api/formula-settings/report/global/publish",
                          {"scope": std, "changes": changes, "note": NOTE})
        if "data" not in result:
            print("  发布失败", result)
            failed = True
            continue
        print("  已发布：", json.dumps(result["data"].get("summary", {}).get("counts"), ensure_ascii=False))
    if not args.apply:
        print("\n只预览，未写入；确认后加 --apply 发布")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
