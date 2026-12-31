# -*- coding: utf-8 -*-
"""Task 73 守卫：manifest 的 source-backed profile 三字段与 RG-15/16/17 的真实可达性。

spec: `workpaper-html-onlyoffice-bidirectional-writeback-closure` Task 73（Task 1 欠账收口）
Requirements 1.2（owner）/ 1.3 / 1.4 / 1.5 / 1.7 / 1.8 / 12.12 / 12.14
Properties 3 / 6

## 这个文件要证明什么

Task 1 要求「逐 entry 机器字段至少包含 editable / room_model / scenario_profile，并由
宿主、descriptor 与 room 事实生成」。实测欠账是：三个字段一个都不在 manifest 里，于是
`entry_profile` 的 RG-15/16/17 只能在手搓 fixture 上跑 —— 对真实数据结构性不可达
（假绿第①源）。本文件的判据分四层：

1. **字段真的在**：186 条 entry 全带三字段 + provenance，取值在封闭域内，且与 V151
   `working_paper_sync_test_run` 的 CHECK 同域。
2. **字段真的进 digest**：改任一 profile 字段，`manifest_digest` 与
   `profile_source_digest` 必须变；`source_digest` 必须不变（fail-closed 门不被削弱）。
3. **RG-15/16/17 真的跑在真实 manifest 上**，并且**能红也能绿** —— 换一份合规的实测
   事实，红的条数必须下降到只剩 RG-15 那一层（否则「全红」就成了不可证伪的常量）。
4. **反重言式**：把 overlay 的 capability 全部翻掉重跑生成器，三字段必须逐字节不变。
   这是本任务最重要的一条 —— 若 profile 从 capability 派生，RG-15/16/17 会恒真。

## 命名裁决（Task 1 散文 vs V151 列名）

Task 1 写 `editable`，`entry_profile.PROFILE_KEYS` 与 V151 列名写 `editability`。
**取 `editability`（三值封闭域）**：它同时是 DB 列名与 Python 枚举名，且比布尔多带
`readonly` / `unreachable` 两个真实状态；AC 12.12 用到的布尔 `editable` 由
`EntryProfile.editable` 单点派生。本文件断言磁盘上**只有一种拼写**。

## 文件拆分（行数门，2026-12-31）

第 5、6 节（RG-15/16/17 跑在真实 manifest 上、闭合门接线）移到
`test_task73_cross_rules_real_manifest.py`；共用常量与独立推导移到
`_test_task73_manifest_support.py`。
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
    _REPO,
    _MANIFEST_PATH,
    _OVERLAY_PATH,
    _GENERATOR_PATH,
    _V151,
    _FRONTEND_PROJECTION,
    _load,
    _is_supplemental,
    _independent_adjudicated,
    _observable_independent,
    _assert_supplemental_entries_stay_pending,
)


@pytest.fixture(scope="module")
def manifest() -> dict[str, Any]:
    return json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def overlay() -> dict[str, Any]:
    return json.loads(_OVERLAY_PATH.read_text(encoding="utf-8"))


@pytest.fixture(scope="module")
def generator() -> ModuleType:
    return _load(_GENERATOR_PATH, "task73_manifest_generator")


@pytest.fixture(scope="module")
def discovery(generator: ModuleType) -> dict[str, Any]:
    """Node AST 发现只跑一次（每次调用都会 spawn node）。"""
    return generator.discover_source()


# ═══════════════════════════════════════════════════════════════════════════
# 1. 字段真的在，且与封闭域 / V151 双向锁死
# ═══════════════════════════════════════════════════════════════════════════


class TestProfileFieldsExistOnEveryEntry:
    def test_every_entry_carries_all_three_source_backed_fields(
        self, manifest: dict[str, Any]
    ) -> None:
        entries = manifest["entries"]
        assert entries, "manifest 为空 ⇒ 下面的全量断言会被 vacuous truth 掏空"
        for entry in entries:
            missing = [key for key in EP.PROFILE_KEYS if entry.get(key) is None]
            assert not missing, f"entry {entry['entry_id']} 缺 {missing}"
            assert entry.get("profile_source"), f"entry {entry['entry_id']} 缺 profile_source"

    def test_values_stay_inside_the_closed_domains(self, manifest: dict[str, Any]) -> None:
        for entry in manifest["entries"]:
            profile = EP.extract_entry_profile(entry)  # 任一非法值都会在这里抛
            assert profile.editability in set(EP.Editability)
            assert profile.room_model in set(EP.RoomModel)
            assert profile.editable is (profile.editability is EP.Editability.editable)

    def test_domains_match_the_v151_check_constraints(self, manifest: dict[str, Any]) -> None:
        """manifest 取值 ↔ DB CHECK 双向锁死（Task 39 要把它们写进 test_run 行）。"""
        sql = _V151.read_text(encoding="utf-8")
        for column, enum in (("editability", EP.Editability), ("room_model", EP.RoomModel)):
            match = re.search(
                rf"CHECK \(\s*{column} IN \(([^)]*)\)\s*\)", sql, re.I
            )
            assert match, f"V151 未找到 {column} 的 CHECK —— 无法反向核对封闭域"
            declared = {item.strip().strip("'") for item in match.group(1).split(",")}
            assert declared == {item.value for item in enum}, (
                f"{column} 的 Python 枚举与 V151 CHECK 不同域: {declared}"
            )
            used = {entry[column] for entry in manifest["entries"]}
            assert used <= declared, f"manifest 的 {column} 越出 V151 CHECK: {used - declared}"

    def test_scenario_profile_is_a_machine_payload_not_free_text(
        self, manifest: dict[str, Any]
    ) -> None:
        by_payload: dict[str, str] = {}
        by_profile_id: dict[str, set[str]] = {}
        for entry in manifest["entries"]:
            profile = EP.extract_entry_profile(entry)
            payload = entry["scenario_profile"]
            assert isinstance(payload, dict), "scenario_profile 必须是机器对象"
            assert payload["schema_version"] == F.SCENARIO_PROFILE_SCHEMA_VERSION
            assert payload["editability"] == entry["editability"]
            assert payload["room_model"] == entry["room_model"]
            assert " " not in profile.scenario_profile.profile_id
            assert re.fullmatch(r"[a-z0-9_.\-]+", profile.scenario_profile.profile_id), (
                "profile_id 必须是稳定 key —— required scenarios 不得由自由文本决定"
            )
            digest = profile.scenario_profile.digest
            assert re.fullmatch(r"[0-9a-f]{64}", digest)
            # digest 必须是 payload 的纯函数：同 payload 同 digest、不同 payload 不同 digest。
            # 它比 profile_id 更细（还含 mount_count / readonly_binding 等宿主事实），
            # 所以一个 profile_id 可以对应多个 digest —— 宿主事实变了 evidence 就该 stale。
            canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False)
            previous = by_payload.setdefault(canonical, digest)
            assert previous == digest, "同一 payload 得到两个 digest ⇒ digest 不是纯函数"
            by_profile_id.setdefault(profile.scenario_profile.profile_id, set()).add(digest)
        inverse: dict[str, set[str]] = {}
        for profile_id, digests in by_profile_id.items():
            for digest in digests:
                inverse.setdefault(digest, set()).add(profile_id)
        collisions = {digest: ids for digest, ids in inverse.items() if len(ids) > 1}
        assert not collisions, f"不同 profile_id 撞到同一 digest: {collisions}"

    def test_only_one_spelling_is_persisted(self, manifest: dict[str, Any]) -> None:
        """命名裁决：磁盘上只留 `editability`，布尔 `editable` 只作派生属性。"""
        for entry in manifest["entries"]:
            assert "editable" not in entry, (
                f"entry {entry['entry_id']} 同时存了 `editable` —— 两种拼写会各自漂移"
            )
            assert "editable" not in entry["scenario_profile"]
        projection = _FRONTEND_PROJECTION.read_text(encoding="utf-8")
        assert "editability:" in projection and "roomModel:" in projection
        assert not re.search(r"^\s*editable:", projection, re.M)
        assert "editability VARCHAR" in _V151.read_text(encoding="utf-8")

    def test_provenance_points_at_real_source_lines(self, manifest: dict[str, Any]) -> None:
        """每条 fact 都要能追到文件+行，且文件真的存在（否则 provenance 是装饰）。"""
        fact_codes = {
            value
            for name, value in vars(F).items()
            if name.startswith("FACT_") and isinstance(value, str)
        }
        by_id = {entry["entry_id"]: entry for entry in manifest["entries"]}
        checked = 0
        for entry in manifest["entries"]:
            source = entry["profile_source"]
            if _is_supplemental(entry):
                # 补充 entry 没有自己的挂载点，provenance 是一个指向源 entry 的指针：
                # 指针必须落在已存在的独立 entry 上，三字段与源 entry 一致，宿主文件存在。
                base = by_id.get(source["profile_from_entry_id"])
                assert base is not None and base.get("independent_entry"), (
                    f"{entry['entry_id']}: 补充 entry 的 profile 来源 "
                    f"{source['profile_from_entry_id']!r} 不是清册里的独立 entry"
                )
                assert not _is_supplemental(base), f"{entry['entry_id']}: 指针不能再指向补充 entry"
                assert entry["editability"] == base["editability"], entry["entry_id"]
                assert entry["room_model"] == base["room_model"], entry["entry_id"]
                assert source["host_path"] == entry["host_path"], entry["entry_id"]
                assert (_REPO / entry["host_path"]).is_file(), entry["host_path"]
                continue
            checked += 1
            assert source["editability_fact"] in fact_codes
            assert source["room_model_fact"] in fact_codes
            assert source["source_refs"], f"entry {entry['entry_id']} 无 source_refs"
            for ref in source["source_refs"]:
                relative, _, line = ref.rpartition("#L")
                path = _REPO / relative
                assert path.is_file(), f"provenance 指向不存在的文件: {ref}"
                assert line.isdigit() and int(line) >= 1
                # 🔴 行号必须真的指向那行事实，不能只是「文件存在」：剥注释时丢行会让
                # 全部 `#Lnn` 整体偏移，而「文件存在」判据照样绿（实测踩过：
                # `^\s*//` 的 `\s` 吃空行 ⇒ WorkpaperWordEditor.vue 少 33 行）。
                lines = path.read_text(encoding="utf-8", errors="replace").split("\n")
                assert int(line) <= len(lines), f"provenance 行号越界: {ref}"
                target = lines[int(line) - 1]
                assert re.search(
                    r"readonly|onlyoffice-config|doc_key|document_key|props\.mode|GtOnlyOfficeSheet|"
                    r"OnlyOfficeWordDialog|WorkpaperWordEditor|documentKey|"
                    # 🔴 同步载体（`WorkpaperSyncEditorHost`）的两条证据形态，
                    # spec: sync-editor-host-discovery-contract-closure
                    #   ① 可编辑性由桥的状态机门控（它没有 readonly / mode prop）
                    #   ② room/docKey 来自服务端签发的 descriptor（它刻意不请求 config）
                    r"bridge\.state\.value|descriptor\.roomId|descriptor\.docKey",
                    target,
                ), f"provenance {ref} 指向的行与该事实无关: {target.strip()[:90]!r}"
        assert checked >= 100, f"只核对了 {checked} 条源码 provenance ⇒ 判据被空集掏空"
        _assert_supplemental_entries_stay_pending(manifest)


# ═══════════════════════════════════════════════════════════════════════════
# 2. 字段与来源摘要真的进 manifest digest（Requirement 1.2）
# ═══════════════════════════════════════════════════════════════════════════


class TestProfileParticipatesInTheManifestDigest:
    def test_flipping_a_profile_field_changes_both_digests(
        self, generator: ModuleType, manifest: dict[str, Any]
    ) -> None:
        entries = copy.deepcopy(manifest["entries"])
        before_profile = generator._profile_source_digest(entries)
        entries[0]["editability"] = "readonly"
        assert generator._profile_source_digest(entries) != before_profile, (
            "profile 变化不改 profile_source_digest ⇒ 来源摘要没有跟着字段走"
        )

        original = copy.deepcopy(manifest)
        original.pop("manifest_digest")
        before_manifest = generator._sha256_bytes(
            generator._stable_json(original).encode("utf-8")
        )
        assert before_manifest == manifest["manifest_digest"], (
            "manifest_digest 不是对整份 manifest 现算的 ⇒ 下面的判据无意义"
        )
        for key, value in (("room_model", "none"), ("editability", "readonly")):
            mutated = copy.deepcopy(original)
            mutated["entries"][0][key] = value
            assert generator._sha256_bytes(
                generator._stable_json(mutated).encode("utf-8")
            ) != before_manifest, (
                f"{key} 不进 manifest_digest ⇒ evidence 不会因 profile 变化 stale"
            )

    def test_manifest_records_the_provenance_digest(self, manifest: dict[str, Any]) -> None:
        assert re.fullmatch(r"[0-9a-f]{64}", manifest["profile_source_digest"])

    def test_source_digest_gate_is_untouched(
        self, manifest: dict[str, Any], overlay: dict[str, Any], discovery: dict[str, Any]
    ) -> None:
        """加字段只改 overlay_digest，不动 source digest 的 fail-closed 门。"""
        assert manifest["source_digest"] == discovery["sourceDigest"]
        assert manifest["source_digest"] == overlay["approved_source_digest"]
        assert manifest["overlay_digest"] == generator_overlay_digest(overlay)


def generator_overlay_digest(overlay: dict[str, Any]) -> str:
    module = _load(_GENERATOR_PATH, "task73_overlay_digest")
    return module._sha256_bytes(module._stable_json(overlay).encode("utf-8"))


# ═══════════════════════════════════════════════════════════════════════════
# 3. 反重言式：profile 不得从 capability 派生
# ═══════════════════════════════════════════════════════════════════════════


class TestDerivationIsIndependentOfBusinessAdjudication:
    def test_flipping_every_capability_leaves_the_profile_byte_identical(
        self, generator: ModuleType, discovery: dict[str, Any], overlay: dict[str, Any]
    ) -> None:
        """🔴 本任务最重要的一条判据。

        若有人把 `room_model` 写成 `'none' if capability == 'single_html' else 'shared'`，
        RG-15 就永远为真、永远发现不了漂移（假绿第③源）。这里把 overlay 里每个
        capability 都换成另一个合法值重跑生成器：三字段必须逐字节不变。

        `bidirectional` 翻成 `single_html` 而不是 `single_onlyoffice`：已裁决的双向宿主都有
        HTML 对应面（`html_counterpart_verdict=exists`），生成器按设计拒绝
        「single_onlyoffice 却有 HTML 对应面」（GtA101 实测）—— 翻成它会在生成阶段就抛，
        判据根本走不到 profile 比对。
        """
        flip = {
            "single_onlyoffice": "single_html",
            "single_html": "single_onlyoffice",
            "bidirectional": "single_html",
        }
        baseline = generator.build_manifest(discovery, overlay)
        twisted_overlay = copy.deepcopy(overlay)
        flipped = 0
        for default in twisted_overlay["defaults_by_component"].values():
            if default.get("capability") in flip:
                default["capability"] = flip[default["capability"]]
                flipped += 1
        for override in twisted_overlay.get("overrides") or []:
            if override.get("capability") in flip:
                override["capability"] = flip[override["capability"]]
                flipped += 1
        assert flipped >= 3, "没翻到 capability ⇒ 本判据是空操作"

        twisted = generator.build_manifest(discovery, twisted_overlay)
        changed_entries = [
            left["entry_id"]
            for left, right in zip(baseline["entries"], twisted["entries"])
            if left["capability"] != right["capability"]
        ]
        assert len(changed_entries) >= 100, (
            f"只有 {len(changed_entries)} 条 entry 的 capability 真的变了 ⇒ 判据近乎空操作"
            "（翻转必须落在实际生效的 defaults/overrides 上）"
        )
        for left, right in zip(baseline["entries"], twisted["entries"]):
            assert left["entry_id"] == right["entry_id"]
            for key in (*EP.PROFILE_KEYS, "profile_source"):
                assert left[key] == right[key], (
                    f"entry {left['entry_id']} 的 {key} 随 capability 变化 ⇒ profile 从业务"
                    "裁决派生，RG-15/16/17 已退化成重言式"
                )
        assert twisted["profile_source_digest"] == baseline["profile_source_digest"]

    def test_ast_guard_passes_on_the_real_derivation(self) -> None:
        F.assert_derivation_ignores_business_adjudication()

    @pytest.mark.parametrize(
        "collapse",
        [
            pytest.param('    return entry["capability"]', id="dict_key"),
            pytest.param("    return host.capability", id="attribute"),
            pytest.param("    return _sneak(host)", id="indirect_helper"),
        ],
    )
    def test_ast_guard_rejects_a_derivation_that_reads_capability(self, collapse: str) -> None:
        """判据本身必须双向有效：读了 capability 就得抛，否则它只是在盖章。"""
        synthetic = (
            "def _sneak(host):\n"
            '    return host.capability\n'
            "def derive_editability(host, component):\n"
            "    return 1\n"
            "def derive_room_model(host):\n"
            "    return 2\n"
            "def derive_entry_profile(host, component=None):\n"
            f"{collapse}\n"
        )
        with pytest.raises(F.EntrySourceFactError, match="重言式"):
            F.assert_derivation_ignores_business_adjudication(synthetic)

    def test_ast_guard_accepts_a_clean_synthetic_derivation(self) -> None:
        """反向锚：上一条若把守卫改成恒抛也会通过，所以必须有一条「合规必不抛」。"""
        clean = (
            "def derive_editability(host, component):\n"
            "    return host.readonly_binding\n"
            "def derive_room_model(host):\n"
            "    return host.endpoints\n"
            "def derive_entry_profile(host, component=None):\n"
            "    return derive_editability(host, component), derive_room_model(host)\n"
        )
        F.assert_derivation_ignores_business_adjudication(clean)

    def test_descriptor_observation_never_reads_capability_tainted_baseline_flags(self) -> None:
        """`flags.single_mode_switch_visible` 已经把 capability 揉进去了，读它即重言式。"""
        import ast as _ast
        import inspect

        body = inspect.getsource(F.observe_descriptor_facts)
        tree = _ast.parse(body.lstrip())
        constants = {
            node.value
            for node in _ast.walk(tree)
            if isinstance(node, _ast.Constant) and isinstance(node.value, str)
        }
        assert "ui_characterization" in constants, "descriptor 事实必须来自纯源码 UI 事实"
        assert "flags" not in constants and "single_mode_switch_visible" not in constants, (
            "observe_descriptor_facts 读了红基线的 capability-tainted flags ⇒ RG-16 退化"
        )

    def test_ast_guard_fails_closed_when_its_own_entry_list_is_emptied(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """入口清单被清空时必须判红，不能退化成 vacuous truth。"""
        monkeypatch.setattr(F, "_DERIVATION_ENTRY_FUNCTIONS", ())
        with pytest.raises(F.EntrySourceFactError, match="入口清单为空"):
            F.assert_derivation_ignores_business_adjudication()

    def test_ast_guard_fails_closed_when_a_derivation_function_is_renamed(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            F, "_DERIVATION_ENTRY_FUNCTIONS", ("derive_entry_profile", "derive_gone")
        )
        with pytest.raises(F.EntrySourceFactError, match="改名或删除"):
            F.assert_derivation_ignores_business_adjudication()

    def test_generator_calls_the_guard_before_deriving(self, generator: ModuleType) -> None:
        """接线判据：守卫必须有生产消费方，不能只有测试在调。"""
        body = _GENERATOR_PATH.read_text(encoding="utf-8")
        without_comments = re.sub(r"(?m)^\s*#.*$", "", body)
        assert "assert_derivation_ignores_business_adjudication()" in without_comments

    def test_room_observation_ignores_the_manifest_room_model(
        self, manifest: dict[str, Any]
    ) -> None:
        """RG-17 的另一侧必须是实测，不能把 manifest 读回来自比。

        🔴 判据被加宽过，原因是一次实测到的守卫缺陷。原写法只探
        `_independent_reachable(manifest)[0]` **一条** entry、只把 `room_model` 翻成
        `none`。而那一条是 `docx/gt-a10-bundle`（可达序列前 5 条全是 docx bundle，
        `room_model=exclusive`）—— 对「把 manifest 裁决读回来当运行时事实」这个变异
        （M06：`shared_doc_key = (room_model == "shared")`）**行为不可见**：`exclusive` 与被
        翻成的 `none` 都推出 `shared_doc_key=False`，观察结果逐字不变，判据照样绿。

        M06 当时之所以还是 RED，是被同类的另一条判据兜着 ——
        `test_rg17_exercises_two_distinct_branches_on_real_data`，它断言真实数据**仍然**
        违反 RG-17，即要求生产保持破损。那条改写成合成事实之后，本条必须自己站住：
        逐条扫全部独立可达 entry，每条都把裁决翻遍三种取值，并断言三种 room_model 里
        真实存在的那几种都被覆盖到（否则又会退化成单点探针）。

        补充 entry 没有挂载点、观察器无从观察，单独断言它们停在待裁决。
        """
        reachable = _observable_independent(manifest)
        assert len(reachable) >= 100, f"只探了 {len(reachable)} 条 ⇒ 判据被空集掏空"
        _assert_supplemental_entries_stay_pending(manifest)
        covered: set[str] = set()
        for original in reachable:
            entry = copy.deepcopy(original)
            observed = F.observe_room_facts(entry)
            covered.add(str(original["room_model"]))
            # 逐一翻成**每一种**合法裁决：只翻一种时，恰好与原值同推导结果的那条会漏。
            for verdict in sorted(item.value for item in EP.RoomModel):
                entry["room_model"] = verdict
                entry["scenario_profile"]["room_model"] = verdict
                entry["scenario_profile"]["doc_key_identity"] = (
                    "server_doc_key_scoped_to_wp_without_user_component"
                )
                assert F.observe_room_facts(entry) == observed, (
                    f"{original['entry_id']}: 把 manifest 裁决改成 {verdict!r} 后观察结果变了"
                    " ⇒ observe_room_facts 读了 manifest 里的裁决，RG-17 退化成自我比对"
                )
        assert covered == {
            str(entry["room_model"]) for entry in reachable
        } and len(covered) >= 2, (
            f"真实数据只覆盖到 {sorted(covered)} 一种 room_model ⇒ 翻裁决的判据可能对当下"
            "数据整体不敏感，需要补合成 entry"
        )


# ═══════════════════════════════════════════════════════════════════════════
# 4. 源码事实层本身可证伪
# ═══════════════════════════════════════════════════════════════════════════


class TestSourceFactsAreObservedNotAssumed:
    def test_doc_key_provider_probe_finds_both_real_routes(self) -> None:
        """两条真实路由都要被实扫到，且 `probe_kind` 必须如实反映「有没有真执行过」。

        🔴 判据方向被 Task 21 反转了。接线前 xlsx 路由的 doc_key 是
        `_generate_doc_key(file_path, wp_code)` —— 模块级双参纯函数，
        `_behavioral_mtime_probe` 能把它单独提取出来真跑一遍（改 mtime 再比 key），
        所以当时要求 `probe_kind == "behavioral"` 且 `includes_mtime is True`。
        接线后两条路由都改成 `await _room_identity.resolve_room_doc_key(...)`：
        跨模块 async seam，探针**按设计**提取不出来，只能如实降级标注
        `static_expression`（`includes_mtime` 由静态表达式判定接管）。

        保留下来的是那条两个方向都能红的判据 —— **标注 ↔ 证据**：
        把 `probe_kind` 写死成 `behavioral`（静态结论冒充实测）在这里红；
        doc_key 退回路由本地的 mtime 算法，seam / `includes_mtime` 断言红；
        真执行探针整段被掏空，下面的合成往返判据红。
        """
        import ast

        providers = F.doc_key_providers()
        for endpoint in (
            "/api/workpapers/*/sheets/*/onlyoffice-config",
            "/api/projects/*/working-papers/*/onlyoffice-config",
        ):
            assert endpoint in providers, (
                f"实扫丢了真实路由 {endpoint} —— 前端端点会全部判成「无后端路由」，"
                "room_model 集体退化成 exclusive（假事实）"
            )
        for endpoint, provider in providers.items():
            assert provider.probe_kind in {"behavioral", "static_expression"}
            assert "resolve_room_doc_key" in provider.doc_key_expression, (
                f"{endpoint} 的 doc_key 不再由 room seam 派生（实测表达式 "
                f"{provider.doc_key_expression!r}）—— 复核源码 diff，别放宽本判据"
            )
            assert provider.probe_kind == "static_expression", (
                f"{endpoint} 的 doc_key 由跨模块 async seam 派生，真执行探针提取不出来，"
                "标注只能是 static_expression。它若变回 behavioral，要么 doc_key 落回了"
                "路由本地的可提取 helper，要么标注在冒充实测 —— 两种都要先看源码 diff"
            )
            assert provider.includes_mtime is False, (
                f"{endpoint} 的 doc_key 又与 mtime 耦合 —— Property 6 回归"
            )
            assert provider.includes_user is False, (
                f"{endpoint} 的 doc_key 含用户成分 ⇒ 同 wp 的两个用户进不了同一间房"
            )

        # 只断言「现在是 static_expression」会让真执行探针整段退化成死代码
        # （假绿第①源）：下次真有人写回 mtime helper 时没有任何判据会红。
        # 用合成模块双向验证探针能力，不依赖生产源码此刻恰好是什么形态。
        coupled = (
            "def _generate_doc_key(file_path, wp_code):\n"
            "    return f'{wp_code}-{file_path.stat().st_mtime_ns}'\n"
        )
        free = (
            "def _generate_doc_key(file_path, wp_code):\n"
            "    return f'{wp_code}-{file_path.name}'\n"
        )
        extractable = "doc_key = _generate_doc_key(file_path, wp_code)"
        assert F._behavioral_mtime_probe(ast.parse(coupled), coupled, extractable) is True, (
            "真执行探针对 mtime 耦合的 helper 判不出 True ⇒ Property 6 的实测能力已失效"
        )
        assert F._behavioral_mtime_probe(ast.parse(free), free, extractable) is False, (
            "探针对与 mtime 无关的 helper 也判 True ⇒ 它不是在实测，而是恒真"
        )
        seam_call = "doc_key = await _room_identity.resolve_room_doc_key(db, wp_id=wp_id)"
        assert F._behavioral_mtime_probe(ast.parse(free), free, seam_call) is None, (
            "表达式不是可独立提取的 helper 时，探针必须返回 None 交回静态判定 —— "
            "吞成 False 就等于把「没测过」冒充成「测过且不含 mtime」"
        )

    def test_room_service_is_still_unwired_and_reported_as_such(
        self, manifest: dict[str, Any]
    ) -> None:
        """「尚不可观测」必须是机器可读状态，而不是手填一个看起来合理的布尔。"""
        wiring = F.room_service_wiring()
        states = {entry["scenario_profile"]["room_service_state"] for entry in manifest["entries"]}
        expected = F.ROOM_SERVICE_WIRED if wiring else F.ROOM_SERVICE_PENDING
        assert states == {expected}
        assert manifest["stats"]["room_service_state"] == expected
        for entry in _observable_independent(manifest)[:5]:
            assert F.observe_room_facts(entry).participant_lease is bool(wiring)

    def test_unreachable_host_is_derived_from_zero_inbound_references(
        self, manifest: dict[str, Any], monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """入边为零 ⇒ unreachable；有入边 ⇒ 可达。

        🔴 原判据要求「真实数据里至少还有一个不可达旧桩」—— 那等于禁止把旧桩删干净
        （Requirement 1.7 要的正是删干净；现在 0 条）。不可达分支改由合成事实证明：取一个
        真实可达宿主的源码事实，只把入边清空，推导与两个观察器都必须翻到不可达那一侧。
        """
        import dataclasses

        index = F.frontend_reference_index()
        assert index.scanned_files > 1000, "入边索引扫描面过小 ⇒ 可达性判据不可信"

        probe = next(
            entry for entry in _independent_adjudicated(manifest) if entry["mounts"]
        )
        real = F.host_source_facts(
            entry_id=probe["entry_id"],
            host_path=probe["host_path"],
            document_type=probe["document_type"],
            mounts=probe["mounts"],
        )
        assert real.inbound_references, f"{probe['entry_id']} 本该有入边"
        reachable_derived = F.derive_entry_profile(real)
        assert reachable_derived.editability is not EP.Editability.unreachable
        orphan = dataclasses.replace(real, inbound_references=())
        derived = F.derive_entry_profile(orphan)
        assert derived.editability is EP.Editability.unreachable
        assert derived.room_model is EP.RoomModel.none
        assert derived.profile_source["editability_fact"] == F.FACT_HOST_UNREACHABLE

        # 观察器侧同样只看入边：清空后 descriptor 消失、room 事实全 False。
        original = F.host_source_facts

        def without_inbound(**kwargs: Any) -> Any:
            facts = original(**kwargs)
            if kwargs.get("host_path") == probe["host_path"]:
                return dataclasses.replace(facts, inbound_references=())
            return facts

        assert F.observe_descriptor_facts(probe) is not None
        monkeypatch.setattr(F, "host_source_facts", without_inbound)
        assert F.observe_descriptor_facts(probe) is None
        assert F.observe_room_facts(probe) == EP.RoomFacts(
            shared_doc_key=False, doc_key_includes_mtime=False, participant_lease=False
        )
        monkeypatch.undo()

        unreachable = [
            entry for entry in manifest["entries"] if entry["editability"] == "unreachable"
        ]
        for entry in unreachable:
            assert index.inbound(entry["host_path"]) == ()
            assert entry["profile_source"]["editability_fact"] == F.FACT_HOST_UNREACHABLE
        reachable_hosts = {
            entry["host_path"]
            for entry in manifest["entries"]
            if entry["editability"] != "unreachable"
        }
        for host in sorted(reachable_hosts):
            assert index.inbound(host), f"{host} 无入边却被判可达"

    def test_declaration_files_are_not_reachability_evidence(self) -> None:
        """`components.d.ts` 提到每个组件，若算入边则可达性判据恒真。"""
        index = F.frontend_reference_index()
        for referrers in index.imports.values():
            assert not any(item.endswith(".d.ts") for item in referrers)
        for referrers in index.tags.values():
            assert not any(item.endswith(".d.ts") for item in referrers)

    def test_comment_only_endpoints_are_not_counted(self) -> None:
        """注释里的端点不得被当成真实请求（room_model 的假事实来源之一）。"""
        F._assert_comment_stripping.cache_clear()
        assert F._assert_comment_stripping() is True
        # 真实反例：b60 宿主的文件头注释里写着「切到在线编辑前先 GET onlyoffice-config」。
        b60 = F._endpoint_facts(
            "audit-platform/frontend/src/components/workpaper/b60/GtB60DocxPane.vue"
        )
        assert b60 == (), f"注释里的端点被当成真实请求: {b60}"
        for endpoint, ref in F._endpoint_facts(
            "audit-platform/frontend/src/components/workpaper/WorkpaperWordEditor.vue"
        ):
            assert endpoint.startswith("/api/") and "\n" not in endpoint, endpoint
            assert "#L" in ref

    def test_endpoint_regex_never_spans_lines(self) -> None:
        """跨行引号会把整段注释吞成一个「端点」（首版实测踩过）。"""
        swallowed = "'>\n * - 切到在线编辑前先 GET onlyoffice-config 才显示\n */\nimport * from'"
        assert F._ENDPOINT_RE.findall(swallowed) == [], (
            "端点正则允许跨行 ⇒ 注释块被吞成端点，该 entry 的 room_model 会被判成 "
            "frontend_endpoint_without_backend_route（假事实）"
        )
        assert F._ENDPOINT_RE.findall("const u = '/api/x/onlyoffice-config'") == [
            "/api/x/onlyoffice-config"
        ]

    def test_template_tag_edge_counts_even_without_an_import(self) -> None:
        """unplugin 全局自动注册的宿主可以不写 import，模板标签用法也算入边。

        ⚠️ 实测：当前 185 个宿主里 **tag-only 为 0**（57 both / 127 import-only），
        所以对真实数据把这条边删掉是**行为不变**的无效变异 —— 这条判据因此用合成索引
        证明该能力真的接着，而不是靠现网数据碰巧覆盖。
        """
        index = F.FrontendReferenceIndex(
            scanned_files=2,
            imports={},
            tags={"GtGhostHost": ("audit-platform/frontend/src/views/Page.vue",)},
        )
        host = "audit-platform/frontend/src/components/workpaper/GtGhostHost.vue"
        assert index.inbound(host) == ("audit-platform/frontend/src/views/Page.vue",)
        real = F.frontend_reference_index()
        tag_only = [
            entry_host
            for entry_host in {
                item["source_host"]
                for item in [
                    entry["wp_match"]
                    for entry in json.loads(
                        _MANIFEST_PATH.read_text(encoding="utf-8")
                    )["entries"]
                ]
            }
            if not real.imports.get(entry_host) and real.tags.get(Path(entry_host).stem)
        ]
        assert tag_only == [], (
            "出现 tag-only 可达宿主 ⇒ 请把 mutate_task73 的 M09 改回模板标签边"
            f"（当前: {tag_only[:3]}）"
        )

    def test_editability_falls_back_to_the_component_prop_default(self) -> None:
        """组件默认值是真判据：把它翻成 true，同一宿主事实必须推出 readonly。"""
        sheet = F.component_source_facts(
            "GtOnlyOfficeSheet",
            "audit-platform/frontend/src/components/workpaper/GtOnlyOfficeSheet.vue",
        )
        assert sheet.readonly_default == "false" and sheet.editable_by_default is True
        host = F.HostSourceFacts(
            entry_id="probe", host_path="x.vue", document_type="xlsx",
            component="GtOnlyOfficeSheet", canonical_file=sheet.canonical_file,
            mount_count=1, dynamic_mount=False, readonly_binding="absent",
            readonly_refs=(), inbound_references=("host.vue",), endpoints=sheet.endpoints,
            client_local_doc_key=None,
        )
        assert F.derive_editability(host, sheet)[0] is EP.Editability.editable
        pinned = F.ComponentSourceFacts(
            component=sheet.component, canonical_file=sheet.canonical_file,
            readonly_default="true", editable_by_default=False,
            endpoints=sheet.endpoints, client_local_doc_key=None, source_refs=sheet.source_refs,
        )
        assert F.derive_editability(host, pinned)[0] is EP.Editability.readonly

    def test_missing_endpoint_facts_fail_closed(self) -> None:
        host = F.HostSourceFacts(
            entry_id="probe", host_path="x.vue", document_type="xlsx",
            component="GtOnlyOfficeSheet",
            canonical_file="audit-platform/frontend/src/components/workpaper/GtOnlyOfficeSheet.vue",
            mount_count=1, dynamic_mount=False, readonly_binding="absent", readonly_refs=(),
            inbound_references=("host.vue",), endpoints=(), client_local_doc_key=None,
        )
        with pytest.raises(F.EntrySourceFactError, match="端点字面量"):
            F.derive_room_model(host)


# ═══════════════════════════════════════════════════════════════════════════
# 7. 生成器侧 fail-closed（缺字段 / 复核期望 / 可达性裁决）
# ═══════════════════════════════════════════════════════════════════════════


class TestGeneratorFailsClosed:
    def test_required_entry_fields_cover_the_three_profile_fields(
        self, generator: ModuleType
    ) -> None:
        assert set(EP.PROFILE_KEYS) | {"profile_source"} <= generator._REQUIRED_ENTRY_FIELDS

    def test_a_dropped_profile_field_is_rejected(
        self,
        generator: ModuleType,
        discovery: dict[str, Any],
        overlay: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """`_REQUIRED_ENTRY_FIELDS` 必须真的拦住缺字段，而不只是一个好看的集合。"""
        original = generator._facts.derive_entry_profile

        def lossy(host: Any, component: Any = None) -> Any:
            derived = original(host, component)
            fields = derived.as_entry_fields()
            fields.pop("room_model")
            return _StubDerived(fields, derived)

        monkeypatch.setattr(generator._facts, "derive_entry_profile", lossy)
        with pytest.raises(generator.ManifestGenerationError, match="misses fields"):
            generator.build_manifest(discovery, overlay)

    def test_reviewed_expectation_mismatch_is_rejected(
        self, generator: ModuleType, discovery: dict[str, Any], overlay: dict[str, Any]
    ) -> None:
        twisted = copy.deepcopy(overlay)
        twisted["defaults_by_component"]["GtOnlyOfficeSheet"]["expected_profile"]["editability"] = [
            "readonly"
        ]
        # 🔴 必须匹配**不符**这条判据自己的措辞，不能只 match "editability"：任何写错的
        # 复核值同时也是「过期值」，`stale reviewed expected_profile.editability` 会顶上来
        # 让判据看起来通过（变异检验实测判 GREEN 才发现）。
        with pytest.raises(generator.ManifestGenerationError, match="source facts derive"):
            generator.build_manifest(discovery, twisted)

    def test_stale_reviewed_expectation_is_rejected(
        self, generator: ModuleType, discovery: dict[str, Any], overlay: dict[str, Any]
    ) -> None:
        twisted = copy.deepcopy(overlay)
        twisted["defaults_by_component"]["GtOnlyOfficeSheet"]["expected_profile"][
            "scenario_profile_ids"
        ].append("xlsx.editable.shared.dynamic.pending_room_service.v1")
        with pytest.raises(generator.ManifestGenerationError, match="stale reviewed"):
            generator.build_manifest(discovery, twisted)

    def test_missing_expected_profile_is_rejected(
        self, generator: ModuleType, discovery: dict[str, Any], overlay: dict[str, Any]
    ) -> None:
        twisted = copy.deepcopy(overlay)
        twisted["defaults_by_component"]["GtOnlyOfficeSheet"].pop("expected_profile")
        with pytest.raises(generator.ManifestGenerationError, match="expected_profile"):
            generator.build_manifest(discovery, twisted)

    def test_reachability_and_reviewed_unreachable_rule_must_agree(
        self,
        generator: ModuleType,
        discovery: dict[str, Any],
        overlay: dict[str, Any],
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """复核过的不可达规则与源码入边事实不一致 ⇒ 两个方向都必须 fail closed。

        🔴 原写法只测「删掉现有不可达规则」。不可达旧桩清完后 `unreachable_rules=[]`，
        删空是空操作（DID NOT RAISE）。改为两个方向各造一次冲突：
          · 给一个有入边的真实宿主加不可达规则 ⇒ 规则说不可达、源码说可达；
          · 不加规则、只把同一宿主的入边清空 ⇒ 源码说不可达、没有复核规则。
        """
        import dataclasses

        probe = next(
            entry
            for entry in json.loads(_MANIFEST_PATH.read_text(encoding="utf-8"))["entries"]
            if entry.get("independent_entry") and entry["mounts"] and entry["capability"]
        )
        component = probe["mounts"][0]["component"]

        twisted = copy.deepcopy(overlay)
        twisted["unreachable_rules"] = [
            {"file_glob": probe["host_path"], "component": component, "reason": "synthetic"}
        ]
        with pytest.raises(
            generator.ManifestGenerationError, match=r"unreachable_rule=True .*inbound references"
        ):
            generator.build_manifest(discovery, twisted)

        original = generator._facts.host_source_facts

        def without_inbound(**kwargs: Any) -> Any:
            facts = original(**kwargs)
            if kwargs.get("host_path") == probe["host_path"]:
                return dataclasses.replace(facts, inbound_references=())
            return facts

        monkeypatch.setattr(generator._facts, "host_source_facts", without_inbound)
        with pytest.raises(
            generator.ManifestGenerationError,
            match=r"unreachable_rule=False .*inbound references=0",
        ):
            generator.build_manifest(discovery, overlay)
        monkeypatch.undo()
        # 对照：不扰动时生成器照常通过（否则上面两条可能只是生成器恒抛）。
        generator.build_manifest(discovery, overlay)

    def test_generated_frontend_projection_carries_the_profile(
        self, manifest: dict[str, Any]
    ) -> None:
        text = _FRONTEND_PROJECTION.read_text(encoding="utf-8")
        match = re.search(
            r"export const WORKPAPER_SYNC_MANIFEST = (\[[\s\S]*?\]) as const", text
        )
        assert match, "未能从生成的 TS 里取出投影数组"
        projected = json.loads(match.group(1))
        assert len(projected) == len(manifest["entries"])
        by_id = {entry["entry_id"]: entry for entry in manifest["entries"]}
        for row in projected:
            entry = by_id[row["entryId"]]
            assert row["editability"] == entry["editability"]
            assert row["roomModel"] == entry["room_model"]
            assert row["scenarioProfileId"] == entry["scenario_profile"]["profile_id"]
            assert row["roomServiceState"] == entry["scenario_profile"]["room_service_state"]
            assert "editable" not in row


class _StubDerived:
    """只用于「缺字段必须 fail closed」判据：故意少给一个 entry 字段。"""

    def __init__(self, fields: dict[str, Any], real: Any) -> None:
        self._fields = fields
        self.editability = real.editability
        self.room_model = real.room_model
        self.scenario_profile = real.scenario_profile
        self.profile_source = real.profile_source
        self.scenario_profile_id = real.scenario_profile_id
        self.scenario_profile_digest = real.scenario_profile_digest

    def as_entry_fields(self) -> dict[str, Any]:
        return dict(self._fields)
