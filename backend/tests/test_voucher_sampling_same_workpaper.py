"""同批同底稿重复只标注、不互斥（spec voucher-sampling-batch-hardening R8）。"""
from app.services.voucher_sampling_batch_plan import annotate_same_workpaper


def _row(code, sheet, fps):
    return {"ok": True, "wp_code": code, "sheet_name": sheet, "line_fps": fps,
            "samples": [{"line_fp": fp} for fp in fps]}


def test_two_tables_on_one_workpaper_mark_each_other_and_recompute():
    first, second = _row("K8", "合同摊销", ["a", "b"]), _row("K8", "凭证检查", ["b", "c"])
    other = _row("K9", "凭证检查", ["b"])
    annotate_same_workpaper([first, second, other])
    assert first["same_wp_duplicates"] == 1 and second["same_wp_duplicates"] == 1
    assert first["samples"][1]["same_wp_tables"] == ["凭证检查"]
    assert second["samples"][0]["same_wp_tables"] == ["合同摊销"]
    assert "same_wp_tables" not in first["samples"][0] and other["same_wp_duplicates"] == 0
    # 单表重预检后按新样本重算：b 不再重复
    second["line_fps"] = ["d"]
    second["samples"] = [{"line_fp": "d", "same_wp_tables": ["合同摊销"]}]
    annotate_same_workpaper([first, second, other])
    assert first["same_wp_duplicates"] == 0 and second["same_wp_duplicates"] == 0
    assert "same_wp_tables" not in second["samples"][0]
