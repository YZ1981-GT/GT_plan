"""通用公式元数据生成器的科目配置（spec formula-center-generalization-and-coverage 任务 2.1，R1.1~R1.4）。

判据：
1. ``--subject D1 --check`` 对现生成物返回 0；生成物漂移返回 2，并点名该科目与新增 / 删除 / 改动的 id。
2. 不指定科目时依次处理全部已登记科目；任一科目出错返回非 0，其余科目仍被处理。
3. 出错配置（读不到页签标签表、@expand 不在本科目白名单）返回 1，错误文字取配置值；D1 配置下文字不变。
4. D1 薄包装的模块属性即 D1 配置，替换模块属性对 ``scan_sources`` / ``collect_sources`` / ``main`` 生效。
"""
from __future__ import annotations

import dataclasses
import json

from scripts.gen import gen_d1_formula_meta as d1gen
from scripts.gen import gen_formula_meta as core

D1 = core.CONFIGS["D1"]
LABELS_REL = "audit-platform/frontend/src/" + D1.sheet_labels_file


def _clone(tmp_path, subject: str, **changes) -> core.GenConfig:
    """D1 的同源副本，生成物先拷一份到 tmp_path（--check 不碰仓库里的 d1.json）。"""
    out = tmp_path / f"{subject.lower()}.json"
    out.write_bytes(D1.output.read_bytes())
    return dataclasses.replace(D1, subject=subject, output=out, **changes)


def test_check_subject_d1_passes(capsys):
    assert core.main(["--subject", "D1", "--check"]) == 0
    assert "D1 公式元数据与前端标签一致" in capsys.readouterr().out


def test_check_drift_names_subject_and_ids(tmp_path, capsys, monkeypatch):
    cfg = _clone(tmp_path, "DX")
    doc = json.loads(cfg.output.read_bytes().decode("utf-8"))
    first, last = doc["entries"][0]["id"], doc["entries"][-1]["id"]
    doc["entries"][0]["formula"] += "（改）"
    removed = doc["entries"].pop()
    doc["entries"].append({**removed, "id": "zz.extra"})
    cfg.output.write_text(json.dumps(doc, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    monkeypatch.setitem(core.CONFIGS, "DX", cfg)

    assert core.main(["--subject", "DX", "--check"]) == 2
    err = capsys.readouterr().err
    assert "DX 公式元数据与前端标签不一致，请运行 gen_formula_meta.py --subject DX --write" in err
    assert f"新增：['{last}']" in err
    assert "删除：['zz.extra']" in err
    assert f"改动：['{first}']" in err


def test_no_subject_processes_all_registered(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(core.CONFIGS, "DX", _clone(tmp_path, "DX"))
    assert core.main(["--check"]) == 0
    out = capsys.readouterr().out
    assert "D1 公式元数据与前端标签一致" in out
    assert "DX 公式元数据与前端标签一致" in out


def test_bad_config_returns_nonzero_and_others_still_run(tmp_path, capsys, monkeypatch):
    bad = _clone(tmp_path, "BAD", sheet_labels_file="components/none/missing.ts", sheet_map_name="BAD_SHEET_LABEL_MAP")
    monkeypatch.setattr(core, "CONFIGS", {"BAD": bad, **core.CONFIGS})  # 出错科目排在 D1 之前
    assert core.main(["--check"]) == 1
    captured = capsys.readouterr()
    assert "BAD 公式标签有错" in captured.err
    assert "读不到 components/none/missing.ts 的 BAD_SHEET_LABEL_MAP，无法校验 @sheet" in captured.err
    assert "D1 公式元数据与前端标签一致" in captured.out  # 出错之后的科目照常处理
    assert core.main(["--subject", "BAD", "--write"]) == 1
    assert bad.output.read_bytes() == D1.output.read_bytes()  # 出错不写生成物


def test_expand_whitelist_is_per_subject(tmp_path, capsys, monkeypatch):
    monkeypatch.setitem(core.CONFIGS, "NOEXP", _clone(tmp_path, "NOEXP", expands=()))
    assert core.main(["--subject", "NOEXP", "--check"]) == 1
    assert "@expand 'noteType' 不在白名单" in capsys.readouterr().err


def test_output_requires_single_subject(tmp_path, monkeypatch):
    monkeypatch.setitem(core.CONFIGS, "DX", _clone(tmp_path, "DX"))
    assert core.main(["--check", "--output", str(tmp_path / "x.json")]) == 1


def test_error_text_uses_config_values():
    block = "/**\n * @formula a\n * @name n\n * @category 计算\n * @sheet NOPE\n * @id x.y\n */\nconst a = 1\n"
    sources = core.collect_sources(D1)
    sources["audit-platform/frontend/src/x/useDemo.ts"] = block
    errs = core.scan_sources(sources, D1).errors
    assert any("@sheet 'NOPE' 不是 D1_SHEET_LABEL_MAP 里的表" in e for e in errs), errs
    other = dataclasses.replace(D1, subject="DY", sheet_map_name="DY_MAP")
    labels = sources[LABELS_REL].replace("D1_SHEET_LABEL_MAP", "DY_MAP")
    errs = core.scan_sources({**sources, LABELS_REL: labels}, other).errors
    assert any("@sheet 'NOPE' 不是 DY_MAP 里的表" in e for e in errs), errs


def test_d1_wrapper_binds_d1_config_and_honours_patches(monkeypatch):
    assert (d1gen.SCAN_GLOBS, d1gen.SHEET_LABELS_FILE, d1gen.OUTPUT_PATH, d1gen.EXPANDS) == (
        D1.scan_globs, D1.sheet_labels_file, D1.output, D1.expands)
    assert d1gen.render is core.render and d1gen.CATEGORIES is core.CATEGORIES
    full = d1gen.scan_sources(d1gen.collect_sources())
    assert full.entries == core.scan_sources(core.collect_sources(D1), D1).entries
    monkeypatch.setattr(d1gen, "EXPANDS", ("agingSegment",))
    assert any("@expand 'noteType' 不在白名单" in e for e in d1gen.scan_sources(d1gen.collect_sources()).errors)
    monkeypatch.setattr(d1gen, "SCAN_GLOBS", (D1.sheet_labels_file,))
    assert set(d1gen.collect_sources()) == {LABELS_REL}
    assert d1gen.main(["--check"]) == 2  # 只扫标签表 ⇒ 0 条 ⇒ 漂移
