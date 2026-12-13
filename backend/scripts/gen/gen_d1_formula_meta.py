#!/usr/bin/env python
"""D1 公式元数据生成器（薄包装）：生成 ``backend/data/formula_meta/d1.json``。

解析逻辑与标签语法见通用生成器 ``gen_formula_meta.py``（spec formula-center-generalization-and-coverage
R1 / C2）；本文件只把 D1 配置绑定为模块属性，保持原有调用方式与输出逐字节不变：

- 模块属性 ``SCAN_GLOBS`` / ``SHEET_LABELS_FILE`` / ``OUTPUT_PATH`` / ``EXPANDS`` 是 D1 配置值；
  ``scan_sources`` / ``collect_sources`` / ``main`` 每次调用时按这些属性的**当前值**拼配置，
  测试里 ``monkeypatch.setattr(gen, "SCAN_GLOBS", …)`` 这类替换照样生效。
- 其余名字（``render`` / ``diff_ids`` / ``parse_known_sheets`` / ``sort_key`` / ``CATEGORIES`` 等）
  直接取自通用生成器。

用法：``--write``（默认）写生成物；``--check`` 与生成物比对，漂移 exit 2 并点名新增 / 删除 / 改动的 id；
标签有错 exit 1；``--output`` 指定生成物路径。
"""
from __future__ import annotations

import dataclasses
import sys
from collections.abc import Callable, Mapping
from pathlib import Path

if __package__:
    from . import gen_formula_meta as _core
else:  # 直接按路径运行本脚本
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import gen_formula_meta as _core

# 等价于 ``from gen_formula_meta import *``，另带上测试会用到的下划线辅助函数（如 ``_normalize_newlines``）
globals().update({k: v for k, v in vars(_core).items() if not k.startswith("__")})

_D1 = _core.CONFIGS["D1"]
SCAN_GLOBS: tuple[str, ...] = _D1.scan_globs
SHEET_LABELS_FILE: str = _D1.sheet_labels_file
OUTPUT_PATH: Path = _D1.output
EXPANDS: tuple[str, ...] = _D1.expands


def _config() -> _core.GenConfig:
    """按模块属性当前值拼 D1 配置（未被替换时与 ``CONFIGS["D1"]`` 相同）。"""
    return dataclasses.replace(
        _D1, scan_globs=tuple(SCAN_GLOBS), sheet_labels_file=SHEET_LABELS_FILE,
        expands=tuple(EXPANDS), output=Path(OUTPUT_PATH),
    )


def scan_sources(sources: Mapping[str, str]) -> _core.ScanResult:
    """sources：{相对仓库根的 posix 路径: 文件文本}。纯函数，便于在内存里做变异检验。"""
    return _core.scan_sources(sources, _config())


def collect_sources(
    src_root: Path = _core.FRONTEND_SRC, *, reader: Callable[[Path], str] | None = None,
) -> dict[str, str]:
    """按 SCAN_GLOBS 读取文件文本（跳过测试文件）。reader 可替换，供进程内变异检验。"""
    return _core.collect_sources(_config(), src_root, reader=reader)


def main(argv: list[str] | None = None) -> int:
    return _core.main(
        argv, configs={"D1": _config()}, rerun_hint="gen_d1_formula_meta.py --write",
        description="生成 D1 公式元数据 backend/data/formula_meta/d1.json",
    )


if __name__ == "__main__":
    sys.exit(main())
