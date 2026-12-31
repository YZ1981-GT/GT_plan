"""`projection_contract` lane 的**首版** published representation 发布服务层。

**Spec: published-representation-production-path-and-lane-adjudication**
Requirements: 3.1~3.9（准入）、4.1~4.6（暂存）、5.1~5.8 / 7.2 / 7.9 / 7.10（发布）
Tasks: 4.1（`FirstPublicationPlan` + `resolve_plan`）、4.3（`stage_instrumented_substrate`）、
4.5（`publish_first_generation`）

═══ 这个模块解决的是一个「先有鸡还是先有蛋」════════════════════════════════════

`PublishedIdentityObserver.observe(representation=…)` 与各 pilot 的
`resolve_published_frozen_definitions(*, session, representation, contract)` 都要求先有
一条 **published representation** 才能读出 `FrozenEntryDefinitions`；而 representation
又要 `FrozenEntryDefinitions` 派生出的 adapter 才能被 `ContentMutationService.commit`
创建。库里 `projection_contract` lane 的 representation 因此恒为 0 行（实测），四个
Excel pilot 的 `adapter_registered` 恒 `False`，manifest 186 条 entry 的 `adapter_id`
恒 `null`。

破环点是 :class:`ExcelEntryDefinitionLoader.load` —— 它的入参是
``entry_id / frozen_bundle_id / frozen_bundle_sha256 / adapter_build /
identity_inventory / observed_structure / observed_business_sheets /
observed_dynamic_columns``，**没有一个是 representation 标识**。这四项实测入参可以直接
从「权威模板字节 → instrumentation」现算出来，不需要任何 representation 先存在。
本模块就是把这条路走通（Property 18 的落点）。

═══ 本模块**不**做的事 ═══════════════════════════════════════════════════════

* 不 commit：事务边界属于宿主脚本（与 `WorkpaperSyncRepository` 只 flush 不 commit、
  `ProjectionDefinitionProvisioner` 不自己开事务的既有约定一致）；
* 不选目标底稿：目标选取属宿主（Task 6.1 的 `TARGET_ORDER_SQL` 全序）；
* 不发布 definition：那是 Task 76 的 `ProjectionDefinitionProvisioner`；
* 不降级任何判据：`commit` 的 `_assert_authority_shape` 仍要求 projection + contract +
  adapter 三者齐备，bundle 仍必须 approved，typed slot 仍不得是 marker；
* 不注册 adapter、不碰 `PENDING_ENGINE_ADAPTERS`、不引用 Word lane。
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Final, Mapping, Sequence

from app.services.workpaper_sync.models import SyncDomainError

logger = logging.getLogger(__name__)


# ═══════════════════════════════════════════════════════════════════════════
# 异常 —— 每条准入/失败形态一个独立 error_code（Property 12：两两不同）
# ═══════════════════════════════════════════════════════════════════════════


class FirstPublicationError(SyncDomainError):
    """首版发布域异常基类。"""

    error_code = "first_publication_error"


class ProjectionBundleNotProvisionedError(FirstPublicationError):
    """判据 A 不成立 —— 该 entry 还没有 approved projection bundle。"""

    error_code = "projection_bundle_not_provisioned"
    #: 诊断指向的解除动作（不是自由文本：守卫按它断言诊断真的指了宿主）
    remediation: Final[str] = (
        "backend/scripts/fix/fix_task76_provision_projection_definitions.py"
    )


class FirstPublicationAlreadyDoneError(FirstPublicationError):
    """判据 B 已成立 —— 本入口是**首版**专用，不得拿来覆盖既有 representation。"""

    error_code = "first_publication_already_done"


class ContractNotReviewedError(FirstPublicationError):
    """磁盘契约的 `review_status` 不是 `reviewed` —— generator 候选不得当生产契约。"""

    error_code = "contract_not_reviewed"


class OoxmlSecurityRejectedError(FirstPublicationError):
    """instrumented 字节被 OOXML 安全策略拒绝（在产出 staged artifact **之前**）。"""

    error_code = "ooxml_security_rejected"

    def __init__(self, message: str, *, entry_id: str = "", gate: str = "") -> None:
        super().__init__(message)
        self.entry_id = entry_id
        #: 被触发的具体门名（如 `external_relationships`）。可编程属性，不必 parse 文案。
        self.gate = gate


class SubstrateStagingError(FirstPublicationError):
    """暂存阶段的非安全类失败（instrumentation 抛错、实测入参算不出来）。"""

    error_code = "substrate_staging_failed"


class ProviderCapabilityError(FirstPublicationError):
    """provider 模块缺本流程必需的导出（例如没有 `build_store_projection`）。"""

    error_code = "provider_capability_missing"


#: lane 裁决里判「磁盘契约 `review_status == reviewed`」那一条判据的编号（L5）。
#:
#: 🔴 这个数字**不是**本模块自己规定的，它是 `adjudicate_lane` 的 L1→L5 顺序里契约那一
#: 格的位置。`resolve_plan` 的第 ⑤ 条与它判的是同一件事，因此不另查一遍，而是按这个
#: 编号把 `lane_undecided` 翻译成 `contract_not_reviewed`（见 `resolve_plan` 第 ① 条）。
#: 两侧靠 `_assert_contract_criterion_number_agrees()` 锁死 —— L 顺序变了这里必须跟着变。
_CONTRACT_CRITERION: Final[int] = 5


def _assert_contract_criterion_number_agrees() -> None:
    """`_CONTRACT_CRITERION` 必须真的是 lane 裁决里契约那一格的编号。

    判据落在**真实执行**：拿一个已交付 entry，把它的契约加载打断，看 `adjudicate_lane`
    报出来的 `criterion_number` 是不是这个数。写死一个数而不锁，L 顺序调整后翻译就会
    落到错的格上（把「bundle 缺失」当成「契约未复核」）。

    本函数在 **import 期**跑（与 `assert_registry_covers_opaque_lanes` 同款）。
    """
    from app.services.workpaper_sync import contracts as contracts_module
    from app.services.workpaper_sync.adapters.registry import (
        DELIVERED_PER_ENTRY_CONTRACTS,
    )
    from app.services.workpaper_sync.projection_lane_registry import (
        LaneUndecidedError,
        assert_projection_lane,
    )
    from app.services.workpaper_sync.entry_profile import manifest_entries_by_id

    if not DELIVERED_PER_ENTRY_CONTRACTS:  # pragma: no cover — 登记表恒非空
        raise FirstPublicationError(
            "DELIVERED_PER_ENTRY_CONTRACTS 为空 —— 判据编号锁失去分母"
        )
    entries = manifest_entries_by_id()
    eligible = [
        row
        for row in DELIVERED_PER_ENTRY_CONTRACTS
        if (entry := entries.get(str(row["entry_id"]))) is not None
        and entry.get("independent_entry")
        and entry.get("capability") == "bidirectional"
    ]
    if not eligible:  # pragma: no cover — 至少一个 production projection entry
        raise FirstPublicationError(
            "没有已终裁 bidirectional 的交付契约可用于判据编号锁"
        )
    entry_id = str(eligible[0]["entry_id"])

    original = contracts_module.load_contract

    def _break(_contract_id: str) -> Any:
        raise RuntimeError("判据编号锁：临时打断契约加载")

    contracts_module.load_contract = _break  # type: ignore[assignment]
    try:
        assert_projection_lane(entry_id)
    except LaneUndecidedError as exc:
        if exc.criterion_number != _CONTRACT_CRITERION:
            raise FirstPublicationError(
                f"契约那一格的判据编号实测为 L{exc.criterion_number}"
                f"（{exc.criterion_label}），而本模块按 L{_CONTRACT_CRITERION} 翻译 —— "
                "lane 裁决的 L 顺序变了，翻译会落到错的结算格上"
            ) from exc
    except Exception as exc:  # pragma: no cover — 其它异常说明构造前提已变
        raise FirstPublicationError(
            f"判据编号锁的构造失效：打断契约加载后抛的是 {type(exc).__name__} "
            f"而不是 LaneUndecidedError（{exc}）"
        ) from exc
    else:  # pragma: no cover
        raise FirstPublicationError(
            "打断契约加载后 lane 裁决竟然通过了 —— L5 没有真的读磁盘契约"
        )
    finally:
        contracts_module.load_contract = original  # type: ignore[assignment]


_assert_contract_criterion_number_agrees()


# ═══════════════════════════════════════════════════════════════════════════
# 1. FirstPublicationPlan（Task 4.1 / Requirement 3.9）
# ═══════════════════════════════════════════════════════════════════════════


@dataclass(frozen=True)
class FirstPublicationPlan:
    """一次首版发布的**冻结**计划。零写入面。

    `__post_init__` 调 `assert_no_mutation_surface` —— 与 `ContentCommitPlan` /
    `BusinessMutation` 同款约定：计划对象里不许夹带 session / repository / outbox，
    否则「计划」就变成了可以自己写库的东西，事务边界随之失控。
    """

    project_id: uuid.UUID
    wp_id: uuid.UUID
    entry_id: str
    contract_id: str
    provider_module: str
    document_type: str
    expected_revision: int
    #: `resolution.load_bundle_snapshot()` 的产出（approved + 三 typed slot 已校验）
    bundle: Any
    #: `contracts.load_contract()` 的产出（`review_status == reviewed` 已在其内部强校验）
    contract: Any
    #: 该 entry 的 authority model definition logical_id（现取，不写死字面量）
    authority_model_logical_id: str
    actor_id: uuid.UUID | None = None

    def __post_init__(self) -> None:
        from app.services.workpaper_sync.content_mutation import (
            assert_no_mutation_surface,
        )

        assert_no_mutation_surface(self, label="FirstPublicationPlan")


@dataclass(frozen=True)
class StagedSubstrate:
    """`stage_instrumented_substrate` 的产出。纯文件侧，无任何数据库标识。"""

    entry_id: str
    staged_path: Path
    source_sha256: str
    instrumented_sha256: str
    #: 四项**现算**实测入参（Requirement 4.1）
    identity_inventory: Any
    observed_structure: tuple[tuple[str, str, str, str], ...]
    observed_business_sheets: tuple[str, ...]
    observed_dynamic_columns: Mapping[str, tuple[tuple[str, str], ...]]
    #: `table_key` → (`{slot}_{seq}` → **Excel 列标**) 的实测绑定。
    #:
    #: 🔴 与 :attr:`observed_dynamic_columns` 是**两件不同的东西**，不可互相顶替：
    #: 前者是 `(label, key)` 对，喂给 loader 做「键不由 label 派生」的判据；本项是
    #: `key → 列标`，喂给 `ExcelIdentityBinding.dynamic_column_columns` 决定往哪一列写。
    #: 首版实现曾把前者塞进后者（`{key: label}`），G7 实测炸在
    #: `ValueError: 'minority_financials#1' is not a valid column name` —— 前三个 entry
    #: 都没有动态列，字典恒空，于是这个错形三个 entry 全查不出来。
    observed_dynamic_bindings: Mapping[str, Mapping[str, str]]
    #: OOXML 安全门报告（已通过；未通过时本对象根本不会被构造）
    ooxml_gates: tuple[str, ...]


# ═══════════════════════════════════════════════════════════════════════════
# 2. resolve_plan —— 五条准入，顺序固定（Task 4.1 / Requirements 3.1~3.8）
# ═══════════════════════════════════════════════════════════════════════════


async def resolve_plan(
    *,
    session: Any,
    resolution: Any,
    project_id: uuid.UUID,
    wp_id: uuid.UUID,
    entry_id: str,
    actor_id: uuid.UUID | None = None,
) -> FirstPublicationPlan:
    """按固定顺序求值五条准入；任一不成立时**不写任何库行**。

    顺序不可交换（Property 10 的判据落点 = 「使第 k 条不成立时抛出的恰是第 k 个
    error_code」）：

    ① :func:`assert_projection_lane`      → `lane_undecided` / `lane_is_opaque`
    ② 供给判据 A 必须为 **True**          → `projection_bundle_not_provisioned`
    ③ 供给判据 B 必须为 **False**（首版专用）→ `first_publication_already_done`
    ④ bundle 三 typed slot 逐项校验        → 委派 `load_bundle_snapshot`（六类 slot 异常）
    ⑤ 磁盘契约 `review_status == reviewed` → `contract_not_reviewed`

    ①在②之前是必需的：opaque entry 没有 per-entry 契约登记，②会先报
    `projection_bundle_not_provisioned`，把「这根本不是 projection lane」这条更根本的
    原因遮蔽掉。

    ④**委派**而不重写：`load_bundle_snapshot` 与 `ExcelEntryDefinitionLoader` 已经实现
    了 typed slot 的六类分类；在这里重写一份的后果不是更安全，而是任一侧被短路都不改变
    行为 ⇒ 变异检验判 GREEN。

    ⑤ 与 lane 裁决的 L5 判的是**同一件事**（磁盘契约 `review_status == reviewed`），
    因此它不另查一遍，而是把 ① 抛出的 `lane_undecided`（当且仅当首个不成立判据是 L5）
    **翻译**成本模块的 `contract_not_reviewed`。见 `_CONTRACT_CRITERION` 处的说明。
    """
    from app.services.workpaper_sync.contracts import load_contract
    from app.services.workpaper_sync.projection_lane_registry import (
        LaneUndecidedError,
        assert_projection_lane,
        authority_model_logical_id,
        observe_lane_supply,
    )

    # ── ① lane 裁决（内含 ⑤ 的判定 —— 见下）────────────────────────
    #
    # 🔴 2026-09-05 更正一处**结构性不可达**：原实现在 ④ 之后另跑一次 `load_contract`
    #    并把异常翻译成 `ContractNotReviewedError`，但 lane 裁决的 **L5 判的就是这件事**
    #    （`review_status != reviewed` ⇒ `undecided`）。于是任何能让第 ⑤ 条不成立的输入
    #    都会先在第 ① 条抛 `lane_undecided` ⇒ 第 ⑤ 条永不可达、`ContractNotReviewedError`
    #    是死代码、宿主的 `blocked_contract_not_reviewed` 结算格永远到不了，
    #    Requirement 3.6 未被满足。
    #
    #    后果不是理论上的：契约未复核时运维会被 `blocked_lane_undecided` 送去查
    #    lane 裁决真源（L1~L5 五条判据），而真正该做的事是**契约复核方把 review_status
    #    推到 reviewed** —— 宿主的 `_STATE_UNBLOCK_OWNER` 里那两格写的解除方完全不同。
    #
    #    改法是**翻译**而不是再查一遍：L5 仍是唯一判定处（不产生第二真源），
    #    但它那一格的 `undecided` 在本入口有专属 error_code 与专属解除方。
    try:
        assert_projection_lane(entry_id)
    except LaneUndecidedError as exc:
        if exc.criterion_number == _CONTRACT_CRITERION:
            raise ContractNotReviewedError(
                f"entry {entry_id!r} 的磁盘 per-entry 契约不可用作生产契约"
                f"（lane 裁决 L{_CONTRACT_CRITERION}：{exc.criterion_label}，"
                f"真源 {exc.source_path}）: {exc}"
            ) from exc
        raise

    # ── 现取该 entry 的交付登记（contract_id / provider_module / document_type）──
    supply_row = _delivered_row(entry_id)
    contract_id = str(supply_row["contract_id"])
    provider_module = str(supply_row["provider_module"])
    document_type = str(supply_row["document_type"])

    # ── ②③ 供给四条判据 ────────────────────────────────────────────
    facts = await observe_lane_supply(
        session=session, project_id=project_id, wp_id=wp_id, entry_id=entry_id
    )
    if not facts.projection_bundle_provisioned:
        raise ProjectionBundleNotProvisionedError(
            f"entry {entry_id!r} 的判据 A（projection_bundle_provisioned）不成立 —— "
            f"库里没有 authority model logical_id="
            f"{authority_model_logical_id(contract_id)!r} 的 approved projection bundle。"
            f"解除动作：先跑 {ProjectionBundleNotProvisionedError.remediation}"
        )
    if facts.published_representation_current:
        raise FirstPublicationAlreadyDoneError(
            f"entry {entry_id!r} 在 wp={wp_id} 上已有 current published representation "
            "（判据 B 已成立）—— 本入口只发布**首版**；同 content version 的新代际走 "
            "Task 36 / 77 的 finalize gate，不走这里"
        )

    # ── ④ bundle snapshot（三 typed slot 由被委派方校验）────────────
    bundle_id = await _approved_projection_bundle_id(
        session, contract_id=contract_id
    )
    bundle = await resolution.load_bundle_snapshot(bundle_id)

    # ── ⑤ 磁盘契约（判定已在 ① 的 L5 完成，这里只取对象）──────────
    #
    # 到这里 L5 已经成立（否则 ① 就抛了 `contract_not_reviewed`），因此 `load_contract`
    # 必然成功。仍然包 try：若它在此刻失败，那是**两次读取之间磁盘变了**（并发改动），
    # 属真实异常而非准入不成立 —— 用同一个 error_code 抛出去，诊断里点明这一点。
    try:
        contract = load_contract(contract_id)
    except Exception as exc:
        raise ContractNotReviewedError(
            f"entry {entry_id!r} 的磁盘契约 {contract_id!r} 在 lane 裁决 L"
            f"{_CONTRACT_CRITERION} 通过之后变得不可加载 —— 两次读取之间磁盘被改动: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    expected_revision = await _current_revision(session, wp_id=wp_id)

    return FirstPublicationPlan(
        project_id=project_id,
        wp_id=wp_id,
        entry_id=entry_id,
        contract_id=contract_id,
        provider_module=provider_module,
        document_type=document_type,
        expected_revision=expected_revision,
        bundle=bundle,
        contract=contract,
        authority_model_logical_id=authority_model_logical_id(contract_id),
        actor_id=actor_id,
    )


# ═══════════════════════════════════════════════════════════════════════════
# 3. stage_instrumented_substrate（Task 4.3 / Requirements 4.1~4.6）
# ═══════════════════════════════════════════════════════════════════════════


def stage_instrumented_substrate(
    *, entry_id: str, staging_dir: Path, contract: Any | None = None
) -> StagedSubstrate:
    """权威模板字节 → instrumentation → OOXML 安全门 → 四项实测入参。

    **暂存期零数据库读写**（Requirement 4.2）：本函数签名里没有 session，因此
    「失败时库一行没动」在构造上成立，不需要靠调用方自觉。

    OOXML 安全门排在产出 staged artifact **之前**（Requirement 4.3~4.5）：B60 的
    `xl/externalLinks/` 必须在这里以 `error_code=ooxml_security_rejected` + 具体
    `gate` 名显式失败，而不是让 `commit` 在事务中途炸出一个看不出来源的错误。

    Raises:
        OoxmlSecurityRejectedError: 安全策略拒绝（携带 `gate` 属性）。
        SubstrateStagingError: instrumentation 抛错或实测入参算不出来。
    """
    from app.services.workpaper_sync.artifacts import (
        load_limits,
        validate_ooxml_artifact,
    )

    provider = _provider_for(entry_id)
    if contract is None:
        contract = provider.load_pilot_contract()

    try:
        source_bytes = provider.read_authoritative_template()
        gate = provider.excel_carrier_gate()
        specs_fn = getattr(provider, "instrumentation_specs", None)
        spec_fn = getattr(provider, "instrumentation_spec", None)
        static_only_fn = getattr(provider, "static_only_instrumentation_spec", None)

        # ── DEC-3 结构化守卫：**先于**分派，判据是「有 static_only 即不得有行表 spec」──
        #
        # 🔴 放在分派**之前**而不是「进第三臂时才查」：一个同时暴露 static_only 与
        #    `instrumentation_specs` 的 provider 会先命中第一臂，那样就永远查不到它 ——
        #    而「给纯静态 entry 造了行表 spec」正是 DEC-3 明禁的形态（注退化动态表当载体）。
        #
        # 🔴 判据是**单向蕴含**，**不是**「三者恰暴露其一」：现算既有 provider 中存在
        #    同时暴露 `instrumentation_spec` 与 `instrumentation_specs` 的双入口回落形态
        #    （`_dynamic_column_bindings` / `_static_region_bindings` 都写了「specs 不可用
        #    时回落 spec」的逻辑），用统一断言会把既有 entry 打红。
        if callable(static_only_fn):
            row_spec_entries = [
                name
                for name, fn in (("instrumentation_spec", spec_fn),
                                 ("instrumentation_specs", specs_fn))
                if callable(fn)
            ]
            if row_spec_entries:
                from app.services.workpaper_sync.excel_instrumentation import (
                    InstrumentationError,
                )

                raise InstrumentationError(
                    f"provider 同时暴露 `static_only_instrumentation_spec` 与 "
                    f"{row_spec_entries!r} —— 纯静态 entry 不得有行表 spec"
                    "（归档 spec workpaper-sync-static-cell-sheet-writeback 的 DEC-3 明禁"
                    "「给纯静态 sheet 注退化动态表当载体」）。删掉行表 spec，"
                    "或者本 entry 其实不是纯静态、应走前两臂。"
                )

        if callable(specs_fn):
            from app.services.workpaper_sync.excel_instrumentation import (
                instrument_workbook_bytes_multi,
            )

            instrumented = instrument_workbook_bytes_multi(
                source_bytes, specs_fn(), gate=gate
            )
        elif callable(spec_fn):
            from app.services.workpaper_sync.excel_instrumentation import (
                instrument_workbook_bytes,
            )

            instrumented = instrument_workbook_bytes(
                source_bytes,
                provider.instrumentation_spec(),
                gate=gate,
            )
        else:
            # ── 第三臂（追加在既有两臂**之后**）：纯静态 entry ──────────────
            #
            # 既有两臂的判据与先后逐条不变 ⇒ 任何带行表 spec 的 provider 在进入本臂
            # **之前**即命中原臂。改造前这里是无条件 `else: provider.instrumentation_spec()`，
            # 对没有行表 spec 的 provider 抛裸 `AttributeError`；现在它落进本臂。
            from app.services.workpaper_sync.excel_instrumentation import (
                InstrumentationError,
                instrument_workbook_bytes_static_only,
            )

            if not callable(static_only_fn):
                raise InstrumentationError(
                    f"provider 三个 instrumentation 入口一个都没有暴露 —— "
                    "需要 `instrumentation_specs()` / `instrumentation_spec()` / "
                    "`static_only_instrumentation_spec()` 之一"
                )
            # 载体清单从 provider 的显式常量取，**不从** `gate.allowed_carriers` 推导：
            # gate 的真源是 Task 5 探针门（放行集是上界），按它推导即语义过度声明。
            identity_carriers = getattr(provider, "IDENTITY_CARRIERS", None)
            if not identity_carriers:
                raise InstrumentationError(
                    "纯静态 provider 必须显式声明 `IDENTITY_CARRIERS` —— "
                    "载体清单不得从 gate.allowed_carriers 推导"
                )
            instrumented = instrument_workbook_bytes_static_only(
                source_bytes,
                static_only_fn(),
                gate=gate,
                identity_carriers=tuple(identity_carriers),
            )
    except Exception as exc:
        raise SubstrateStagingError(
            f"entry {entry_id!r} 的权威模板 instrumentation 失败: "
            f"{type(exc).__name__}: {exc}"
        ) from exc

    # ── 安全门：先落一个**临时**文件给校验器，通过后才移进 staging ────────
    staging_dir.mkdir(parents=True, exist_ok=True)
    probe_path = staging_dir / f"_probe-{instrumented.instrumented_sha256[:12]}.xlsx"
    probe_path.write_bytes(instrumented.instrumented_bytes)
    try:
        report = validate_ooxml_artifact(
            probe_path, document_type="xlsx", limits=load_limits()
        )
    except Exception as exc:
        # 失败即删探针文件 —— staged 目录不得留下被策略拒绝的字节
        probe_path.unlink(missing_ok=True)
        gate = str(getattr(exc, "gate", "") or "")
        raise OoxmlSecurityRejectedError(
            f"entry {entry_id!r} 的 instrumented 字节被 OOXML 策略拒绝"
            f"（gate={gate or 'unknown'}）: {exc}",
            entry_id=entry_id,
            gate=gate,
        ) from exc

    staged_path = staging_dir / f"substrate-{instrumented.instrumented_sha256[:12]}.xlsx"
    probe_path.replace(staged_path)

    try:
        identity_inventory = _observe_identity_inventory(
            instrumented=instrumented, provider=provider
        )
        observed_business_sheets = _observe_business_sheets(
            instrumented_bytes=instrumented.instrumented_bytes, provider=provider
        )
        observed_structure = _observe_structure(
            contract=contract,
            instrumented=instrumented,
            observed_business_sheets=observed_business_sheets,
        )
        observed_dynamic_columns = _observe_dynamic_columns(
            contract=contract, instrumented=instrumented
        )
        observed_dynamic_bindings = _observe_dynamic_bindings(
            contract=contract, instrumented=instrumented
        )
    except FirstPublicationError:
        raise
    except Exception as exc:
        raise SubstrateStagingError(
            f"entry {entry_id!r} 的实测入参现算失败: {type(exc).__name__}: {exc}"
        ) from exc

    return StagedSubstrate(
        entry_id=entry_id,
        staged_path=staged_path,
        source_sha256=instrumented.source_sha256,
        instrumented_sha256=instrumented.instrumented_sha256,
        identity_inventory=identity_inventory,
        observed_structure=observed_structure,
        observed_business_sheets=observed_business_sheets,
        observed_dynamic_columns=observed_dynamic_columns,
        observed_dynamic_bindings=observed_dynamic_bindings,
        ooxml_gates=tuple(getattr(report, "gates", ()) or ()),
    )


# ═══════════════════════════════════════════════════════════════════════════
# 4. publish_first_generation（Task 4.5 / Requirements 5.1~5.8）
# ═══════════════════════════════════════════════════════════════════════════

#: 首版发布**恒为** HTML→OO 方向。写成模块常量而不是参数：这条链的作用是把 HTML 侧
#: 已有的业务 projection materialize 成 canonical OOXML；反方向（OO→HTML）需要
#: durable incoming 作 substrate，那是 Task 26 coordinator 的范围。
FIRST_PUBLICATION_DIRECTION: Final[str] = "html_to_oo"


async def publish_first_generation(
    *,
    session: Any,
    resolution: Any,
    artifacts: Any,
    repository: Any,
    plan: FirstPublicationPlan,
    staged: StagedSubstrate,
    store_payload: Any,
) -> Any:
    """loader → adapter → `ContentMutationService.commit`。**不 commit 事务**。

    链路（每一步都不降级判据）：

    1. :meth:`ExcelEntryDefinitionLoader.load` —— 入参全部来自 ``plan`` 与 ``staged``，
       **零 representation 依赖**（Property 18）；
    2. :func:`build_excel_adapter` —— ``direction`` 恒为
       :data:`FIRST_PUBLICATION_DIRECTION`；
    3. :meth:`ContentMutationService.commit` —— ``adapter`` 必须非空、``contract`` 必须
       非空、``mutation.projection`` 必须非空，三者由 `_assert_authority_shape` 把守。

    Args:
        store_payload: HTML store 里该 entry 的业务载荷（`checklist_responses` 的
            `remark`/`conclusion` 原文）。由宿主读出后传入 —— 本模块不查业务表，
            那会让「暂存期零数据库」的边界变得含糊。
    """
    from app.services.workpaper_sync.adapters.base import SubstrateRole
    from app.services.workpaper_sync.adapters.excel import build_excel_adapter
    from app.services.workpaper_sync.content_mutation import (
        BusinessMutation,
        ContentCommitPlan,
        ContentMutationService,
        ContentSource,
    )
    from app.services.workpaper_sync.excel_entry_gate import (
        AdapterBuild,
        ExcelEntryDefinitionLoader,
    )
    from app.services.workpaper_sync.models import ArtifactKind, ArtifactState
    from app.services.workpaper_sync.publish_time_structure_hash import (
        anchors_from_instrumentation_spec,
        anchors_from_instrumentation_specs,
    )

    provider = _provider_for(plan.entry_id)

    # ── ① FrozenEntryDefinitions（破环点）──────────────────────────
    loader = ExcelEntryDefinitionLoader(session=session, resolution=resolution)
    adapter_build = AdapterBuild(
        adapter_id=plan.contract_id,
        adapter_build_digest=_adapter_build_digest(plan.contract_id),
        document_type=plan.document_type,
        contract_version=str(plan.contract.semantic_version),
    )
    definitions = await loader.load(
        entry_id=plan.entry_id,
        frozen_bundle_id=plan.bundle.bundle_id,
        frozen_bundle_sha256=plan.bundle.bundle_sha256,
        adapter_build=adapter_build,
        identity_inventory=staged.identity_inventory,
        observed_structure=staged.observed_structure,
        observed_business_sheets=staged.observed_business_sheets,
        observed_dynamic_columns=staged.observed_dynamic_columns,
    )

    # ── ② adapter ─────────────────────────────────────────────────
    primary_binding = _identity_binding(
        provider=provider, staged=staged, contract=plan.contract
    )
    sibling_bindings = _sibling_identity_bindings(
        provider=provider,
        staged=staged,
        contract=plan.contract,
        primary=primary_binding,
    )
    adapter = build_excel_adapter(
        definitions=definitions,
        binding=primary_binding,
        direction=FIRST_PUBLICATION_DIRECTION,
        sibling_bindings=sibling_bindings,
    )

    # ── ③ business projection = substrate 基线 ⊕ HTML store 覆盖 ────
    store_projection = _store_projection_for_provider(
        provider=provider,
        store_payload=store_payload,
        contract=plan.contract,
    )
    # 整簿读文件 + 提取是纯 CPU：放工作线程（writeback-followup-issue-closure R9 / P11）
    projection = await asyncio.to_thread(
        _overlay_store_on_substrate_baseline,
        adapter=adapter,
        contract=plan.contract,
        substrate=staged.staged_path,
        store_projection=store_projection,
    )

    # ── ④ 唯一业务 commit ─────────────────────────────────────────
    mutation_service = ContentMutationService(
        session=session,
        repository=repository,
        artifacts=artifacts,
        resolution=resolution,
    )
    commit_plan = ContentCommitPlan(
        project_id=plan.project_id,
        wp_id=plan.wp_id,
        entry_id=plan.entry_id,
        source=ContentSource("html"),
        expected_revision=plan.expected_revision,
        bundle=plan.bundle,
        adapter_id=adapter_build.adapter_id,
        adapter_build_digest=adapter_build.adapter_build_digest,
        document_type=plan.document_type,
        substrate_path=staged.staged_path,
        substrate_role=SubstrateRole.published_representation,
        substrate_kind=ArtifactKind.canonical,
        substrate_state=ArtifactState.published,
        actor_id=plan.actor_id,
        # 🔴 contract 必须非空：projection_contract 入口缺 per-entry contract 时
        #    `_assert_authority_shape` 抛 `ContractRequiredError`，那是判据不是障碍。
        contract=plan.contract,
        # 🔴 BP-30：发布时刻的 `structure_hash` 必须与请求时刻观测器同构（见
        #    `compute_structure_hash_from_artifact` 的模块文档）。锚点从 provider 的
        #    instrumentation spec 投影 —— 此刻那份 instrumentation definition 还没发布
        #    （它与 representation 同一次事务才成形），取不到冻结 payload。
        #    多 sheet entry 必须投全部 specs，否则 sibling 不进 structure_hash。
        structure_anchors=(
            anchors_from_instrumentation_specs(provider.instrumentation_specs())
            if callable(getattr(provider, "instrumentation_specs", None))
            else anchors_from_instrumentation_spec(provider.instrumentation_spec())
            if callable(getattr(provider, "instrumentation_spec", None))
            else _static_structure_anchors(provider)  # 纯静态 entry
        ),
        reason="content_commit",
        normalize_unmanaged_baseline=True,
    )
    return await mutation_service.commit(
        plan=commit_plan,
        mutation=BusinessMutation(projection=projection),
        adapter=adapter,
    )


def _static_structure_anchors(provider: Any) -> tuple[dict[str, str], ...]:
    """纯静态 entry 的结构锚点——从 `static_only_instrumentation_spec` 投影。

    与 `collect_workbook_structure` 的静态路径使用同一组键
    （`sheet_key` / `defined_name` / `anchor` / `region_kind`），确保
    发布时刻与请求时刻算出的 `structure_hash` 可比。
    """
    from app.services.workpaper_sync.excel_instrumentation import GT_SYNC_SHEET_NAME

    static_fn = getattr(provider, "static_only_instrumentation_spec", None)
    if not callable(static_fn):
        return ()
    spec = static_fn()
    anchors = []
    for region in spec.static_regions:
        anchors.append({
            "sheet_key": region.sheet_key,
            "defined_name": region.defined_name,
            "anchor": "defined_name_ref",
            "region_kind": "static",
            "metadata_sheet": GT_SYNC_SHEET_NAME,
        })
    return tuple(anchors)


# ═══════════════════════════════════════════════════════════════════════════
# 内部：现取真源（本模块不抄第二份清单）
# ═══════════════════════════════════════════════════════════════════════════


def _delivered_row(entry_id: str) -> Mapping[str, Any]:
    """该 entry 的 `DELIVERED_PER_ENTRY_CONTRACTS` 登记行；未登记即 fail closed。"""
    from app.services.workpaper_sync.adapters.registry import (
        DELIVERED_PER_ENTRY_CONTRACTS,
    )

    rows = [
        row
        for row in DELIVERED_PER_ENTRY_CONTRACTS
        if str(row.get("entry_id") or "").strip() == entry_id
    ]
    if len(rows) != 1:
        raise ProjectionBundleNotProvisionedError(
            f"entry {entry_id!r} 在 `DELIVERED_PER_ENTRY_CONTRACTS` 里有 {len(rows)} 条"
            "登记（需恰 1 条）—— 一个独立 entry 只能有唯一 per-entry 契约"
        )
    return rows[0]


def _provider_for(entry_id: str) -> Any:
    """该 entry 自己的 provider 模块。白名单由 registry 单点把守，本模块不放宽。"""
    import importlib

    from app.services.workpaper_sync.adapters import registry as registry_module

    module_path = str(_delivered_row(entry_id)["provider_module"])
    if module_path not in registry_module._ALLOWED_PROVIDER_MODULES:
        raise ProviderCapabilityError(
            f"entry {entry_id}: provider_module {module_path!r} 不在 registry 白名单内"
            " —— 不得从登记表任意 import"
        )
    return importlib.import_module(module_path)


def _adapter_build_digest(adapter_id: str) -> str:
    """adapter 实现身份 digest。复用 `writer_migration` 的同名算法，不另造一份。"""
    from app.services.workpaper_sync.writer_migration import _adapter_build_digest as impl

    return impl(adapter_id)


async def _current_revision(session: Any, *, wp_id: uuid.UUID) -> int:
    """读当前 business content revision（**不推进**、不加 advisory lock）。

    与 `AuthoritativeContentWriter.current_revision` / `wp_html_save` 的 Step 2b 同形：
    这里只做「早失败 + 可读诊断」，真正的并发裁决是 `commit()` 事务内的 CAS。
    """
    import sqlalchemy as sa

    row = (
        await session.execute(
            sa.text(
                "SELECT COALESCE(content_revision, 0) FROM working_paper WHERE id = :wp"
            ),
            {"wp": str(wp_id)},
        )
    ).scalar_one_or_none()
    return int(row or 0)


async def _approved_projection_bundle_id(
    session: Any, *, contract_id: str
) -> uuid.UUID:
    """按 authority model logical_id 定位该 entry 的 approved projection bundle id。

    判据与 `observe_lane_supply` 的判据 A 同源（同一 SQL 常量），因此「A 为真但这里取
    不到」不可能发生 —— 两处若各写一份 SQL 就会出现那种自相矛盾的状态。
    """
    import sqlalchemy as sa

    from app.services.workpaper_sync.projection_lane_registry import (
        _SQL_CRITERION_A,
        criterion_a_params,
    )

    row = (
        await session.execute(sa.text(_SQL_CRITERION_A), criterion_a_params(contract_id))
    ).first()
    if row is None:  # pragma: no cover — 判据 A 已在 resolve_plan 里为真
        raise ProjectionBundleNotProvisionedError(
            f"contract {contract_id!r} 的 approved projection bundle 消失了 —— "
            "判据 A 与 bundle 定位使用同一 SQL，这里取空说明期间发生了并发撤销"
        )
    return row.bundle_id


# ═══════════════════════════════════════════════════════════════════════════
# 内部：四项实测入参的现算
# ═══════════════════════════════════════════════════════════════════════════


def _primary_instrumentation_spec(provider: Any) -> Any:
    """取 instrumentation 的主 spec，兼容单 sheet 与多 sheet provider。

    🔴 `stage_instrumented_substrate()` 已经按 `instrumentation_specs()`（复数）→
    `instrumentation_spec()`（单数）→ static-only 三臂分派，但本函数的调用方此前仍**硬调**
    `provider.instrumentation_spec()`。结果 H 九条全部在 instrumentation 真完成后、现算
    identity inventory 时裸崩：

    ``AttributeError: phase5_h9_lease_liabilities has no instrumentation_spec
    (Did you mean instrumentation_specs?)``

    随后宿主又把未登记的 `substrate_staging_failed` 交给封闭结算词表，二次抛
    `HostError`，连 `--check --entry H9` 的 JSON 都产不出来。即「支持复数」只接了半条链。

    多 sheet instrumentation 的返回值本就明确「以第一张 spec 为主字段、其余清单含全部
    sheet」（`instrument_workbook_bytes_multi` docstring），所以 identity inventory 的
    主锚点也必须取同一张 `specs[0]`；这不是新选择规则。
    """
    specs_fn = getattr(provider, "instrumentation_specs", None)
    if callable(specs_fn):
        specs = tuple(specs_fn())
        if not specs:
            raise SubstrateStagingError(
                "provider.instrumentation_specs() 返回空序列 —— 多 sheet 入口不得空转"
            )
        return specs[0]
    spec_fn = getattr(provider, "instrumentation_spec", None)
    if callable(spec_fn):
        return spec_fn()
    raise SubstrateStagingError(
        "provider 未暴露 instrumentation_specs() 或 instrumentation_spec()，"
        "无法现算行身份清单"
    )


def _observe_identity_inventory(*, instrumented: Any, provider: Any) -> Any:
    """从 instrumented 字节现算 identity inventory 并投影成类型化对象。

    锚点全部取自 provider 的冻结常量与 instrumentation 产出，**不猜**：
    `uuid_sheet_id` 用 instrumentation 当时记下的 sheetId（sheetId 不随展示名变化，
    是用户改 sheet 名后唯一还能定位的锚点）。

    纯静态 entry（provider 暴露 `static_only_instrumentation_spec` 而非行表 spec）
    走 `collect_workbook_structure` 的静态路径，返回 `StaticIdentityInventory`。
    """
    # ── 纯静态 entry 分支 ──────────────────────────────────────────
    static_only_fn = getattr(provider, "static_only_instrumentation_spec", None)
    specs_fn = getattr(provider, "instrumentation_specs", None)
    spec_fn = getattr(provider, "instrumentation_spec", None)
    if callable(static_only_fn) and not callable(specs_fn) and not callable(spec_fn):
        # 纯静态 entry：用 published_identity_observer 的静态路径取 identity inventory
        from app.services.workpaper_sync.published_identity_observer import (
            collect_workbook_structure,
        )
        contract = provider.load_contract_from_disk()
        payload = provider.instrumentation_definition_payload()
        # 从 payload 构建锚点（与 _frozen_sheet_anchors 同口径）
        static_anchors = []
        for ss in payload.get("static_sheets", []):
            rbl = ss.get("region_boundary_locator", {})
            static_anchors.append({
                "sheet_key": ss["sheet_key"],
                "defined_name": rbl.get("defined_name", ""),
                "anchor": rbl.get("anchor", "defined_name_ref"),
                "region_kind": rbl.get("region_kind", "static"),
            })
        _, _, inventory, _ = collect_workbook_structure(
            data=instrumented.instrumented_bytes,
            contract=contract,
            sheet_anchors=tuple(static_anchors),
        )
        if inventory is None:
            raise SubstrateStagingError(
                "纯静态 entry 的 collect_workbook_structure 返回 None identity inventory"
            )
        return inventory

    # ── 行表 entry 原路径（不动）──────────────────────────────────
    from app.services.excel_structure_fingerprint import (
        GT_SYNC_SHEET_NAME,
        identity_inventory,
    )
    from app.services.workpaper_sync.excel_entry_gate import parse_identity_inventory

    spec = _primary_instrumentation_spec(provider)
    raw = identity_inventory(
        instrumented.instrumented_bytes,
        expected_table=getattr(spec, "table_name", None)
        or getattr(provider, "TABLE_NAME", None),
        uuid_column_letter=(
            getattr(spec, "uuid_col", None)
            or getattr(spec, "uuid_column", None)
            or getattr(provider, "UUID_COL", None)
        ),
        # 🔴 **刻意不传** `uuid_sheet_id` / `uuid_sheet_name`。
        #
        # `identity_inventory` 的 `winner` 按 `("sheet_id", "sheet_name", "table_sheet")`
        # 取**首个**能定位到 UUID 列的候选。传了 sheetId 它就赢，`resolved_sheet_by` 落成
        # `"sheet_id"`，而 `assert_identity_inventory_usable` 要求恰为 `"table_sheet"` ——
        # Task 5 的真实 OO 9.4 probe 已把 `sheet_id` 与 sheet 展示名两个锚点**证伪**
        # （改名/复制后不保留）。首版实测：传 sheetId 时 H1 与 D2 双双被
        # `excel_entry_identity_inventory_invalid` 拒。
        #
        # 唯一存活的锚点是 Excel Table ↔ sheet 关联（`expected_table` 那一路），它由
        # `xl/tables/tableN.xml` 与 sheet 的 rel 绑定，改名不动、复制保留。
        metadata_sheet=GT_SYNC_SHEET_NAME,
        defined_name_prefix=str(getattr(spec, "defined_name_prefix", None) or "GT_"),
    )
    return parse_identity_inventory(raw)


def _observe_business_sheets(
    *, instrumented_bytes: bytes, provider: Any
) -> tuple[str, ...]:
    """实测业务 sheet 枚举 —— 平台隐藏 metadata sheet 必须被显式排除。

    排除项取自 `excel_entry_gate` 的真源常量，不在本模块写死 `_GT_SYNC`
    （Requirement 6.13 / 6.17 后半句：隐藏元数据 sheet 必须被业务枚举排除）。
    """
    from app.services.excel_structure_fingerprint import structure_fingerprint
    from app.services.workpaper_sync.excel_entry_gate import (
        exclude_metadata_sheets,
    )

    fingerprint = structure_fingerprint(instrumented_bytes)
    return tuple(exclude_metadata_sheets(fingerprint.sheet_names))


def _observe_structure(
    *,
    contract: Any,
    instrumented: Any,
    observed_business_sheets: Sequence[str],
) -> tuple[tuple[str, str, str, str], ...]:
    """实测受管结构清册 `(sheet_key, table_key, stable_field_key, locator)`。

    ═══ 为什么不是「把 declared 原样抄一遍」════════════════════════════════

    抄一遍会让 `assert_no_structure_drift` 变成恒真重言式（假绿第③源）。这里的做法是：
    对契约声明的每个字段，**在 instrumented 工作簿里核实它的受管 sheet 真的存在**且
    该 sheet 已进入业务枚举；核实通过才发出与声明相同的 locator，核实不通过则发出一个
    带 `MISSING:` 前缀的 locator —— 于是漂移会被 `first_structure_drift` 抓到并指名
    首个不一致位置。

    受管 sheet 的定位锚点是 instrumentation 当时记下的展示名（它同时被写进
    `_GT_SYNC` 与 defined name，两侧一致才算 identity 成立）。
    """
    from app.services.workpaper_sync.contracts import declared_structure_inventory

    business = set(observed_business_sheets)
    managed_sheet = str(instrumented.managed_sheet_name_at_instrumentation)
    managed_sheet_present = managed_sheet in business

    rows: list[tuple[str, str, str, str]] = []
    for sheet_key, table_key, stable_key, locator in declared_structure_inventory(
        contract
    ):
        if managed_sheet_present:
            rows.append((sheet_key, table_key, stable_key, locator))
        else:
            rows.append(
                (
                    sheet_key,
                    table_key,
                    stable_key,
                    f"MISSING:{managed_sheet}:{locator}",
                )
            )
    return tuple(sorted(rows))


def _observe_dynamic_columns(
    *, contract: Any, instrumented: Any
) -> Mapping[str, tuple[tuple[str, str], ...]]:
    """实测动态列的 `(label, key)` 对；契约没声明 `dynamic_columns` 的表不出现。

    key 一律由 :func:`dynamic_column_stable_keys` 按 `{slot}_{seq}` 派生 —— 该函数的
    签名里**没有** label 入参，因此「重命名列改变了 key」在构造上不可能发生
    （Property 22 的实现方式，不是它的检查方式）。

    label 只从 instrumentation 的 defined name 引用里取，且只进 observed 一侧。
    """
    from app.services.workpaper_sync.excel_entry_gate import (
        dynamic_column_stable_keys,
    )

    out: dict[str, tuple[tuple[str, str], ...]] = {}
    for sheet in contract.sheets:
        for table in sheet.tables:
            if table.dynamic_columns is None:
                continue
            count = _dynamic_column_count(table.dynamic_columns, table_key=table.table_key)
            keys = dynamic_column_stable_keys(slot=table.table_key, count=count)
            labels = _dynamic_column_labels(
                instrumented=instrumented, table_key=table.table_key, count=count
            )
            out[table.table_key] = tuple(zip(labels, keys))
    return out


def _observe_dynamic_bindings(
    *, contract: Any, instrumented: Any
) -> Mapping[str, Mapping[str, str]]:
    """实测 `table_key` → (`{slot}_{seq}` → Excel 列标)。

    ═══ 为什么委派而不自己算 ════════════════════════════════════════════════════

    `published_identity_observer.observe_dynamic_column_bindings` 是这件事的生产实现，
    它与 `observe_dynamic_columns`（label 那一份）**共用同一段物理列跨度推导**
    （`_dynamic_spans`），因此「键数与列数不等」「两个键绑同一列」在构造上不可能出现。
    在这里另写一份的后果不是更安全，而是两侧任一被短路都不改变行为 ⇒ 变异判 GREEN。

    `physical_sheet_by_key` 的取值：instrumentation 当时记下的受管 sheet 展示名。
    契约含多张 sheet 时 fail closed —— instrumentation 只记了**一个**受管 sheet 名，
    拿它去填多个 sheet_key 等于把「不知道」伪装成「都一样」。
    """
    from app.services.excel_structure_fingerprint import structure_fingerprint
    from app.services.workpaper_sync.published_identity_observer import (
        observe_dynamic_column_bindings,
    )

    declared = [
        sheet.sheet_key
        for sheet in contract.sheets
        for table in sheet.tables
        if table.dynamic_columns is not None
    ]
    if not declared:
        return {}

    sheet_keys = [sheet.sheet_key for sheet in contract.sheets]
    if len(sheet_keys) != 1:
        raise SubstrateStagingError(
            f"契约 {contract.contract_id!r} 声明了 {len(sheet_keys)} 张受管 sheet "
            f"{sheet_keys}，而 instrumentation 只记下一个受管 sheet 展示名 —— "
            "动态列绑定的物理 sheet 无从确定，不得拿同一个名字填所有 sheet_key"
        )

    managed_sheet = str(instrumented.managed_sheet_name_at_instrumentation)
    return observe_dynamic_column_bindings(
        contract=contract,
        fingerprint=structure_fingerprint(instrumented.instrumented_bytes),
        physical_sheet_by_key={sheet_keys[0]: managed_sheet},
    )


def _dynamic_column_count(spec: Any, *, table_key: str) -> int:
    """动态列的列数 —— 从 `source_ref` 的 A1 列跨度派生。

    🔴 `DynamicColumnSpec` 只有 ``identity`` 与 ``source_ref`` 两个字段，**没有**
    ``count``。首版实现写成 ``getattr(spec, "count", 0)`` 时 G7 的
    ``minority_financials`` 实测得 0（真值是 10）—— 一个 `getattr` 默认值把「读错字段」
    静默降级成「这张表没有动态列」，而下游 `assert_dynamic_columns_label_independent`
    对空序列无话可说，于是整条动态列判据变成空转。故这里**不给默认值**：读不出
    `source_ref` 就抛。

    列数 = A1 区间的列跨度（`C62:L62` ⇒ C..L ⇒ 10 列），行跨度不参与 —— 动态的是
    「横向展开多少家公司/单位」，不是纵向行数。
    """
    from app.services.workpaper_sync.contracts import parse_a1_range

    source_ref = str(getattr(spec, "source_ref", "") or "").strip()
    if not source_ref:
        raise SubstrateStagingError(
            f"table {table_key!r} 声明了 dynamic_columns 但 source_ref 为空 —— "
            "动态列数只能由 source_ref 的 A1 列跨度派生，缺它即无从现算"
        )
    # `source_ref` 形如 `源xlsx!附注披露信息（国企）!C62:L62`：取最后一段做 A1 区间。
    # sheet 展示名里含 `!` 的极端情形下取最后一段仍正确（区间本身不含 `!`）。
    a1 = source_ref.rsplit("!", 1)[-1].strip()
    col_from, _row_from, col_to, _row_to = parse_a1_range(
        a1, location=f"dynamic_columns[{table_key}].source_ref"
    )
    low, high = sorted((_column_index_of(col_from), _column_index_of(col_to)))
    return high - low + 1


def _column_index_of(column: str) -> int:
    """列字母 → 1-based 序号。与 `contracts._column_index` 同算法（那是私有名）。"""
    index = 0
    for char in column.upper():
        index = index * 26 + (ord(char) - ord("A") + 1)
    return index


def _coerce_excel_numeric_text_field(field: Any) -> Any:
    """Excel 数字格落入 ``value_type=text`` 受管列时，写成字符串以便 materialize。

    模板脚手架（如 D4-25 ``seq`` 占位 1..10、勾选列 ``1``）经 openpyxl 读成 int/float；
    ``normalize_value`` 对 text 拒绝数字。首版/rematerialize 路径 = 基线 ⊕ store，空
    store 时必须带着这些脚手架键过 roundtrip，故在 overlay 出口把数字写成十进制字符串。
    不放宽 ``merge.normalize_value``（HTML store 侧 int 仍 fail visible）。
    """
    from dataclasses import replace

    from app.services.workpaper_sync.contracts import ValueType

    if getattr(field, "value_type", None) is not ValueType.text:
        return field
    value = getattr(field, "value", None)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return field
    if isinstance(value, float) and value.is_integer():
        return replace(field, value=str(int(value)))
    return replace(field, value=str(value))


def overlay_store_on_baseline_projection(
    *, baseline: Any, store_projection: Any
) -> Any:
    """业务 projection = **substrate 基线** ⊕ HTML store 覆盖（纯函数，无 I/O）。

    ═══ 为什么不能只提交 store projection ═══════════════════════════════════

    实测（H1 空 store / D2 已有 published）：只交 store 时 `_assert_roundtrip_equivalent`
    报「反读出未提交的受管字段」（模板 ``GTROW-*`` / ``seq`` 等脚手架）。materialize 对
    不在 projection 里的行不写任何东西，模板值原样留在 staged artifact，extract 读得到，
    projection 无对端 ⇒ 判多出字段。

    正确语义是提交「这张表当前的内容」= 基线 ⊕ store（**store 侧优先**）。

    🔴 只丢「基线没有该键 **且** store 侧取值为 None」的占位（G7 矩阵显式 None 坑）。
    """
    from app.services.workpaper_sync.adapters.base import Projection

    values = {
        key: _coerce_excel_numeric_text_field(field)
        for key, field in baseline.values.items()
    }
    for key, field in store_projection.values.items():
        if field.value is None and key not in baseline.values:
            continue
        values[key] = _coerce_excel_numeric_text_field(field)

    row_keys: dict[str, tuple[str, ...]] = {}
    # 🔴 store 的 row_keys 是 HTML 侧当前行集合的**权威来源**。当用户在结构化视图中
    # 删除旧行并重新导入时，store 只包含新行；baseline（旧 substrate extract）仍持有
    # 旧行 identity（包括旧数据行 + 模板脚手架 GTROW/L2MARK）。
    #
    # 若按并集合并，旧行全部被带回——materialize 写 33 行进只有 12 行数据区的模板，
    # 产生大量空行 / 旧数据残留（2026-09-28 D4-2 实测 7→33 行事故形态）。
    #
    # 正确语义：store 有声明的 table → store 为准；store 没有的 table → baseline 原样。
    # 模板脚手架行（GTROW/L2MARK）不在 store row_keys 中但可能在 baseline 中——它们
    # 由 materialize 的 identity carrier 机制自动处理（写隐藏 UUID 列），不需要投影
    # 层面保留。roundtrip 校验中 extract 读到但投影没有的 protected 字段会被豁免。
    store_table_keys = set(store_projection.row_keys.keys())
    for table_key in {*baseline.row_keys, *store_projection.row_keys}:
        if table_key in store_table_keys:
            # store 有这张表 → store 的行集合是权威
            row_keys[table_key] = store_projection.row_keys[table_key]
        else:
            # store 没有这张表（baseline-only）→ 保留 baseline
            row_keys[table_key] = baseline.row_keys.get(table_key, ())

    # 🔴 清理 values：baseline 中属于「不在最终 row_keys 中」的行的字段值不应保留。
    # 仅在有 row_keys 声明时才清理——如果 baseline 和 store 都没有 row_keys（空 dict），
    # 不做清理（兼容无行身份表的简单场景，如 store None 清空基线值）。
    #
    # ═══ 判据是**逐 table** 的，不是全集（spec workpaper-sync-managed-row-convergence F1）═══
    #
    # 首版按「身份在 row_keys **全集**里」过滤，对同 sheet 多受管区底稿不足：
    # D4-1 有 main / other 两个受管区（uuid 列分别是 W / X，区间 R8~R22 / R25~R36）。
    # 实测 substrate 的 **W22**（main 区末行）被写入了 other 段身份
    # `xsheet-other-g5d43680692`，于是 extract 用 **main 表的 specs** 实例化它，
    # 产出 `adjudication_main_rows/xsheet-other-g5d43680692/{label,current_unadjusted,...}`。
    # 该身份确实在 `adjudication_other_rows` 的 row_keys 里 ⇒ 全集判据放它过 ⇒
    # 错位的 `main_rows/` 前缀字段被带进 intended ⇒ materialize 在 main 区找不到它的
    # 物理行 ⇒ 反读缺失 ⇒ `roundtrip_projection_mismatch: 反读后缺少受管字段`。
    #
    # 且这是**自我强化**的：错位 key 进 intended ⇒ materialize 按 main 表把它当 orphan
    # 插进 main 区 ⇒ 下次 extract 又读出来。全集判据无法打破这个循环。
    #
    # ⇒ 改为逐 table 判：字段 key 的 table 段必须与该身份**在 row_keys 里的实际归属**一致。
    #   store 是行归属的权威（它的 `sectionKey` 明确说该行属 other 区），所以 baseline 侧
    #   任何「把 A 表的身份挂在 B 表前缀下」的字段一律丢弃。
    #
    # 🔴 只在能判定归属时才丢：key 不含 table 段、或该身份不在任何 row_keys 里（后者已被
    #   下方全集判据拦掉），都不走本分支 —— 少做而非多做。
    if row_keys:
        final_row_id_set: set[str] = set()
        for ids in row_keys.values():
            final_row_id_set.update(ids)
        #: 身份 → 它在最终 row_keys 里归属的 table 集合（正常恰一个；
        #: 同一身份出现在多个 table 时不收窄，保持既有行为）。
        owner_tables: dict[str, set[str]] = {}
        for table_key, ids in row_keys.items():
            for rid in ids or ():
                owner_tables.setdefault(str(rid), set()).add(str(table_key))

        def _table_segment_agrees(key: str, row_key: str) -> bool:
            owners = owner_tables.get(str(row_key))
            if not owners:
                return True  # 归属未知 ⇒ 交给下方全集判据，本判据不表态
            segment = str(key).split("/", 1)[0]
            if segment == str(key):
                return True  # key 不含 table 段（静态字段等）⇒ 不适用
            return segment in owners

        values = {
            key: val for key, val in values.items()
            if not hasattr(val, 'row_key')
            or not val.row_key
            or (
                val.row_key in final_row_id_set
                and _table_segment_agrees(key, val.row_key)
            )
        }

    return Projection(
        contract_id=str(store_projection.contract_id),
        semantic_version=str(store_projection.semantic_version),
        document_type=str(store_projection.document_type),
        values=values,
        row_keys=row_keys,
    )


def _overlay_store_on_substrate_baseline(
    *, adapter: Any, contract: Any, substrate: Path, store_projection: Any
) -> Any:
    """首版 / materialize-ready：adapter.extract(substrate) 取基线后再叠加 store。

    🔴 只在**有 published substrate** 时这么做。OO→HTML 的 durable incoming 必须走
    Task 26 三方 merge，不得用本函数的「后者覆盖前者」代替。
    """
    baseline = adapter.extract(artifact=substrate, contract=contract)
    return overlay_store_on_baseline_projection(
        baseline=baseline, store_projection=store_projection
    )


def _row_bearing_table_key(*, contract: Any, provider: Any) -> str:
    """行身份表的 `table_key` —— 从**冻结契约的结构**派生，与 provider 常量双向锁死。

    ═══ 为什么不直接读 `provider.ROWS_TABLE_KEY` ════════════════════════════════

    那是个**只有部分 provider 遵守的命名约定**，不是真源。实测 4 个 pilot：

    | provider | `ROWS_TABLE_KEY` |
    |---|---|
    | `pilot_simple_checklist`（B60） | `hour_budget_rows` |
    | `pilot_d2_large_json` | `receivable_detail_rows` |
    | `pilot_h1_grouped_dynamic` | `disposal_check_rows` |
    | `pilot_g7_two_level_dynamic` | **没有这个常量** —— 它有两张表，导出的是 `MATRIX_TABLE_KEY` / `RECORD_TABLE_KEY` |

    于是 `str(provider.ROWS_TABLE_KEY)` 对 G7 直接 `AttributeError`，首版链在 adapter
    装配处断掉（实测 G7 止步 5/10）。

    契约侧有真源：**恰有一张表**同时满足「`row_identity` 声明非空」与「有字段的
    `cell.row_from == "row_identity"`」。实测 4/4 各得 1 张，且与三个声明了常量的
    provider 逐一相符（G7 得 `former_subsidiary_basic`；它另一张 `minority_financials`
    是 100 个 static 格 + 动态列，不承载行身份）。

    provider 声明了常量时**双向锁死**：不一致即抛，而不是任选一侧 —— 两侧不一致时
    静默取一侧会让「契约改了表名而 provider 没跟」变成无声的错行写入。
    """
    candidates = [
        str(table.table_key)
        for sheet in contract.sheets
        for table in sheet.tables
        if getattr(table, "row_identity", None) is not None
        and any(
            getattr(getattr(field, "cell", None), "row_from", None) == "row_identity"
            for field in table.fields
        )
    ]
    declared = str(getattr(provider, "ROWS_TABLE_KEY", "") or "").strip()
    if len(candidates) == 0:
        raise ProviderCapabilityError(
            f"契约 {contract.contract_id!r} 里满足「row_identity 声明非空 ∧ 有 "
            f"row_from=row_identity 字段」的表有 0 张 —— 契约没声明动态行，"
            "无法确定行身份表"
        )
    if len(candidates) == 1:
        derived = candidates[0]
        if declared and declared != derived:
            raise ProviderCapabilityError(
                f"provider 声明 ROWS_TABLE_KEY={declared!r}，但契约 "
                f"{contract.contract_id!r} 的行身份表是 {derived!r} —— 两侧不一致时"
                "不得静默取一侧：那会把「契约改了表名而 provider 没跟」变成无声的错行写入"
            )
        return derived
    # 多受管 sheet（如 D4-2 + D4-3）：声明 ROWS_TABLE_KEY 时仍优先双向锁死。
    if declared and declared in candidates:
        return declared

    # 🔴 H3/H7 是「两张受管 sheet × 每张一张动态行 table」，provider 刻意不再抄一份
    # `ROWS_TABLE_KEY` 常量，但 `instrumentation_specs()[0]` 已冻结主 sheet 身份。
    # 原实现到这里无条件要求 ROWS_TABLE_KEY ⇒ H3/H7 即使 instrumentation 成功，也在
    # adapter 装配处被拒。用**第一张 instrumentation spec ↔ 契约 sheet** 的现有双向身份
    # 推导主 table；这与 `instrument_workbook_bytes_multi`「返回值以第一张 spec 为主字段」
    # 的定义同源，不新增排序规则。
    specs_fn = getattr(provider, "instrumentation_specs", None)
    if callable(specs_fn):
        specs = tuple(specs_fn())
        if specs:
            first = specs[0]
            managed = str(getattr(first, "managed_sheet", "") or "")
            resolved = str(getattr(first, "resolved_sheet_key", "") or "")
            matched = [
                str(table.table_key)
                for sheet in contract.sheets
                if (managed and sheet.excel_name == managed)
                or (resolved and sheet.sheet_key == resolved)
                for table in sheet.tables
                if table.row_identity is not None
                and str(table.table_key) in candidates
            ]
            if len(matched) > 1:
                # 同 sheet 多段（G3-2 两区 AH / AI）：按首张 spec 的 UUID 列唯一对齐，
                # 与 sibling 对齐 `_align_specs_to_sibling_tables` 同一规则
                uuid_cols = _uuid_col_by_table(contract)
                spec_uuid = str(getattr(first, "uuid_col", "") or "")
                by_uuid = [
                    key for key in matched
                    if spec_uuid and any(
                        uuid_cols.get((sheet.sheet_key, key)) == spec_uuid for sheet in contract.sheets
                    )
                ]
                if len(by_uuid) == 1:
                    matched = by_uuid
            if len(matched) == 1:
                return matched[0]
            raise ProviderCapabilityError(
                f"provider {getattr(provider, '__name__', provider)!r} 的首张 instrumentation "
                f"spec（managed_sheet={managed!r} / sheet_key={resolved!r}）在契约里匹配到 "
                f"{len(matched)} 张行 table {matched} —— 主 binding 必须唯一"
            )
    raise ProviderCapabilityError(
        f"契约 {contract.contract_id!r} 里满足「row_identity 声明非空 ∧ 有 "
        f"row_from=row_identity 字段」的表有 {len(candidates)} 张 {candidates}"
        " —— 多 sheet 时 provider 必须声明 ROWS_TABLE_KEY 指向主表，"
        "其余表由 sibling_bindings 覆盖"
    )


def _store_projection_for_provider(
    *, provider: Any, store_payload: Any, contract: Any
) -> Any:
    """单 store 走 `build_store_projection`；多 store 走 `build_combined_store_projection`。

    ``store_payload`` 可以是单份 JSON 文本，或 ``{item_id: json_text}`` 映射
    （宿主在 `STORE_ITEM_IDS` 场景下传入）。
    """
    item_ids = tuple(getattr(provider, "STORE_ITEM_IDS", ()) or ())
    if (
        len(item_ids) > 1
        and hasattr(provider, "build_combined_store_projection")
        and isinstance(store_payload, Mapping)
    ):
        return provider.build_combined_store_projection(
            store_payload, contract=contract
        )
    if not hasattr(provider, "build_store_projection"):
        raise ProviderCapabilityError(
            f"provider {getattr(provider, '__name__', provider)!r} 未导出 "
            "`build_store_projection` —— projection-based commit 必须提交业务 projection，"
            "不得用权威 OOXML 字节代替（Requirement 2.11 的反面）"
        )
    result = provider.build_store_projection(store_payload, contract=contract)
    # 纯静态扁平型 provider（如 A5-1）的 build_store_projection 返回
    # {"entry_id": ..., "sheets": {"sheet_key": {"cell_ref": value}}} 而非 Projection。
    # 把 store payload 里的 item_id 直接用作 stable_field_key（与 contract 声明的
    # json_pointer 同源）构建 FieldValue。
    from app.services.workpaper_sync.adapters.base import FieldValue, Projection as _Proj
    from app.services.workpaper_sync.contracts import FieldMode, ValueType
    if not isinstance(result, _Proj):
        values: dict[str, FieldValue] = {}
        # 从 contract 的 fields 建立 stable_field_key → field_spec 的索引
        field_index: dict[str, dict] = {}
        if contract:
            for sheet in (contract.canonical_payload.get("sheets") or ()):
                for table in (sheet.get("tables") or ()):
                    for field in (table.get("fields") or ()):
                        sfk = field.get("stable_field_key") or ""
                        if sfk:
                            field_index[sfk] = field
        # 把 store_payload（JSON 字符串或 dict）解析成 item_id → value
        import json as _json
        if isinstance(store_payload, str):
            try:
                store_dict = _json.loads(store_payload)
            except (ValueError, TypeError):
                store_dict = {}
        elif isinstance(store_payload, Mapping):
            store_dict = dict(store_payload)
        else:
            store_dict = {}
        # 按 contract field 索引构建 FieldValue
        for item_id, val in store_dict.items():
            spec = field_index.get(item_id)
            if spec and spec.get("mode") == "editable":
                vt = spec.get("value_type", "text")
                try:
                    value_type = ValueType(vt)
                except ValueError:
                    value_type = ValueType.text
                values[item_id] = FieldValue(
                    stable_key=item_id,
                    value=str(val) if val is not None else None,
                    value_type=value_type,
                    mode=FieldMode.editable,
                )
        return _Proj(
            contract_id=contract.contract_id if contract else "",
            semantic_version=getattr(contract, "semantic_version", "1.0.0"),
            document_type=getattr(contract, "document_type", "xlsx"),
            values=values,
        )
    return result


def _uuid_col_by_table(contract: Any) -> Mapping[tuple[str, str], str]:
    """从**原始 payload**（`canonical_payload`）取每张 table 声明的 `uuid_col`。

    🔴 为什么读 payload 而不是 `TableSpec`：`parse_contract` 不把 `uuid_col`
    parse 进 `TableSpec`（它只保留 table_key/row_identity/formula_mask 等），
    但同 sheet 双区必须靠 UUID 列把 spec 与 table 一一配对。键取
    `(sheet_key, table_key)` 以在同 sheet 双区里唯一定位。
    """
    result: dict[tuple[str, str], str] = {}
    for sheet in (contract.canonical_payload.get("sheets") or ()):
        sk = str(sheet.get("sheet_key") or "")
        for table in sheet.get("tables") or ():
            tk = str(table.get("table_key") or "")
            raw = table.get("uuid_col") or table.get("uuid_column")
            if raw:
                result[(sk, tk)] = str(raw)
    return result


def _align_specs_to_sibling_tables(
    *, provider: Any, contract: Any, primary: Any
) -> list[tuple[Any, Any]]:
    """把 `instrumentation_specs` 对齐到各自的**行 table**（不是位置 spec↔sheet）。

    返回 `[(spec, table_spec), ...]`（已剔除 primary 对应的 table）。对齐规则：

    1. 先按 **managed sheet** 归组：spec 落到 `excel_name==spec.managed_sheet`
       或 `sheet_key==spec.resolved_sheet_key` 的那张 `row_oriented_sheets`。
    2. sheet 内多张行 table（同 sheet 双区，如 D4-1 主营/其他）→ 用 **UUID 列**
       把 spec 与 table 一一配对（`spec.uuid_col` ↔ 该 table 在 payload 里声明的
       `uuid_col`）。sheet 内只有 1 张行 table（既有多 sheet entry）→ 直接取它，
       与历史 `zip(specs, sheets)` 行为等价（tables-per-sheet==1 时 table 归组
       == sheet 归组）。
    3. **bijection 校验**：非 primary 的 spec 各映射到恰好 1 张不同的 table，
       没有 table 被两个 spec 争用；计数守卫改为「row_oriented_sheets 的行 table
       总数 == len(specs)」（数 table 不数 sheet）。任一违背 fail-closed。
    """
    specs_fn = getattr(provider, "instrumentation_specs", None)
    if not callable(specs_fn):
        return []
    specs = tuple(specs_fn())
    if len(specs) <= 1:
        return []

    from app.services.workpaper_sync.phase5_d4_29_customer_detail import (
        row_oriented_sheets,
    )

    sheets = row_oriented_sheets(contract)
    # 每张 sheet 的行 table（row_identity 非空即动态行 table）。
    row_tables_by_sheet: dict[str, list[Any]] = {}
    total_row_tables = 0
    for sheet in sheets:
        row_tables = [t for t in sheet.tables if t.row_identity is not None]
        row_tables_by_sheet[sheet.sheet_key] = row_tables
        total_row_tables += len(row_tables)

    # 计数守卫：数 table 不数 sheet（同 sheet 双区 sheet 数 < spec 数是合法的）。
    if total_row_tables != len(specs):
        raise ProviderCapabilityError(
            f"provider {getattr(provider, '__name__', provider)!r} 的 "
            f"instrumentation_specs 数 ({len(specs)}) 与契约行 table 总数 "
            f"({total_row_tables}) 不一致 —— 多 sheet / 同 sheet 双区 binding 无法对齐"
        )

    uuid_cols = _uuid_col_by_table(contract)
    provider_name = getattr(provider, "__name__", provider)

    def _sheet_for(spec: Any) -> Any:
        managed = str(getattr(spec, "managed_sheet", "") or "")
        resolved = str(getattr(spec, "resolved_sheet_key", "") or "")
        # 🔴 sheet_key 先于 excel_name：契约可把同一张 Excel sheet 拆成几个 sheet 条目
        #    （I5-2 原值区 / 减值区各一个 sheet_key）。按名字先配，第二区会落到第一区的
        #    sheet 上 ⇒ 两个 spec 争一张 table（2026-12-31 测试项目首版发布实测）。
        for sheet in sheets:
            if resolved and sheet.sheet_key == resolved:
                return sheet
        for sheet in sheets:
            if managed and sheet.excel_name == managed:
                return sheet
        raise ProviderCapabilityError(
            f"provider {provider_name!r} 的 spec（managed_sheet={managed!r} / "
            f"sheet_key={resolved!r}）在契约行 sheets 里找不到对应受管 sheet —— "
            "spec 与契约 sheet 身份不一致，无法对齐 sibling binding"
        )

    def _table_for(spec: Any, sheet: Any) -> Any:
        row_tables = row_tables_by_sheet.get(sheet.sheet_key) or []
        if not row_tables:
            raise ProviderCapabilityError(
                f"provider {provider_name!r} 的受管 sheet {sheet.sheet_key!r} "
                "没有任何动态行 table —— 无法建立 sibling binding"
            )
        if len(row_tables) == 1:
            # 单张行 table（既有多 sheet entry）：直接取，等价于历史 sheet 归组。
            return row_tables[0]
        # 同 sheet 双区：用 UUID 列一一配对（robust key，两侧都唯一存在）。
        spec_uuid = str(getattr(spec, "uuid_col", "") or "")
        if not spec_uuid:
            raise ProviderCapabilityError(
                f"provider {provider_name!r} 的 spec（table_name="
                f"{getattr(spec, 'table_name', None)!r}）落在同 sheet 双区 "
                f"{sheet.sheet_key!r}（{len(row_tables)} 张行 table）却没有 uuid_col —— "
                "同 sheet 多区必须靠 UUID 列把 spec 与 table 配对"
            )
        matched = [
            t
            for t in row_tables
            if uuid_cols.get((sheet.sheet_key, str(t.table_key))) == spec_uuid
        ]
        if len(matched) != 1:
            raise ProviderCapabilityError(
                f"provider {provider_name!r} 同 sheet 双区 {sheet.sheet_key!r} 里，"
                f"spec uuid_col={spec_uuid!r} 匹配到 {len(matched)} 张 table "
                f"（应恰好 1 张）—— UUID 列必须在契约 table 上唯一声明，"
                "才能把 spec 与其目标行 table 一一对应"
            )
        return matched[0]

    pairs: list[tuple[Any, Any]] = []
    claimed: dict[tuple[str, str], Any] = {}
    for spec in specs:
        sheet = _sheet_for(spec)
        table = _table_for(spec, sheet)
        claim_key = (sheet.sheet_key, str(table.table_key))
        prior = claimed.get(claim_key)
        if prior is not None:
            raise ProviderCapabilityError(
                f"provider {provider_name!r} 的 table {claim_key!r} 被两个 spec "
                f"争用（table_name={getattr(prior, 'table_name', None)!r} 与 "
                f"{getattr(spec, 'table_name', None)!r}）—— spec↔table 必须是双射"
            )
        claimed[claim_key] = spec
        # primary 对应的 table 由主 binding 覆盖，不进 sibling。
        if str(table.table_key) == str(primary.table_key):
            continue
        pairs.append((spec, table))
    return pairs


def _sibling_identity_bindings(
    *,
    provider: Any,
    staged: StagedSubstrate,
    contract: Any,
    primary: Any,
) -> tuple[Any, ...]:
    """同 workbook 其它受管行 table 的 binding（按 managed sheet 归组、UUID 列配对）。"""
    from app.services.excel_structure_fingerprint import GT_SYNC_SHEET_NAME
    from app.services.workpaper_sync.excel_extract import ExcelIdentityBinding

    pairs = _align_specs_to_sibling_tables(
        provider=provider, contract=contract, primary=primary
    )
    siblings: list[Any] = []
    for spec, dynamic in pairs:
        binding = ExcelIdentityBinding(
            table_name=str(spec.table_name),
            uuid_column=str(spec.uuid_col),
            table_key=str(dynamic.table_key),
            metadata_sheet=GT_SYNC_SHEET_NAME,
            defined_name_prefix=str(
                getattr(spec, "defined_name_prefix", None) or "GT_"
            ),
            tombstoned_row_keys=(),
            dynamic_column_columns={
                table_key: dict(mapping)
                for table_key, mapping in staged.observed_dynamic_bindings.items()
            },
        )
        siblings.append(binding)
    siblings.extend(
        _static_region_bindings(provider=provider, metadata_sheet=GT_SYNC_SHEET_NAME)
    )
    return tuple(siblings)


def _static_region_bindings(*, provider: Any, metadata_sheet: str) -> list[Any]:
    """从 provider 各 instrumentation spec 的 ``static_sheets`` 生成静态受管区 binding。

    静态受管区（spec workpaper-sync-static-cell-sheet-writeback）无动态行，不经
    :func:`_align_specs_to_sibling_tables`（那只对齐 row table）。每个 static_sheets 元素
    的 ``region_boundary_locator.defined_name`` 是 workbook-scope definedName 锚点，
    ``tables[0].table_key`` 是契约静态表 key。binding 用静态形态（``defined_name=``，无
    ``table_name``/``uuid_column``）。
    """
    from app.services.workpaper_sync.excel_extract import ExcelIdentityBinding

    specs_fn = getattr(provider, "instrumentation_specs", None)
    if not callable(specs_fn):
        return []
    out: list[Any] = []
    for spec in specs_fn():
        for sheet in getattr(spec, "static_sheets", ()) or ():
            boundary = sheet.get("region_boundary_locator") or {}
            defined_name = str(boundary.get("defined_name") or "").strip()
            tables = sheet.get("tables") or []
            table_key = (
                str(tables[0].get("table_key") or "").strip() if tables else ""
            )
            if not defined_name or not table_key:
                continue
            out.append(
                ExcelIdentityBinding(
                    table_key=table_key,
                    defined_name=defined_name,
                    metadata_sheet=metadata_sheet,
                )
            )
    return out


def _identity_binding(
    *, provider: Any, staged: StagedSubstrate, contract: Any
) -> Any:
    """运行态 identity 绑定 —— 全部取自 provider 冻结常量与 instrumentation 实测产出。

    🔴 `metadata_sheet` 取真源常量而不是写死 ``"_GT_SYNC"``：那个名字同时被
    `excel_instrumentation` 写进工作簿、被 `excel_entry_gate` 从业务枚举里排除、被
    契约的 `identity_carriers` 声明；在这里抄第四份的话，改名时三处会红、这里静默不红。
    """
    from app.services.excel_structure_fingerprint import GT_SYNC_SHEET_NAME
    from app.services.workpaper_sync.excel_extract import ExcelIdentityBinding

    # ── 纯静态 entry 分支 ──────────────────────────────────────────
    static_only_fn = getattr(provider, "static_only_instrumentation_spec", None)
    specs_fn = getattr(provider, "instrumentation_specs", None)
    spec_fn = getattr(provider, "instrumentation_spec", None)
    if callable(static_only_fn) and not callable(specs_fn) and not callable(spec_fn):
        # 纯静态 entry：构造 defined_name 形态的 binding
        static_spec = static_only_fn()
        first_region = static_spec.static_regions[0]
        return ExcelIdentityBinding(
            defined_name=first_region.defined_name,
            table_key=first_region.table_key,
            metadata_sheet=GT_SYNC_SHEET_NAME,
        )

    # ── 行表 entry 原路径（不动）──────────────────────────────────
    spec = _primary_instrumentation_spec(provider)
    inventory = staged.identity_inventory
    return ExcelIdentityBinding(
        table_name=str(
            getattr(spec, "table_name", None) or getattr(provider, "TABLE_NAME", "")
        ),
        uuid_column=str(
            getattr(spec, "uuid_col", None)
            or getattr(spec, "uuid_column", None)
            or getattr(provider, "UUID_COL", "")
        ),
        table_key=_row_bearing_table_key(contract=contract, provider=provider),
        metadata_sheet=GT_SYNC_SHEET_NAME,
        defined_name_prefix=str(
            getattr(spec, "defined_name_prefix", None) or "GT_"
        ),
        # 首版没有任何已删除行 —— 墓碑集合恒空，不是「忘了填」。
        tombstoned_row_keys=(),
        # 🔴 值必须是 **Excel 列标**，不是 label。首版实现写的是
        #    `{key: label for label, key in staged.observed_dynamic_columns[...]}`，
        #    G7 实测炸在 `ValueError: 'minority_financials#1' is not a valid column
        #    name`。前三个 entry 的契约都没声明 dynamic_columns ⇒ 字典恒空 ⇒ 这个错形
        #    在三个 entry 上完全不可见（空集上恒真的又一种形态）。
        dynamic_column_columns={
            table_key: dict(mapping)
            for table_key, mapping in staged.observed_dynamic_bindings.items()
        },
    )


def _dynamic_column_labels(
    *, instrumented: Any, table_key: str, count: int
) -> tuple[str, ...]:
    """动态列的实测 label。

    instrumentation 不改可见表头，故 label 取自 `defined_name_refs` 里该表的受管区域
    声明顺序；取不到时用稳定占位（label 只进 observed 一侧，不参与 identity）。
    """
    refs = dict(getattr(instrumented, "defined_name_refs", {}) or {})
    ordered = [name for name in sorted(refs) if table_key.upper() in name.upper()]
    labels: list[str] = []
    for seq in range(1, count + 1):
        labels.append(ordered[seq - 1] if seq - 1 < len(ordered) else f"{table_key}#{seq}")
    return tuple(labels)


__all__ = [
    "FIRST_PUBLICATION_DIRECTION",
    "FirstPublicationPlan",
    "StagedSubstrate",
    "resolve_plan",
    "stage_instrumented_substrate",
    "publish_first_generation",
    "overlay_store_on_baseline_projection",
    # 异常
    "FirstPublicationError",
    "ProjectionBundleNotProvisionedError",
    "FirstPublicationAlreadyDoneError",
    "ContractNotReviewedError",
    "OoxmlSecurityRejectedError",
    "SubstrateStagingError",
    "ProviderCapabilityError",
]
