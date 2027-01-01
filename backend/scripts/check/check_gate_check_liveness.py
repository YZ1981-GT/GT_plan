# -*- coding: utf-8 -*-
"""一致性门禁勾稽的「活性」巡检 —— 查出在真实项目里从未产出过的勾稽。

spec: e1-value-coverage-and-crosscheck（附带产物）

═══ 为什么要这个脚本 ═══
平台已有「恒 0 门禁 = 没门禁」的教训记录（G/H/I/L/N 各批 blocking 白名单真库演练），
但那是**人工逐批演练**，演练完就散了，**没有常设机制**能发现「某条勾稽在全部真实项目从未产出」。

2026-12-22 实证了这个盲区的代价：``e1_extra_checks._adjudication_total_ending`` 要求
``E1-digital-opening-unaudited`` / ``E1-digital-total-unaudited`` 非空才出值，而真库 8 个有
E1 底稿的项目**全都没有**这两个键（企业无数字货币业务是常态）⇒ ``e1.tb_diff`` 在 8/8 项目
恒 ``not_executed``，连带 E1 四条勾稽零产出；而 ``e1.tb_diff`` 正在
``consistency_gate/_e1_cycle_checks.E1_CYCLE_BLOCKING_CHECK_IDS`` 里。
这个缺陷是盘点 REALTIME 时**偶然**读代码发现的，现有守卫一条都查不出来。

═══ 判据（走生产路径，不自己拼输入）═══
🔴 **教训**：本脚本第一版直接调 ``check_producer(entries, None)``，``tb_rows`` 传 None
⇒ 全部 ``tb_diff`` 族勾稽都「不产出」，差点误报 21 条恒死。实际 ``tb_rows`` 由各循环的
``_load_tb_rows``（``load_tb_audited`` + ``code_note_rows``）加载。
所以本脚本改走**生产路径**：逐项目调各循环的 ``build_*_cycle_check(db, project_id, year, code, entries)``，
与门禁 ``_impl`` 调的是同一个函数，输入（entries / tb_rows）全由它自己装配。

* ``--check``：blocking 白名单里的勾稽在**底稿编制过**（有公式推送锚点以外的数据）的项目全部不产出 ⇒ exit 2。
  白名单外的只报告不拦（有意留 warning 的表内核对可能确实缺数据）。
  底稿只有推送写的试算表数（没人编制）的项目单列，不算判据缺陷（2026-12-22 第四版判据）。
* 真库连不上 ⇒ exit 3（``db_unavailable``），**不假装通过**。
* 「这个项目没有该底稿 / 已裁剪 / 未编制」不计入分母（结构性不可用 ≠ 判据写死）。
* D1 / D4 的门禁取数入口是 ``load_d*_gate_inputs``，其余循环是 ``_load_entries``（见 ``_BUILDERS``）。

🔴 本脚本**只读**，不写任何表。

用法（统一入口 ``python scripts/run.py check-gate-liveness [参数]``；判定逻辑 :func:`classify` 与登记表的
离线守卫是 ``backend/tests/test_gate_check_liveness_classify.py``，不连库、随 CI 跑）：
  报告：      python backend/scripts/check/check_gate_check_liveness.py
  只看白名单： python backend/scripts/check/check_gate_check_liveness.py --blocking-only
  门禁：      python backend/scripts/check/check_gate_check_liveness.py --check
  限定科目：   python backend/scripts/check/check_gate_check_liveness.py --subject E1
"""
from __future__ import annotations

import argparse
import asyncio
import sys
from collections import defaultdict
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[2]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

EXIT_OK, EXIT_DEAD_BLOCKING, EXIT_DB_UNAVAILABLE = 0, 2, 3
_GATE = "app.services.consistency_gate"

#: 各循环 blocking 白名单的来源（门禁按这些集合把「不通过」升格为 blocking）
_BLOCKING_SOURCES: tuple[tuple[str, str], ...] = (
    (f"{_GATE}._d1_checks", "D1_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._d4_checks", "D4_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._d_cycle_checks", "D_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._e1_cycle_checks", "E1_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._f_cycle_checks", "F_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._g_checks", "G_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._h_checks", "H_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._i_checks", "I_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._jk_checks", "JK_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._l_checks", "L_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._m_checks", "M_CYCLE_BLOCKING_CHECK_IDS"),
    (f"{_GATE}._n_checks", "N_CYCLE_BLOCKING_CHECK_IDS"),
)

#: 科目码前缀 → (模块, build 函数, 取 entries 的函数)。顺序即匹配优先级（精确码优先于前缀）。
#: 🔴 D1/D4 的门禁取数入口是 ``load_d*_gate_inputs``（与 ``_impl`` 调的同一个），其余循环是 ``_load_entries``；
#: 原先一律按 ``_load_entries`` 取 ⇒ D1/D4 的 6 条 blocking 勾稽一直「巡检未覆盖」。
_BUILDERS: tuple[tuple[tuple[str, ...], str, str, str], ...] = (
    (("D1",), f"{_GATE}._d1_checks", "build_d1_check", "load_d1_gate_inputs"),
    (("D4",), f"{_GATE}._d4_checks", "build_d4_check", "load_d4_gate_inputs"),
    (("D2", "D3", "D5", "D6", "D7"), f"{_GATE}._d_cycle_checks", "build_d_cycle_check", "_load_entries"),
    (("E1",), f"{_GATE}._e1_cycle_checks", "build_e1_cycle_check", "_load_entries"),
    (("F",), f"{_GATE}._f_cycle_checks", "build_f_cycle_check", "_load_entries"),
    (("G",), f"{_GATE}._g_checks", "build_g_cycle_check", "_load_entries"),
    (("H",), f"{_GATE}._h_checks", "build_h_cycle_check", "_load_entries"),
    (("I",), f"{_GATE}._i_checks", "build_i_cycle_check", "_load_entries"),
    (("J", "K"), f"{_GATE}._jk_checks", "build_jk_cycle_check", "_load_entries"),
    (("L",), f"{_GATE}._l_checks", "build_l_cycle_check", "_load_entries"),
    (("M",), f"{_GATE}._m_checks", "build_m_cycle_check", "_load_entries"),
    (("N",), f"{_GATE}._n_checks", "build_n_cycle_check", "_load_entries"),
)

#: P0 勾稽的最小权威输入。只影响巡检分类，不参与生产门禁计算。
_CHECK_INPUTS: dict[str, dict[str, tuple[str, ...]]] = {
    "f3.tb_diff": {"entry_any": ("F3-1-adj-rows",), "tb_codes": ("2201",)},
    "f5.tb_diff": {"entry_any": ("F5-1-adj-main-rows", "F5-1-adj-other-rows"), "tb_codes": ("6401", "6402")},
    "g1.tb_diff": {"entry_any": ("G1-1-rows",), "tb_codes": ("1101",)},
    "i2.tb_diff": {"entry_any": ("I2-1-rows",), "tb_codes": ("1704",)},
    "i4.tb_diff": {"entry_any": ("I4-adj-rows",), "tb_codes": ("1801",)},
    "i6.tb_diff": {"entry_any": ("I6-1-rows", "I6-adj-rows", "I6-adj-audited-total"), "tb_codes": ("6604",)},
    "n4.detail_cross_validation": {
        "entry_all": ("N4-1-rows",),
        "entry_any": ("N4-2-detail-rows", "N4-2-subtotal"),
    },
}


def blocking_ids() -> set[str]:
    """汇总各循环门禁的 blocking 白名单；模块/常量读不到（改过名）⇒ 提示但不静默跳过。"""
    import importlib

    out: set[str] = set()
    for module_name, const in _BLOCKING_SOURCES:
        try:
            module = importlib.import_module(module_name)
        except Exception as exc:  # noqa: BLE001
            print(f"  ! 读不到 {module_name}: {type(exc).__name__}", file=sys.stderr)
            continue
        value = getattr(module, const, None)
        if value is None:
            print(f"  ! {module_name} 没有 {const}（常量改名了？这一循环会漏巡）", file=sys.stderr)
            continue
        out |= set(value)
    return out


def _builder_for(code: str):
    """科目码 → ``(build 函数, 取 entries 的函数)``；没有对应循环 ⇒ ``(None, None)``。

    🔴 两个都要取：``build_*`` 自己不读 entries（门禁 ``_impl`` 先取 entries 判
    「没底稿 / 已裁剪 / 未编制」三态再调 build）。各循环的函数签名不统一
    （D 系 build 少一个 ``code`` 形参，D1/D4 取数要 ``year`` 不要 ``code``），调用处按 ``inspect.signature`` 适配。
    """
    import importlib

    for prefixes, module_name, func, loader in _BUILDERS:
        if code in prefixes or any(len(p) == 1 and code.startswith(p) for p in prefixes):
            try:
                module = importlib.import_module(module_name)
            except Exception as exc:  # noqa: BLE001
                print(f"  ! {module_name} 读不到: {type(exc).__name__}", file=sys.stderr)
                return None, None
            return getattr(module, func, None), getattr(module, loader, None)
    return None, None


def _kwargs_for(func, db, project_id, year: int, code: str, entries=None) -> dict:
    """按函数的真实形参名组装参数（不硬猜参数个数）。"""
    import inspect

    values = {"db": db, "session": db, "project_id": project_id, "year": year, "code": code, "entries": entries}
    return {name: values[name] for name in inspect.signature(func).parameters if name in values}


async def _call_loader(loader, db, project_id, year: int, code: str):
    """按取数函数的真实签名调用，返回 ``(entries, reason)``。"""
    return await loader(**_kwargs_for(loader, db, project_id, year, code))


async def _call_builder(builder, db, project_id, year: int, code: str, entries):
    """按 ``build_*`` 的真实签名调用（D 系少 ``code`` 形参）。"""
    return await builder(**_kwargs_for(builder, db, project_id, year, code, entries))


async def _call_tb_loader(builder, db, project_id, year: int, code: str):
    """调用 builder 同模块的生产 TB loader；没有该 loader 的循环返回 None。"""
    import importlib

    loader = getattr(importlib.import_module(builder.__module__), "_load_tb_rows", None)
    return await loader(**_kwargs_for(loader, db, project_id, year, code)) if callable(loader) else None


def _has_value(entries, key: str) -> bool:
    value = entries.get(key)
    text = str(value if value is not None else "").strip()
    return text not in {"", "[]", "{}", "null"}


def _inputs_ready(check_id: str, entries, tb_rows) -> tuple[bool, str]:
    """逐 check 判断权威输入是否齐备；未登记的检查交回科目级旧判据。"""
    spec = _CHECK_INPUTS.get(check_id)
    if spec is None:
        return False, ""
    missing: list[str] = []
    all_keys = spec.get("entry_all", ())
    missing.extend(key for key in all_keys if not _has_value(entries, key))
    any_keys = spec.get("entry_any", ())
    if any_keys and not any(_has_value(entries, key) for key in any_keys):
        missing.append("任一:" + "/".join(any_keys))
    for code in spec.get("tb_codes", ()):
        found = any(
            str(row.get("key") or "").rpartition("-note-")[2] == code
            and row.get("ending_resolved")
            for row in (tb_rows or [])
        )
        if not found:
            missing.append("TB:" + code)
    return not missing, "、".join(missing)


def has_authored_data(entries, owned_keys) -> bool:
    """底稿里有没有公式推送独占键以外的非空条目（只有推送锚点 = 没人编制过）。

    推送独占键由 ``formula_push.owned_keys.owned_item_ids`` 按推送规则清单算出（单一来源）。
    🔴 「推送以外」不等于「审计师手填」：一键刷新的明细种子（如 ``F1-det-rows``）也算，它是真数据。
    """
    return any(key not in owned_keys and str(value if value is not None else "").strip()
               for key, value in entries.items())


def _declared_ids(code: str, producer_path: str) -> list[str]:
    """该科目声明了哪些 check_id（从未产出的也要露面）。

    🔴 F/G/I/JK/L/M/N 的产出方是多科目共享模块（如 ``l_extra_checks`` 管 L1~L8），
    其 ``EXTRA_CHECK_IDS`` 是全模块并集 ⇒ 按 id 的科目前缀过滤回本科目，
    否则会把兄弟科目的 id 记到自己名下。
    """
    import importlib

    module_path = producer_path.split(":")[0]
    try:
        module = importlib.import_module(module_path)
    except Exception:  # noqa: BLE001
        return []
    prefix = f"{code.lower()}."
    ids = getattr(module, "EXTRA_CHECK_IDS", None)
    if ids is None:
        # D1（d1_disclosure_extract）/ D3（d3_aging_tb_check）没有 EXTRA_CHECK_IDS，只有 ``CHECK_*`` 常量；
        # 原先这里返回空 ⇒ 它们的勾稽要产出过才出现在报告里，恒不产出时直接消失、--check 也不报
        ids = sorted({v for name, v in vars(module).items() if name.startswith("CHECK_") and isinstance(v, str)})
    return [cid for cid in ids if str(cid).lower().startswith(prefix)]


STATE_LABELS = {
    "uncovered": "巡检未覆盖（门禁入口形态不同）",
    "push_only": "底稿只有公式推送写的试算表数（没人编制）",
    "never_ran": "全部项目无底稿 / 未编制",
}


def classify(produced, *, owner, blocking, skipped, ran, authored, prepared) -> dict:
    """按巡检计数给每条勾稽定类（纯函数，不连库；``tests/test_gate_check_liveness_classify.py`` 离线守卫）。

    🔴 判据必须区分两种 0：
      ① 门禁真跑起来了（该科目至少一个项目有底稿且产出过别的条目）但这一条从不产出 ⇒ **判据缺陷**
      ② 门禁在所有项目都没跑起来（底稿未编制 / 已裁剪）⇒ 结构性不可用，**不是缺陷**
    第一版没分这两种，把 20 条「底稿没编制」误报成恒死勾稽。
    🔴 「跑起来」用 ran（拿到 entries）判，不用「有产出」判：F1/I1 实测 entries 有 2~5 个键
    但 build_* 返回 0 个 CheckItem —— 第二版用「有产出」判，把这种「跑了但零产出」误标成「没跑起来」。
    🔴 v4（2026-12-22）：「跑起来」还要再分一层。公式推送会把试算表数写进底稿的检查表
    （``{code}-1-tb-amount`` 等推送独占键），于是没人打开过的底稿也「有响应」、门禁照样跑起来。
    只在「有推送锚点以外数据」的项目里都不产出才报恒死；P0 勾稽（``_CHECK_INPUTS``）按权威输入是否齐判。

    返回 ``rows``（按「未产出优先、id」排序）、``ready_count``、``state``（每条勾稽的类别：
    produced / uncovered / inputs_missing / dead / push_only / never_ran）与四个 blocking 清单。
    """
    def ready_count(check_id: str) -> int:
        code = owner.get(check_id, "")
        return prepared.get(check_id, 0) if check_id in _CHECK_INPUTS else authored.get(code, 0)

    rows = sorted(produced.items(), key=lambda kv: (kv[1] > 0, kv[0]))
    state: dict[str, str] = {}
    for check_id, n in rows:
        code = owner.get(check_id, "?")
        if n > 0:
            state[check_id] = "produced"
        elif code in skipped:
            state[check_id] = "uncovered"
        elif check_id in _CHECK_INPUTS and ready_count(check_id) == 0:
            state[check_id] = "inputs_missing"
        elif authored.get(code, 0) > 0:
            state[check_id] = "dead"
        elif ran.get(code, 0) > 0:
            state[check_id] = "push_only"
        else:
            state[check_id] = "never_ran"
    dead_blocking = [cid for cid, n in rows if n == 0 and cid in blocking and ready_count(cid) > 0]
    missing_required = [cid for cid, n in rows
                        if n == 0 and cid in blocking and cid in _CHECK_INPUTS
                        and authored.get(owner.get(cid, ""), 0) > 0 and ready_count(cid) == 0]
    push_only = [cid for cid, n in rows
                 if n == 0 and cid in blocking and ran.get(owner.get(cid, ""), 0) > 0
                 and authored.get(owner.get(cid, ""), 0) == 0]
    never_ran = [cid for cid, n in rows
                 if n == 0 and cid in blocking and ran.get(owner.get(cid, ""), 0) == 0
                 and owner.get(cid, "") not in skipped]
    return {"rows": rows, "ready_count": ready_count, "state": state, "dead_blocking": dead_blocking,
            "missing_required": missing_required, "push_only": push_only, "never_ran": never_ran}


async def _run(args) -> int:
    import sqlalchemy as sa

    from app.core.database import async_session
    from app.services.formula_hub import formula_subjects as fs

    subjects = {code: subject for code, subject in fs.SUBJECTS.items()
                if getattr(subject, "check_producer", None)
                and (not args.subject or code in args.subject)}
    if not subjects:
        print("没有匹配的科目（--subject 写错了？）")
        return EXIT_OK

    from app.services.formula_push.owned_keys import owned_item_ids

    blocking = blocking_ids()
    produced: dict[str, int] = defaultdict(int)
    owner: dict[str, str] = {}
    #: 该科目**门禁真跑起来**的项目数（``_load_entries`` 拿到 entries）
    ran: dict[str, int] = defaultdict(int)
    #: 其中**有推送锚点以外数据**的项目数（底稿里只有公式推送写的试算表数 = 没人编制过）
    authored: dict[str, int] = defaultdict(int)
    authored_projects: dict[str, list[str]] = defaultdict(list)
    #: P0 逐 check 的权威输入已齐项目数，以及缺失输入摘要
    prepared: dict[str, int] = defaultdict(int)
    missing_inputs: dict[str, set[str]] = defaultdict(set)
    #: 该科目**至少产出一个条目**的项目数（跑起来 ≠ 有产出，F1/I1 实测跑起来但 0 条目）
    hosts: dict[str, int] = defaultdict(int)
    skipped: dict[str, int] = defaultdict(int)
    errors: list[str] = []

    try:
        async with async_session() as db:
            projects = (await db.execute(sa.text(
                "SELECT id, name, EXTRACT(YEAR FROM audit_period_end)::int AS year FROM projects "
                "WHERE NOT coalesce(is_deleted, false) ORDER BY name"
            ))).all()
    except Exception as exc:  # noqa: BLE001
        print(f"真库不可达: {type(exc).__name__}: {exc}", file=sys.stderr)
        return EXIT_DB_UNAVAILABLE

    print(f"门禁勾稽活性巡检（只读，走生产路径 build_*_cycle_check）"
          f"—— 科目 {len(subjects)} 个 / 项目 {len(projects)} 个 / blocking 白名单 {len(blocking)} 条")

    for code, subject in sorted(subjects.items()):
        declared_ids = _declared_ids(code, str(subject.check_producer))
        for cid in declared_ids:
            owner.setdefault(cid, code)
            produced.setdefault(cid, 0)
        builder, load_entries = _builder_for(code)
        if builder is None or load_entries is None:
            skipped[code] += 1
            continue
        owned = owned_item_ids(code)
        for project in projects:
            year = project.year or 2025
            try:
                async with async_session() as db:
                    entries, reason = await _call_loader(load_entries, db, project.id, year, code)
                    if entries is None:
                        continue  # 没底稿 / 已裁剪 / 未编制 ⇒ 结构性不可用，不计入分母
                    ran[code] += 1
                    if has_authored_data(entries, owned):
                        authored[code] += 1
                        authored_projects[code].append(str(project.name))
                    tb_rows = await _call_tb_loader(builder, db, project.id, year, code)
                    for cid in declared_ids:
                        ready, missing = _inputs_ready(cid, entries, tb_rows)
                        if cid in _CHECK_INPUTS:
                            if ready:
                                prepared[cid] += 1
                            elif missing:
                                missing_inputs[cid].add(missing)
                    items = await _call_builder(builder, db, project.id, year, code, entries)
            except Exception as exc:  # noqa: BLE001 —— 一个科目/项目炸了不影响其余巡检
                errors.append(f"{code}/{project.name[:16]}: {type(exc).__name__}: {exc}"[:160])
                continue
            got = False
            for item in items or []:
                status = str(getattr(item, "status", "") or "")
                if status in ("not_applicable", "not_executed"):
                    continue
                got = True
                # CheckItem 的字段是 check_name（形如「E1 货币资金勾稽:e1.tb_diff」），不是 name
                check_name = str(getattr(item, "check_name", "") or "")
                cid = check_name.split(":")[-1].strip() if ":" in check_name else check_name
                if cid:
                    produced[cid] += 1
                    owner.setdefault(cid, code)
            if got:
                hosts[code] += 1

    result = classify(produced, owner=owner, blocking=blocking, skipped=set(skipped), ran=ran,
                      authored=authored, prepared=prepared)
    rows, ready_count = result["rows"], result["ready_count"]
    dead_blocking, missing_required = result["dead_blocking"], result["missing_required"]
    push_only, never_ran = result["push_only"], result["never_ran"]

    print(f"\n{'勾稽 id':<42}{'科目':<6}{'产出':>5}{'门禁跑起来':>11}{'编制过':>8}{'输入已齐':>9}{'有产出':>8}  状态")
    for check_id, n in rows:
        code = owner.get(check_id, "?")
        if args.blocking_only and check_id not in blocking:
            continue
        kind = result["state"][check_id]
        mark = "blocking" if check_id in blocking else "warning"
        if kind == "inputs_missing":
            detail = "；".join(sorted(missing_inputs.get(check_id, ())))
            state = f"具体输入未准备好{f'（缺 {detail}）' if detail else ''}"
        elif kind == "dead":
            state = f"输入已齐但从不产出 <<< {mark}"
        else:
            state = STATE_LABELS.get(kind, mark)
        print(f"{check_id:<42}{code:<6}{n:>5}{ran.get(code, 0):>11}{authored.get(code, 0):>8}"
              f"{ready_count(check_id):>9}{hosts.get(code, 0):>8}  {state}")

    if skipped:
        print(f"\n门禁入口形态与本巡检不兼容、未覆盖的科目 {len(skipped)} 个："
              f"{', '.join(sorted(skipped))}（其 ``build_*`` 或 ``_load_entries`` 签名不同，"
              f"需要时按该模块实际入口补进 _BUILDERS —— 这是巡检覆盖缺口，不代表这些科目没问题）")
    if never_ran:
        print(f"\n白名单里有 {len(never_ran)} 条所属科目的门禁在全部项目都没跑起来"
              f"（底稿未编制 / 已裁剪）⇒ 结构性不可用，不算判据缺陷，但也意味着这些门禁目前零保护：")
        print("  " + ", ".join(never_ran))
    if push_only:
        print(f"\n白名单里有 {len(push_only)} 条所属科目的底稿在全部项目都只有公式推送写的试算表数"
              f"（审计师没编制，审定那一侧没有数）⇒ 不算判据缺陷，门禁对它们给「未执行」：")
        print("  " + ", ".join(push_only))
    if errors:
        print(f"\n巡检异常 {len(errors)} 条（前 10）：")
        for line in errors[:10]:
            print(f"  {line}")
    if missing_required:
        print(f"\n有 {len(missing_required)} 条 blocking 所属科目虽有其他人工数据，但本检查权威输入未齐；"
              "它们应保持『未执行』，不属于 producer 恒死：")
        for check_id in missing_required:
            detail = "；".join(sorted(missing_inputs.get(check_id, ()))) or "输入未准备好"
            print(f"  {check_id}（{owner.get(check_id, '?')}）—— {detail}")

    if dead_blocking:
        print(f"\n[!] blocking 白名单里有 {len(dead_blocking)} 条勾稽在权威输入已齐的项目里从未产出"
              f"（恒不产出的门禁等于没门禁）：")
        for check_id in dead_blocking:
            code = owner.get(check_id, "")
            names = "、".join(n[:14] for n in authored_projects.get(code, [])[:5])
            print(f"  {check_id}（{code}）—— 编制过的项目：{names}")
        print("  处置：查产出方的「宁缺勿造」判据是不是定得过严（E1 先例：要求企业无该业务的键非空），"
              "或该条确实无数据支撑 ⇒ 从白名单移出并在模块 docstring 写明。")
        if args.check:
            return EXIT_DEAD_BLOCKING
    else:
        print("\n不存在『权威输入已齐但恒不产出』的 blocking 勾稽。")
    return EXIT_OK


def main() -> int:
    parser = argparse.ArgumentParser(description="一致性门禁勾稽活性巡检（只读）")
    parser.add_argument("--check", action="store_true", help="白名单勾稽全不产出 ⇒ exit 2")
    parser.add_argument("--blocking-only", action="store_true", help="只报告 blocking 白名单里的勾稽")
    parser.add_argument("--subject", action="append", default=[], help="限定科目（可重复）")
    return asyncio.run(_run(parser.parse_args()))


if __name__ == "__main__":
    sys.exit(main())
