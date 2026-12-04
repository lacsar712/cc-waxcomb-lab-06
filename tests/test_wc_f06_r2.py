# -*- coding: utf-8 -*-
"""失败测乙：灌装齐套灯不得把掺假未清涂成可立批绿。"""
from __future__ import annotations


def _check(snap: dict, code: str) -> dict:
    for c in snap["readiness"]["checks"]:
        if c["code"] == code:
            return c
    raise AssertionError(f"联读缺少 {code} 检查项")


def test_readiness_fill_blocked_when_adulteration_uncleared(fill_line_db):
    """SH-勐腊-04 三项工序齐套、但掺假可疑：可否灌装必须是红灯。"""
    from services import hive_gate, hive_svc

    snap = hive_gate.snapshot("SH-勐腊-04")
    assert snap["adulteration"]["status"] == "可疑"
    # 其余三项确已齐套，确保红不是被别的缺口顺手带出来的
    assert snap["comb"]["status"] == "已抽"
    assert snap["moisture"]["status"] == "已测"

    fill_check = _check(snap, "fill")
    assert fill_check["ok"] is False
    assert "掺假" in fill_check["detail"]

    assert snap["readiness"]["blocked_count"] >= 1


def test_readiness_fill_green_when_adulteration_cleared(fill_line_db):
    """对照：SH-勐腊-05 掺假已清且捺进账册、三项齐套 → 可否灌装亮绿。"""
    from services import hive_gate

    snap = hive_gate.snapshot("SH-勐腊-05")
    assert snap["adulteration"]["status"] == "已清"
    assert _check(snap, "fill")["ok"] is True


def test_status_cleared_without_ledger_cannot_turn_fill_green(fill_line_db):
    """SH-勐腊-06：筛查页写“已清”但清键没捺账册 —— 齐套灯不得洗成可立批绿。"""
    from services import hive_gate

    snap = hive_gate.snapshot("SH-勐腊-06")
    assert snap["adulteration"]["status"] == "已清"
    assert snap["comb"]["status"] == "已抽"
    assert snap["moisture"]["status"] == "已测"
    fill_check = _check(snap, "fill")
    assert fill_check["ok"] is False, "账册缺清键却亮了可立批绿灯"


def test_retumei_adulteration_cannot_turn_fill_green(fill_line_db):
    """SH-勐腊-07 退蜜：齐套灯同样是红灯。"""
    from services import hive_gate

    fill_check = _check(hive_gate.snapshot("SH-勐腊-07"), "fill")
    assert fill_check["ok"] is False
    assert "退蜜" in fill_check["detail"]


def test_harvest_snapshot_fill_check_blocked_when_uncleared(fill_line_db):
    """灌装页自带的 harvest_snapshot 联读也必须给出同样的红灯。"""
    from services import fill_svc
    from services.wax_rules import readiness_from_snapshot

    snap = fill_svc.harvest_snapshot("SH-勐腊-04")
    ready = readiness_from_snapshot(snap)
    fill_check = _check({"readiness": ready}, "fill")
    assert fill_check["ok"] is False
    assert "掺假" in fill_check["detail"]


def test_triage_lists_uncleared_adulteration_for_shift(fill_line_db):
    """阻断队列仍要挂出 SH-勐腊-04 的掺假未清，供灌装席核对条。"""
    from services import hive_gate

    triage = hive_gate.triage()
    hits = [h for h in triage["items"] if h["ref"] == "SH-勐腊-04" and h["kind"] == "掺假未清"]
    assert hits, "掺假未清提示缺失"
