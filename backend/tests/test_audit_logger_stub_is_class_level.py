"""审计日志单例的 ``log_action`` 只许在类上打桩（spec trim-review-followup-closure 任务 1，design §2）。

pytest 的 ``monkeypatch.setattr`` 对非类目标，撤销时执行 ``setattr(obj, name, 原值)``，原值是绑定方法 ⇒
``audit_logger`` 单例的 ``__dict__`` 里永久留下 ``log_action``，遮住之后打在类 ``AuditLoggerEnhanced`` 上的桩。
2026-12-30 查实：``test_deliverable_generation_membership_auth.py`` 批量跑时 15 例因此少记一次审计日志。

禁止（实例形式 / 解析到实例的字符串形式）::

    monkeypatch.setattr(svc.audit_logger, "log_action", mock)
    monkeypatch.setattr("app.services.custom_query.ownership_guard.audit_logger.log_action", mock)

合规写法::

    monkeypatch.setattr(type(svc.audit_logger), "log_action", mock)
    monkeypatch.setattr("app.services.audit_logger_enhanced.AuditLoggerEnhanced.log_action", mock)
    monkeypatch.setitem(vars(audit_logger), "log_action", mock)   # 撤销时删键

``unittest.mock.patch`` / ``patch.object`` 撤销时删掉实例属性，不留残留，不在本守卫范围。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

TESTS_DIR = Path(__file__).resolve().parent
_STRING_TARGET = re.compile(r"(?:^|\.)audit_logger\.log_action$")


def _arg(call: ast.Call, index: int, keyword: str) -> ast.expr | None:
    if len(call.args) > index:
        return call.args[index]
    return next((kw.value for kw in call.keywords if kw.arg == keyword), None)


def _module_strings(tree: ast.Module) -> dict[str, str]:
    """模块顶层 ``NAME = "字符串"``：字符串形式的打桩目标常先存成常量再传入。"""
    found: dict[str, str] = {}
    for node in tree.body:
        if (isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name)
                and isinstance(node.value, ast.Constant) and isinstance(node.value.value, str)):
            found[node.targets[0].id] = node.value.value
    return found


def _ends_with_audit_logger(node: ast.expr) -> bool:
    if isinstance(node, ast.Name):
        return node.id.endswith("audit_logger")
    if isinstance(node, ast.Attribute):
        return node.attr.endswith("audit_logger")
    return False  # type(x) 调用、下标等都不是实例本身


def instance_level_stubs(source: str, filename: str = "<string>") -> list[int]:
    """返回 ``source`` 里对审计日志单例实例打 ``log_action`` 桩的 ``setattr`` 调用行号（升序）。"""
    tree = ast.parse(source, filename=filename)
    strings = _module_strings(tree)
    hits: list[int] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if not ((isinstance(func, ast.Attribute) and func.attr == "setattr")
                or (isinstance(func, ast.Name) and func.id == "setattr")):
            continue
        target = _arg(node, 0, "target")
        if target is None:
            continue
        text = (target.value if isinstance(target, ast.Constant) and isinstance(target.value, str)
                else strings.get(target.id) if isinstance(target, ast.Name) else None)
        if text is not None:
            if _STRING_TARGET.search(text):
                hits.append(node.lineno)
            continue
        name = _arg(node, 1, "name")
        if isinstance(name, ast.Constant) and name.value == "log_action" and _ends_with_audit_logger(target):
            hits.append(node.lineno)
    return sorted(hits)


def _test_files() -> list[Path]:
    return sorted(p for p in TESTS_DIR.rglob("*.py") if "__pycache__" not in p.parts)


def test_no_instance_level_audit_logger_stub_in_tests() -> None:
    offenders = [
        f"{path.relative_to(TESTS_DIR.parent).as_posix()}:{line}"
        for path in _test_files()
        for line in instance_level_stubs(path.read_text(encoding="utf-8-sig"), filename=str(path))
    ]
    assert offenders == [], (
        "对 audit_logger 单例实例打 log_action 桩（撤销后单例上残留绑定方法，遮住之后打在类上的桩），"
        "改成 monkeypatch.setattr(type(<实例>), \"log_action\", ...) 或 "
        "\"app.services.audit_logger_enhanced.AuditLoggerEnhanced.log_action\"：\n" + "\n".join(offenders)
    )


_VIOLATIONS = '''\
TARGET = "app.services.custom_query.ownership_guard.audit_logger.log_action"
def t(monkeypatch, mp, svc, audit_logger, audit_logger_enhanced, mock):
    monkeypatch.setattr(svc.audit_logger, "log_action", mock)
    monkeypatch.setattr(audit_logger, "log_action", mock)
    monkeypatch.setattr("app.services.custom_query.ownership_guard.audit_logger.log_action", mock)
    monkeypatch.setattr(
        audit_logger_enhanced.audit_logger,
        "log_action",
        mock,
    )
    mp.setattr(target=audit_logger, name="log_action", value=mock)
    monkeypatch.setattr(TARGET, mock)
    setattr(svc.audit_logger, "log_action", mock)
'''

_COMPLIANT = '''\
PATCH = "app.services.audit_logger_enhanced.audit_logger.log_action"
def t(monkeypatch, svc, audit_logger, AuditLoggerEnhanced, patch, mock, fake):
    monkeypatch.setattr(type(svc.audit_logger), "log_action", mock)
    monkeypatch.setattr(type(audit_logger), "log_action", mock)
    monkeypatch.setattr(AuditLoggerEnhanced, "log_action", mock)
    monkeypatch.setattr("app.services.audit_logger_enhanced.AuditLoggerEnhanced.log_action", mock)
    monkeypatch.setitem(vars(audit_logger), "log_action", mock)
    monkeypatch.setattr(svc, "audit_logger", fake)
    monkeypatch.setattr(audit_logger, "_redis_available", False)
    monkeypatch.setattr("app.services.audit_log.audit_logger_helper", mock)
    with patch("app.services.audit_logger_enhanced.audit_logger.log_action", new=mock):
        pass
    with patch(PATCH, new=mock), patch.object(audit_logger, "log_action", mock):
        pass
'''


def test_guard_flags_every_instance_form() -> None:
    """反例自测：实例属性 / 裸名 / 字符串 / 多行 / 关键字参数 / 模块常量 / 内置 setattr 七种写法都识别到（行号精确）。"""
    assert instance_level_stubs(_VIOLATIONS) == [3, 4, 5, 6, 11, 12, 13]


def test_guard_accepts_class_level_and_mock_patch() -> None:
    """正例自测：类上打桩、setitem(vars())、替换整个单例、改别的属性、unittest.mock.patch 都不误报。"""
    assert instance_level_stubs(_COMPLIANT) == []


def test_guard_walks_the_whole_tests_tree() -> None:
    """扫描范围确是整个 backend/tests（含子目录），不是空集：已知用类级写法的先例文件都在扫描清单里。"""
    files = {p.relative_to(TESTS_DIR).as_posix() for p in _test_files()}
    assert len(files) > 1000, len(files)
    assert {"test_user_admin_endpoints_pg.py", "procedure_chain_e2e/conftest.py",
            "ledger_import/test_upload_security.py", "c_class_trim/test_service.py"} <= files
