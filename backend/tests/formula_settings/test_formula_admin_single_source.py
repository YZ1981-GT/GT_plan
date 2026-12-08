"""admin 判定单一真源守卫（spec 收口，2026-12-06）。

修的是什么
----------
公式域曾有**两处独立的 admin 判定**：

* ``formula_settings/permissions.py::can_edit_global`` ——
  被 ``routers/formula_settings.py``（``_is_admin``）与 ``routers/consol_note_formulas.py`` 使用；
* ``formula_settings/template_access.py::is_admin`` ——
  被 ``Viewer.admin`` 与 ``get_managed`` 使用。

两者逻辑等价但各自一份代码（第二处多处理了 ``role is None``）。这正是仓库反复踩过的
「同一判据写了两份、变异只改一份守卫照绿」形态（见 memory 中「同一判据写了两份」教训）。
一旦有人只改一处（例如把 ``admin`` 改成 ``admin or partner``），另一条链路的口径就静默分叉：
模板管理放开而全局发布没放开（或反之），而且没有任何测试会红。

修法：``can_edit_global`` 改为委托 ``template_access.is_admin``，后者成为唯一实现。

本守卫的三条判据
----------------
1. **逐值相等**：对每一种 UserRole 取值（枚举 / 字符串 / None / 大小写变体 / 未知值），
   两函数结果必须相同。
2. **委托关系**：``can_edit_global`` 的实现体内必须真的调用 ``is_admin``
   （用 AST 检查 —— 文本匹配会被 docstring 骗过：docstring 里出现 ``is_admin`` 字样
   不代表真的调用它，这是 memory 里「注释正反两向都会骗过扫描器」的同一纪律）。
3. **变异证明**：把 ``is_admin`` 改成恒 False，``can_edit_global`` 必须跟着变 False
   （证明它不是在用自己的一份旧逻辑）。
"""
from __future__ import annotations

import ast
import enum
import inspect
from pathlib import Path

import pytest

from app.services.formula_settings.permissions import can_edit_global
from app.services.formula_settings.template_access import is_admin


class _FakeUser:
    """最小 User 替身：只带 role 属性（两函数都只读它）。"""

    def __init__(self, role):  # type: ignore[no-untyped-def]
        self.role = role


class _StubRole(str, enum.Enum):
    admin = "admin"
    partner = "partner"


#: 覆盖枚举 / 字符串 / None / 大小写 / 空白 / 未知值 / role 缺失
ROLE_CASES = [
    pytest.param(_StubRole.admin, id="enum-admin"),
    pytest.param(_StubRole.partner, id="enum-partner"),
    pytest.param("admin", id="str-admin"),
    pytest.param("partner", id="str-partner"),
    pytest.param("ADMIN", id="str-upper"),
    pytest.param(" admin ", id="str-padded"),
    pytest.param("", id="str-empty"),
    pytest.param(None, id="none"),
    pytest.param("signing_partner", id="str-signing-partner"),
    pytest.param(123, id="int-weird"),
]


class TestBothFunctionsAgree:
    """判据 1：逐值相等。"""

    @pytest.mark.parametrize("role", ROLE_CASES)
    def test_same_verdict(self, role) -> None:  # type: ignore[no-untyped-def]
        user = _FakeUser(role)
        assert can_edit_global(user) == is_admin(user), (
            f"两处 admin 判定分叉：role={role!r} "
            f"can_edit_global={can_edit_global(user)} is_admin={is_admin(user)}"
        )

    def test_user_without_role_attribute(self) -> None:
        """role 属性缺失：两函数都必须非 admin（不得抛 AttributeError）。"""

        class _Bare:
            pass

        user = _Bare()
        assert can_edit_global(user) is False
        assert is_admin(user) is False

    def test_real_admin_value_true(self) -> None:
        assert can_edit_global(_FakeUser("admin")) is True
        assert is_admin(_FakeUser("admin")) is True


class TestCanEditGlobalDelegates:
    """判据 2：AST 检查 can_edit_global 真的调用 is_admin。"""

    def test_ast_calls_is_admin(self) -> None:
        src = inspect.getsource(can_edit_global)
        tree = ast.parse(src)
        called_names: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Call):
                func = node.func
                if isinstance(func, ast.Name):
                    called_names.add(func.id)
                elif isinstance(func, ast.Attribute):
                    called_names.add(func.attr)
        assert "is_admin" in called_names, (
            "can_edit_global 没有真的调用 is_admin —— 它又在用自己的一份判定逻辑"
            f"（实际调用：{sorted(called_names)}）。docstring 里写 is_admin 不算。"
        )

    def test_no_local_role_logic(self) -> None:
        """can_edit_global 体内不得再出现自写的 role 比较（防「委托 + 保留旧逻辑」两套并存）。"""
        src = inspect.getsource(can_edit_global)
        tree = ast.parse(src)
        compares = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Compare):
                compares += 1
        assert compares == 0, (
            "can_edit_global 体内还有比较表达式 —— 委托之后不应该再保留旧的角色判断："
            f"{src}"
        )


class TestMutationProof:
    """判据 3：变异证明 —— is_admin 变了 can_edit_global 跟着变。"""

    def test_monkeypatched_is_admin_propagates(self, monkeypatch) -> None:  # type: ignore[no-untyped-def]
        """把 template_access.is_admin 打桩成恒 False ⇒ can_edit_global 必须也 False。

        这证明 can_edit_global 确实走委托（不是缓存了自己的一份结果）。
        """
        import app.services.formula_settings.template_access as ta

        monkeypatch.setattr(ta, "is_admin", lambda user: False)
        assert can_edit_global(_FakeUser("admin")) is False, (
            "can_edit_global 没有跟随 is_admin 的变化 ⇒ 它仍是独立实现"
        )

    def test_two_implementations_count(self) -> None:
        """整个 formula_settings 包里「admin 判定实现」只能有一个。

        扫描包内所有 ``def is_admin`` / 「直接比较 role == 'admin'」的函数。
        """
        pkg = Path(__file__).resolve().parents[2] / "app" / "services" / "formula_settings"
        implementations: list[str] = []
        for path in pkg.rglob("*.py"):
            if path.name == "permissions.py":
                continue  # 委托壳，允许
            tree = ast.parse(path.read_text(encoding="utf-8"))
            for node in ast.walk(tree):
                if isinstance(node, ast.FunctionDef):
                    body_src = ast.get_source_segment(
                        path.read_text(encoding="utf-8"), node
                    ) or ""
                    # 找「比较 admin 字面量」的函数（真正的判定逻辑）
                    for sub in ast.walk(node):
                        if (
                            isinstance(sub, ast.Compare)
                            and isinstance(sub.comparators[0], ast.Constant)
                            and sub.comparators[0].value == "admin"
                        ):
                            implementations.append(f"{path.name}:{node.name}")
                            break
                    # 也记 is_admin 定义本身
                    if node.name == "is_admin" and f"{path.name}:{node.name}" not in implementations:
                        implementations.append(f"{path.name}:{node.name}")
        assert len(implementations) <= 1, (
            "formula_settings 包里出现多处 admin 判定实现（应只有 template_access.is_admin）：\n  "
            + "\n  ".join(implementations)
        )


class TestTbDetailWiredReasonIsHonest:
    """判据 4（P1-2）：wired_reason 必须明确说「不参与计算」。

    tb_detail 域「只保存不参与计算」是有意设计（``consumers.READER_ENTRIES`` 空元组），
    但用户从界面看只会觉得「配了没生效」。``/domains`` 返回的 ``wired_reason`` 必须
    明确说明这一点，否则这个有意设计就变成了用户可见的缺陷。
    """

    def test_reason_says_not_computed(self) -> None:
        router = Path(__file__).resolve().parents[2] / "app" / "routers" / "formula_settings.py"
        text = router.read_text(encoding="utf-8")
        assert "不参与计算" in text, (
            "/domains 的 wired_reason 文案里没有「不参与计算」字样 —— "
            "用户会以为公式配置后不生效是 bug"
        )
        assert "只保存" in text, "wired_reason 文案里没有「只保存」字样"

    def test_tb_detail_has_empty_reader_entries(self) -> None:
        from app.services.formula_settings.consumers import READER_ENTRIES

        assert READER_ENTRIES.get("tb_detail") == (), (
            "tb_detail 出现了读取入口 —— 若真的接入了计算，wired_reason 文案与"
            "本守卫都需要同步更新（那时应删掉「只保存、不参与计算」）"
        )
