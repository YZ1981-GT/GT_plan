# -*- coding: utf-8 -*-
"""Task 73 守卫（续）：RG-15/16/17 跑在真实 manifest 上，闭合门消费 profile 漂移。

从 `test_task73_entry_profile_manifest.py` 拆出（行数门）。判据分四层的说明见该文件的
模块文档；共用常量与独立推导在 `_test_task73_manifest_support.py`。

spec: `workpaper-html-onlyoffice-bidirectional-writeback-closure` Task 73；
`workpaper-sync-manifest-guard-closure`（2026-12-31 按待裁决模型改判据）。
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.workpaper_sync._test_task73_manifest_support import (  # noqa: E402
    EP,
    F,
    RG,
    _BACKEND,
    _MANIFEST_PATH,
    _CLOSURE_PATH,
    _load,
    _observer,
    _is_supplemental,
    _independent_adjudicated,
    _pending_ids,
    _assert_supplemental_entries_stay_pending,
    _mtime_coupled_observer,
    _layered_drift,
    _synthetic_profile,
)


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def closure_gate() -> ModuleType:
    return _load(_CLOSURE_PATH, "task73_closure_gate")


# ═══════════════════════════════════════════════════════════════════════════
# 5. RG-15/16/17 真的跑在真实 manifest 上，且能红能绿
# ═══════════════════════════════════════════════════════════════════════════


class TestCrossRulesRunAgainstTheRealManifest:
    def test_report_has_no_missing_profile_and_real_drift(
        self, manifest: dict[str, Any]
    ) -> None:
        """`report.profile_drift` 必须逐条等于**独立重算**的 RG-15/16/17 分层并集。

        🔴 本判据换过形状。原写法是
        `len(report.profile_drift) == len(_independent_reachable(manifest))`（142 条全红）
        —— 那个等式只在「RG-17 对每条 entry 都红」时成立，等于**把一个生产缺陷钉成了期望
        值**：Task 21 接线（doc_key 去 mtime + 逐用户 participant lease）之后它立刻变红，
        而变红的原因是缺陷被修好了。判据不能要求生产保持破损。

        现在期望值是**推导**出来的：`_layered_drift` 逐 entry 按 RG-15 → RG-16 → RG-17 的
        短路顺序取首个失败层，再与报告逐条（含原因消息逐字）比对。于是

        * 某一层从 `build_report` 里消失 / 多出一层 / 规则先后顺序变了 ⇒ 打红；
        * 某一层在真实数据上被修到清零（RG-17 今天就是 0 条）⇒ **不**打红。

        非空性不靠「有多少条红」，靠「评估了多少条 entry」—— 否则下游把 RG-15/16 也修完
        之后，这条判据又会变成「要求缺陷继续存在」。
        """
        registry = RG.WorkpaperSyncAdapterRegistry(manifest=manifest)
        report = registry.build_report(facts_observer=_observer)
        assert report.missing_profile == (), "Task 73 之后不应再有缺 profile 的 entry"

        reasons, layers, evaluated = _layered_drift(manifest)
        assert evaluated == len(_independent_adjudicated(manifest))
        # 已裁决独立 entry 现扫 68 条，另 77 条待裁决（见下）；下限按现扫留余量。
        assert evaluated >= 50, (
            f"只评估了 {evaluated} 条 entry ⇒ 判据被空集掏空（vacuous truth）"
        )
        # 待裁决 entry 不做 profile ↔ 终态比对，但必须被报告如实列出，一条不漏。
        pending = _pending_ids(manifest)
        assert set(report.unadjudicated) == pending, (
            "报告的待裁决集合与清册里 capability=None 的独立 entry 不符"
        )
        assert len(report.unadjudicated) == len(pending)
        for entry in manifest["entries"]:
            if entry["entry_id"] in pending:
                assert entry["adjudication_state"] == "pending", entry["entry_id"]
        unreachable_independent = sum(
            1
            for entry in manifest["entries"]
            if entry.get("independent_entry") and entry.get("capability") == "unreachable"
        )
        assert report.independent_entry_count == (
            evaluated + len(pending) + unreachable_independent
        ), "已裁决 + 待裁决 + 不可达 ≠ 独立 entry 总数 ⇒ 有 entry 被静默跳过"

        assert len(set(report.profile_drift)) == len(report.profile_drift), (
            f"报告里有重复 entry_id（{len(report.profile_drift)} 条 / "
            f"{len(set(report.profile_drift))} 个唯一值）⇒ 下面的集合等式会把重复吞掉"
        )
        # 集合等式而非列表等式：本判据要锁的是「哪几条 entry 漂移」，不是 manifest 里
        # entry 的排列顺序。写成 `list(...) == sorted(...)` 会顺带把生成器的排序也钉住，
        # 换个排序就红 —— 那不是这条判据要防的缺陷。重复由上一条单独兜。
        assert set(report.profile_drift) == set(reasons), (
            "报告的漂移集合与独立重算的分层并集不符 —— 逐 entry 循环漏了 entry、某一层"
            f"没跑、或多跑了一层。报告 {len(report.profile_drift)} 条，重算 "
            f"{len(reasons)} 条（分层 "
            f"{ {name: len(bucket) for name, bucket in layers.items()} }）"
        )
        for entry_id, message in reasons.items():
            assert report.profile_drift_reasons[entry_id] == message, (
                f"{entry_id} 的首个漂移原因与重算不符 ⇒ 规则短路顺序变了"
            )
            assert entry_id in message, f"{entry_id} 的漂移原因没写出它自己是哪条 entry"
        assert set(report.profile_drift_reasons) == set(reasons)
        assert report.blocking_counts["profile_drift"] == len(report.profile_drift)

        # 真实数据上三层今天都是 0 条，上面的等式抓不到「某一层被摘掉」。RG-17 用合成的
        # mtime 耦合事实补回覆盖（RG-15/16 见各自用例），判据不要求真实数据仍然红。
        reachable_ids = {entry["entry_id"] for entry in _independent_adjudicated(manifest)}
        mtime_report = registry.build_report(facts_observer=_mtime_coupled_observer)
        assert set(mtime_report.profile_drift) == reachable_ids, (
            "喂进 mtime 耦合的合成 room 事实后仍有 entry 不漂移 ⇒ RG-17 没被 build_report "
            "消费（它在真实数据上是 0 条，等式判据抓不到它消失）"
        )
        assert {
            entry_id
            for entry_id, message in mtime_report.profile_drift_reasons.items()
            if "mtime" in message
        } == reachable_ids - layers["rg15"], (
            "RG-17 的 mtime 分支没有恰好落在「先过了 RG-15」的那批 entry 上 ⇒ 分层短路"
            "顺序变了"
        )

    def test_rg15_fires_on_real_entries_whose_capability_contradicts_the_room_facts(
        self, manifest: dict[str, Any]
    ) -> None:
        """capability=single_html 却真的开着 OO room ⇒ 漂移（Requirement 1.5）。

        🔴 原判据要求真实数据里还有「single_html + 开着 room」的 entry。现在已裁决 entry
        全是 bidirectional，那个前提等于要求生产保持错误裁决。改为：用**真实** profile
        （源码推导的 room_model）配反事实 capability —— 配 single_html 必红、配
        bidirectional 必绿；editability 分支用合成 profile 单独打；再把清册里一条 entry
        的 capability 改成 single_html，证明 `build_report` 真的跑了 RG-15。
        """
        with_room = [
            entry for entry in _independent_adjudicated(manifest) if entry["room_model"] != "none"
        ]
        assert len(with_room) >= 50, f"只有 {len(with_room)} 条真实样本 ⇒ 判据被空集掏空"
        for entry in with_room:
            profile = EP.extract_entry_profile(entry)
            with pytest.raises(EP.EntryProfileDriftError, match="room_model"):
                EP.assert_profile_consistent_with_capability(profile, EP.Capability.single_html)
            EP.assert_profile_consistent_with_capability(profile, EP.Capability.bidirectional)

        readonly = EP.EntryProfile(
            entry_id="synthetic/rg15-readonly",
            editability=EP.Editability.readonly,
            room_model=EP.RoomModel.shared,
            scenario_profile=EP.ScenarioProfile(
                profile_id="synthetic.rg15.readonly.v1",
                payload={"profile_id": "synthetic.rg15.readonly.v1"},
            ),
        )
        with pytest.raises(EP.EntryProfileDriftError, match="editability"):
            EP.assert_profile_consistent_with_capability(readonly, EP.Capability.bidirectional)
        EP.assert_profile_consistent_with_capability(readonly, EP.Capability.single_onlyoffice)

        target = with_room[0]["entry_id"]
        twisted = copy.deepcopy(manifest)
        for entry in twisted["entries"]:
            if entry["entry_id"] == target:
                entry["capability"] = "single_html"
        baseline_drift = set(RG.WorkpaperSyncAdapterRegistry(manifest=manifest).build_report().profile_drift)
        report = RG.WorkpaperSyncAdapterRegistry(manifest=twisted).build_report()
        assert set(report.profile_drift) == baseline_drift | {target}, (
            "把一条开着 room 的 entry 改成 single_html 后报告没多出它 ⇒ build_report 没跑 RG-15"
        )
        assert "room_model" in report.profile_drift_reasons[target]

    def test_rg16_fires_on_single_capability_hosts_but_not_on_bidirectional(
        self, manifest: dict[str, Any]
    ) -> None:
        """RG-16：**single** capability 的宿主仍暴露 mode-switch UI ⇒ drift；但 **bidirectional**
        宿主暴露切换 UI 是**合规**的（双向本就该能切换），必须**不**报 drift。

        manifest 经 reviewed overlay 演进出 4 条 bidirectional entry（d2/d4/g7/h1）后，它们同样
        `exposes_mode_switch=True`。原判据冻结了「所有暴露切换 UI 的都是 single-capability 反例」
        的旧假设、对每一个都 `raises(EntryProfileDriftError)` ⇒ 命中合规双向时 DID NOT RAISE 而红。
        改为按 capability 分情形（比原判据更强 —— 既证 RG-16 抓得住真实违规，又证它**不误伤**合规双向）：
          · single_* + exposes_mode_switch ⇒ 必抛 drift（真实反例，single_hit）
          · bidirectional + exposes_mode_switch ⇒ 必**不**抛（合规对照，bidir_hit）
        两组都必须有真实样本，否则本判据退化。

        🔴 2026-12 再改一次：已裁决 entry 现在全是 bidirectional，「single_* 真实反例」不再
        存在。single 一侧改为**真实 descriptor 配反事实 capability**（真实宿主暴露切换 UI，
        若裁决成 single_onlyoffice 就必须红）；三条 raise 分支再各用合成 descriptor 打一遍，
        判别串互不相同，并配合规对照。
        """
        bidir_hit = 0
        for entry in _independent_adjudicated(manifest):
            descriptor = F.observe_descriptor_facts(entry)
            assert descriptor is not None
            if not descriptor.exposes_mode_switch:
                continue
            capability = EP.capability_of(entry)
            profile = EP.extract_entry_profile(entry)
            if capability is not EP.Capability.bidirectional:
                # 真实 single 裁决 + 暴露切换 UI ⇒ 真实漂移，照原判据必红。
                with pytest.raises(EP.EntryProfileDriftError):
                    EP.assert_profile_consistent_with_descriptor(profile, capability, descriptor)
                continue
            bidir_hit += 1
            # 合规：双向宿主暴露切换 UI 不是 drift —— RG-16 必须放行，否则误伤真实双向。
            EP.assert_profile_consistent_with_descriptor(profile, capability, descriptor)
            # 同一份真实 descriptor 若被裁决成 single_onlyoffice ⇒ 必须红。
            with pytest.raises(EP.EntryProfileDriftError, match="descriptor mode"):
                EP.assert_profile_consistent_with_descriptor(
                    profile, EP.Capability.single_onlyoffice, descriptor
                )
        assert bidir_hit, (
            "没有 bidirectional + 暴露切换 UI 的真实 entry ⇒ 无法证明 RG-16 不误伤合规双向"
        )

        profile = _synthetic_profile(EP.RoomModel.shared)
        cases = (
            (
                EP.Capability.unreachable,
                EP.DescriptorFacts(mode=EP.DescriptorMode.single_onlyoffice, exposes_mode_switch=False),
                "capability=unreachable",
            ),
            (
                EP.Capability.single_onlyoffice,
                EP.DescriptorFacts(mode=EP.DescriptorMode.bidirectional, exposes_mode_switch=False),
                "descriptor mode=",
            ),
            (
                EP.Capability.single_onlyoffice,
                EP.DescriptorFacts(mode=EP.DescriptorMode.single_onlyoffice, exposes_mode_switch=True),
                "却暴露模式切换按钮",
            ),
        )
        messages = []
        for capability, descriptor, marker in cases:
            with pytest.raises(EP.EntryProfileDriftError, match=re.escape(marker)) as caught:
                EP.assert_profile_consistent_with_descriptor(profile, capability, descriptor)
            messages.append(str(caught.value))
        assert len(set(messages)) == len(cases), "RG-16 三条分支的消息不可区分"
        for capability, descriptor in (
            (
                EP.Capability.bidirectional,
                EP.DescriptorFacts(mode=EP.DescriptorMode.bidirectional, exposes_mode_switch=True),
            ),
            (
                EP.Capability.single_onlyoffice,
                EP.DescriptorFacts(mode=EP.DescriptorMode.single_onlyoffice, exposes_mode_switch=False),
            ),
        ):
            EP.assert_profile_consistent_with_descriptor(profile, capability, descriptor)

    def test_rg17_branches_are_alive_under_synthetic_non_conformant_facts(self) -> None:
        """RG-17 的每条分支都用**合成**的非合规 room 事实单独打一遍，消息必须可区分。

        🔴 本判据换过立论方向。原名 `test_rg17_exercises_two_distinct_branches_on_real_data`，
        断言真实 manifest **仍然**同时命中 mtime 耦合与缺 lease 两条分支 —— 那是在**要求
        生产保持破损**：Task 21 把两条都修好之后它必然红，而且除了把缺陷放回去，没有任何
        合法改法能让它绿。凡是形如「真实数据必须仍然表现出缺陷 X」的判据，都等价于
        「禁止修 X」。

        分支存活性改由合成事实证明：自己造 room 事实喂进
        `assert_profile_consistent_with_room`，每条分支必须抛出**只属于它自己**的判别串。
        这条判据与生产当前是否违规无关 —— 分支被删掉或被短路它才红。

        真实数据那一侧**不在这里重复实现**：`test_task21_room_service.py` 已有配对判据
        `test_rg17_is_clear_on_the_real_manifest`（逐 entry 跑 RG-17，`checked >= 100` 防
        vacuous truth）与 `test_rg17_still_reds_when_wiring_disappears`（把接线判据换空后
        必须红）。再抄第三份只会让「哪一份是真源」变模糊。本文件里 RG-17 与真实 manifest
        的接线由 `test_report_has_no_missing_profile_and_real_drift` 的合成 mtime 探针覆盖。
        """
        import ast

        # 控制组：合规事实必须**不**抛。没有它，下面几条 `raises` 在「函数无条件抛异常」
        # 时也会全绿。
        for room_model, room in (
            (
                EP.RoomModel.shared,
                EP.RoomFacts(
                    shared_doc_key=True, doc_key_includes_mtime=False, participant_lease=True
                ),
            ),
            (
                EP.RoomModel.exclusive,
                EP.RoomFacts(
                    shared_doc_key=False, doc_key_includes_mtime=False, participant_lease=True
                ),
            ),
            (
                EP.RoomModel.none,
                EP.RoomFacts(
                    shared_doc_key=False, doc_key_includes_mtime=False, participant_lease=False
                ),
            ),
        ):
            EP.assert_profile_consistent_with_room(_synthetic_profile(room_model), room)

        cases: tuple[tuple[str, EP.RoomModel, EP.RoomFacts, str], ...] = (
            (
                "mtime_coupled",
                EP.RoomModel.shared,
                EP.RoomFacts(
                    shared_doc_key=True, doc_key_includes_mtime=True, participant_lease=True
                ),
                "doc_key 仍包含文件 mtime",
            ),
            (
                "missing_lease",
                EP.RoomModel.shared,
                EP.RoomFacts(
                    shared_doc_key=True, doc_key_includes_mtime=False, participant_lease=False
                ),
                "要求逐用户 participant lease",
            ),
            (
                "none_but_room_exists",
                EP.RoomModel.none,
                EP.RoomFacts(
                    shared_doc_key=True, doc_key_includes_mtime=False, participant_lease=False
                ),
                "room_model=none 却存在",
            ),
            (
                "shared_without_shared_doc_key",
                EP.RoomModel.shared,
                EP.RoomFacts(
                    shared_doc_key=False, doc_key_includes_mtime=False, participant_lease=True
                ),
                "room_model=shared 要求 doc_key 与用户无关",
            ),
            (
                "exclusive_with_shared_doc_key",
                EP.RoomModel.exclusive,
                EP.RoomFacts(
                    shared_doc_key=True, doc_key_includes_mtime=False, participant_lease=True
                ),
                "room_model=exclusive 却使用共享 doc_key",
            ),
        )

        # 非空性：`cases` 被清空时下面每一条断言都会退化成 vacuous truth（空循环 +
        # `0 == 0`），本判据就成了永绿常量。下面还有一条 raise 站点数等式兜第二层。
        assert len(cases) >= 2, (
            f"只喂了 {len(cases)} 条合成事实 ⇒ 分支存活性判据被空集掏空"
        )

        messages: dict[str, str] = {}
        for name, room_model, room, marker in cases:
            profile = _synthetic_profile(room_model)
            with pytest.raises(
                EP.EntryProfileDriftError, match=re.escape(marker)
            ) as caught:
                EP.assert_profile_consistent_with_room(profile, room)
            messages[name] = str(caught.value)
            assert profile.entry_id in messages[name], (
                f"{name} 分支的消息没写出是哪条 entry ⇒ 报告里无法归因到具体入口"
            )

        # 判别串必须**独占**：`room_model=none 却存在 shared doc_key / participant lease`
        # 与「缺 lease」两条消息都含 `participant lease`，用裸子串会把两条分支混成一条，
        # 「哪条分支红了」的归因就串了（M18 那类踩坑）。
        for name, _room_model, _room, marker in cases:
            intruders = sorted(
                other for other, message in messages.items()
                if other != name and marker in message
            )
            assert not intruders, (
                f"{name} 的判别串 {marker!r} 也出现在 {intruders} 的消息里 ⇒ 分支不可区分"
            )
        assert len(set(messages.values())) == len(cases), "RG-17 分支消息不是两两不同"

        # 结构判据：新增分支必须同步补进 `cases`，否则新分支从第一天起就是没有判据的死代码。
        target = next(
            node
            for node in ast.walk(ast.parse(Path(EP.__file__).read_text(encoding="utf-8")))
            if isinstance(node, ast.FunctionDef)
            and node.name == "assert_profile_consistent_with_room"
        )
        raise_sites = [node for node in ast.walk(target) if isinstance(node, ast.Raise)]
        assert len(raise_sites) == len(cases), (
            f"`assert_profile_consistent_with_room` 有 {len(raise_sites)} 条 raise，本判据"
            f"只喂了 {len(cases)} 条合成事实 —— 逐条补齐，别放宽这个等式"
        )

    def test_drift_shrinks_to_the_rg15_layer_under_conformant_facts(
        self, manifest: dict[str, Any]
    ) -> None:
        """能红也要能绿：换一份合规实测事实，只应剩下 RG-15 那一层。

        没有这条，「142 条全红」就是个不可证伪的常量 —— 把三个 assert 换成 `raise` 也
        一样红。

        🔴 RG-15 层现在是空集（已裁决 entry 全合规），原写法的「RG-15 层非空」与
        「合规事实下漂移严格变小」都要求真实数据保持漂移。改为：严格变小的那一侧用
        `_mtime_coupled_observer`（非合规合成事实）—— 换合规事实后必须缩回 RG-15 层；
        RG-15 层非空的覆盖见 `test_rg15_fires…` 里改裁决后的报告。
        """
        def conformant(entry: dict[str, Any]) -> RG.ObservedEntryFacts:
            capability = EP.capability_of(entry)
            room_model = EP.RoomModel(entry["room_model"])
            return RG.ObservedEntryFacts(
                descriptor=EP.DescriptorFacts(
                    mode=EP.DescriptorMode(capability.value), exposes_mode_switch=False
                ),
                room=EP.RoomFacts(
                    shared_doc_key=room_model is EP.RoomModel.shared,
                    doc_key_includes_mtime=False,
                    participant_lease=room_model is not EP.RoomModel.none,
                ),
            )

        registry = RG.WorkpaperSyncAdapterRegistry(manifest=manifest)
        observed = registry.build_report(facts_observer=_observer).profile_drift
        conformant_drift = registry.build_report(facts_observer=conformant).profile_drift
        capability_only = registry.build_report().profile_drift

        # RG-15 层必须真的被 build_report 消费（不是只有测试自己在调 EP.assert_*）：
        # 两侧独立现算，逐条比对。
        expected_rg15 = set()
        evaluated = 0
        for entry in _independent_adjudicated(manifest):
            evaluated += 1
            try:
                EP.assert_profile_consistent_with_capability(
                    EP.extract_entry_profile(entry), EP.capability_of(entry)
                )
            except EP.EntryProfileDriftError:
                expected_rg15.add(entry["entry_id"])
        assert evaluated >= 50, f"只评估了 {evaluated} 条 ⇒ 判据被空集掏空"
        assert set(capability_only) == expected_rg15, (
            "build_report 没有把 RG-15 跑在真实 manifest 上"
        )
        assert set(conformant_drift) == expected_rg15
        assert set(conformant_drift) <= set(observed)
        non_conformant = registry.build_report(
            facts_observer=_mtime_coupled_observer
        ).profile_drift
        assert set(conformant_drift) < set(non_conformant), (
            "非合规事实下的漂移没有比合规事实下多 ⇒ RG-16/17 的判据与实测事实无关"
        )

    def test_descriptor_is_absent_exactly_for_unreachable_hosts(
        self, manifest: dict[str, Any]
    ) -> None:
        """不可达那一侧的分支由 `test_unreachable_host…` 用合成事实证明；这里逐条核真实数据。

        补充 entry 没有挂载点，不经观察器，单独断言它们停在待裁决。
        """
        checked = 0
        for entry in manifest["entries"]:
            if _is_supplemental(entry):
                continue
            checked += 1
            descriptor = F.observe_descriptor_facts(entry)
            reachable = entry["editability"] != "unreachable"
            assert (descriptor is not None) is reachable, entry["entry_id"]
        assert checked >= 150, f"只核对了 {checked} 条 ⇒ 判据被空集掏空"
        _assert_supplemental_entries_stay_pending(manifest)


# ═══════════════════════════════════════════════════════════════════════════
# 6. 闭合门接线（Requirement 1.8：可见且阻断）
# ═══════════════════════════════════════════════════════════════════════════


class TestClosureGateConsumesProfileDrift:
    def test_profile_drift_is_a_registered_blocking_fact(
        self,
        closure_gate: ModuleType,
        manifest: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """闭合门的漂移事实 == 带实测观察器的报告；且非空漂移真的会传到门上。

        🔴 原判据要求真实漂移非空（「闭合门看不到漂移 ⇒ 不阻断」）。真实漂移清零后它只能
        靠生产保持破损才绿。非空那一侧改为：让源码事实层报出 mtime 耦合的 room，门必须
        把每条已裁决 entry 都列成漂移 —— 门若没接观察器、或吞掉漂移，这里红。
        """
        assert "registry_profile_drift" in closure_gate.REGISTRY_ISSUE_KEYS
        facts = closure_gate.build_registry_facts(manifest)
        assert set(facts) == set(closure_gate.REGISTRY_ISSUE_KEYS)
        assert facts["registry_missing_entry_profile"] == []
        registry = RG.WorkpaperSyncAdapterRegistry(manifest=manifest)
        assert facts["registry_profile_drift"] == list(
            registry.build_report(facts_observer=_observer).profile_drift
        )

        real_room = F.observe_room_facts

        def mtime_coupled_room(entry: Any) -> EP.RoomFacts:
            room = real_room(entry)
            return EP.RoomFacts(
                shared_doc_key=room.shared_doc_key,
                doc_key_includes_mtime=True,
                participant_lease=room.participant_lease,
            )

        monkeypatch.setattr(F, "observe_room_facts", mtime_coupled_room)
        coupled = closure_gate.build_registry_facts(manifest)
        assert set(coupled["registry_profile_drift"]) == {
            entry["entry_id"] for entry in _independent_adjudicated(manifest)
        }, "源码事实层报出 mtime 耦合后，闭合门没有把漂移列出来 ⇒ 门不消费实测事实"

    def test_profile_drift_participates_in_the_blocking_total(
        self, closure_gate: ModuleType, manifest: dict[str, Any]
    ) -> None:
        baseline = json.loads(
            (_BACKEND / "data" / "workpaper_sync_legacy_baseline.json").read_text(
                encoding="utf-8"
            )
        )
        without = closure_gate.evaluate_closure(manifest, baseline)
        with_fact = closure_gate.evaluate_closure(
            manifest, baseline, {"registry_profile_drift": ["x/y"]}
        )
        assert without["registry_profile_drift"] == []
        assert with_fact["registry_profile_drift"] == ["x/y"]
        assert sum(len(v) for v in with_fact.values()) == (
            sum(len(v) for v in without.values()) + 1
        )

    def test_gate_passes_the_live_observer_not_a_stub(self) -> None:
        source = _CLOSURE_PATH.read_text(encoding="utf-8")
        body = re.sub(r"(?m)^\s*#.*$", "", source)
        assert "observe_descriptor_facts" in body and "observe_room_facts" in body
        assert "facts_observer=observer" in body, (
            "闭合门没把实测观察器传进 build_report ⇒ RG-16/17 仍是死代码"
        )

    def test_fact_collection_failure_fails_closed(self) -> None:
        body = _CLOSURE_PATH.read_text(encoding="utf-8")
        assert "cannot observe source-backed entry facts" in body
        assert "return {}" not in body
