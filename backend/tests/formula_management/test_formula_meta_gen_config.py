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


def test_d2_config_scans_its_label_map_and_checks_clean(capsys):
    """任务 14.1：D2 配置的扫描范围含页签标签表，合法 @sheet = D2_SHEET_LABEL_MAP 的键；标签迁移前 0 条、--check 通过。"""
    d2 = core.CONFIGS["D2"]
    assert (d2.sheet_map_name, d2.expands, d2.output.name) == ("D2_SHEET_LABEL_MAP", (), "d2.json")
    sources = core.collect_sources(d2)
    labels_rel = "audit-platform/frontend/src/" + d2.sheet_labels_file
    assert labels_rel in sources, "D2 scan_globs 未覆盖页签标签表"
    sheets = core.parse_known_sheets(sources[labels_rel], d2.sheet_map_name)
    assert sheets[:2] == ["D2A", "D2-1"] and sheets[-3:] == ["附注上市", "附注国企", "截止测试"] and len(sheets) == 17
    assert not any(k.endswith(D1.sheet_labels_file) for k in sources), "D2 不应扫到 D1 标签表"
    assert core.main(["--subject", "D2", "--check"]) == 0
    assert "D2 公式元数据与前端标签一致" in capsys.readouterr().out


def test_d3_config_scans_its_label_map_and_checks_clean(capsys):
    """任务 2.2：D3 配置五条 scan_globs（design C2），扫描范围含 d3SheetLabels.ts 且不含 D1 / D2 标签表；--check 通过。"""
    d3 = core.CONFIGS["D3"]
    assert (d3.sheet_map_name, d3.expands, d3.output.name) == ("D3_SHEET_LABEL_MAP", (), "d3.json")
    assert len(d3.scan_globs) == 5
    sources = core.collect_sources(d3)
    labels_rel = "audit-platform/frontend/src/" + d3.sheet_labels_file
    assert labels_rel in sources, "D3 scan_globs 未覆盖页签标签表"
    sheets = core.parse_known_sheets(sources[labels_rel], d3.sheet_map_name)
    # 任务 2.1 删主入口键后：10 键，无 "D3"
    assert "D3" not in sheets and sheets[0] == "D3A" and sheets[-2:] == ["附注上市", "附注国企"] and len(sheets) == 10
    assert not any(k.endswith(D1.sheet_labels_file) or k.endswith("d2SheetLabels.ts") for k in sources), "D3 不应扫到 D1 / D2 标签表"
    # 宿主与 d3/ 目录下的 vue 在范围内
    assert "audit-platform/frontend/src/components/workpaper/GtD3PrepaidAccounts.vue" in sources
    assert any(k.endswith("d3/D3TabDetail.vue") for k in sources)
    assert core.main(["--subject", "D3", "--check"]) == 0
    assert "D3 公式元数据与前端标签一致" in capsys.readouterr().out


def test_mn_configs_registered_and_check_clean(capsys):
    """spec m-n-cycle-formula-second-tier-closure 任务 5.1：M1~M10 + N1~N5 十五科登记且 --check 通过。

    代号后接 [A-Za-z] 防 M1 吃到 M10（[A-Za-z] 不匹配数字）；n1 另有 n1*.ts 非 use 前缀文件
    （n1LossMigration / n1NoteSectionMap 等承载 @formula 标签）须单独 glob。
    """
    expected = {f"M{i}" for i in range(1, 11)} | {f"N{i}" for i in range(1, 6)}
    assert expected <= set(core.CONFIGS), f"缺科目: {sorted(expected - set(core.CONFIGS))}"
    for code in sorted(expected):
        cfg = core.CONFIGS[code]
        assert cfg.subject == code
        assert cfg.sheet_map_name == f"{code}_FORMULA_SHEET_MAP"
        assert cfg.expands == ()
        assert cfg.output.name == f"{code.lower()}.json"
    assert core.main(["--check"]) == 0
    out = capsys.readouterr().out
    for code in sorted(expected):
        assert f"{code} 公式元数据与前端标签一致" in out
