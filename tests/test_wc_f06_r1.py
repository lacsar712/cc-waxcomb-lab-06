# -*- coding: utf-8 -*-
"""失败测甲：掺假未清时立灌装批必须被拒，正式灌装行不得上涨。"""
from __future__ import annotations

import pytest


def _fill_count(shift_no: str) -> int:
    from db import connect

    with connect() as conn:
        rows = conn.execute(
            "SELECT COUNT(*) c FROM fill_batch WHERE shift_no=?", (shift_no,)
        ).fetchone()
    return int(rows["c"])


def test_uncleared_adulteration_cannot_create_fill(fill_line_db):
    """SH-勐腊-04 掺假可疑：经 API 立批必须 400，且库中不新增正式灌装。"""
    from app_factory import create_app
    from webtest import TestApp

    from auth import login

    app = TestApp(create_app())
    token = login("dispatcher", "waxcomb")
    assert token

    before = _fill_count("SH-勐腊-04")

    res = app.post_json(
        "/api/fills",
        {"fill_no": "FL-勐腊-04-X", "shift_no": "SH-勐腊-04", "liters": 480, "status": "待灌"},
        headers={"X-Waxcomb-Token": token},
        status=400,
    )
    assert "掺假" in res.json["error"]
    assert _fill_count("SH-勐腊-04") == before

    # 灌装列表仍只看到那条偷立的旧批，没有新增脏行，且拦阻码挂在行上
    items = app.get("/api/fills", headers={"X-Waxcomb-Token": token}, status=200).json["items"]
    rows = [i for i in items if i["shift_no"] == "SH-勐腊-04"]
    assert [i["fill_no"] for i in rows] == ["FL-勐腊04"]
    assert rows[0]["gate"]["code"] == "掺假未清"
    assert rows[0]["gate"]["ok"] is False


def test_service_layer_rejects_uncleared_fill(fill_line_db):
    """服务层同样不能绕过灌装门：未清/可疑拒写。"""
    from services import fill_svc

    before = _fill_count("SH-勐腊-04")
    with pytest.raises(ValueError, match="掺假"):
        fill_svc.create_item(
            {"fill_no": "FL-勐腊-04-Y", "shift_no": "SH-勐腊-04", "liters": 460, "status": "待灌"},
            "dispatcher",
        )
    assert _fill_count("SH-勐腊-04") == before


def test_cleared_adulteration_still_allows_fill(fill_line_db):
    """对照组：掺假已清的 SH-勐腊-05 仍可正常立批，门禁不能误伤。"""
    from services import fill_svc

    item = fill_svc.create_item(
        {"fill_no": "FL-勐腊-05", "shift_no": "SH-勐腊-05", "liters": 500, "status": "待灌"},
        "dispatcher",
    )
    assert item["fill_no"] == "FL-勐腊-05"
    assert item["status"] == "待灌"


def test_clear_ledger_and_detail_align(fill_line_db):
    """掺假详情对清档：未清/可疑班次一致应报不一致（账册未捺）。"""
    from services import adulteration_svc

    # SH-勐腊-06：筛查页写“已清”但账册无印 → 分裂
    split = adulteration_svc.screen_vs_ledger("SH-勐腊-06")
    assert split["screen"]["status"] == "已清"
    assert split["cleared"] is False
    assert split["consistent"] is False

    # SH-勐腊-04：可疑且账册未捺 → 两边都说未清，算一致（但仍禁立批）
    honest = adulteration_svc.screen_vs_ledger("SH-勐腊-04")
    assert honest["screen"]["status"] == "可疑"
    assert honest["cleared"] is False
    assert honest["consistent"] is True

    # 对已清班次走一次真实清键，账册捺印后详情一致
    with __import__("db").connect() as conn:
        row = conn.execute(
            "SELECT id FROM adulteration_screen WHERE shift_no='SH-勐腊-05' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    adulteration_svc.update_status(int(row["id"]), "已清", "dispatcher")
    good = adulteration_svc.screen_vs_ledger("SH-勐腊-05")
    assert good["cleared"] is True
    assert good["consistent"] is True


def test_cleared_screen_cannot_be_rolled_back(fill_line_db):
    """清键已捺账册后拒回刷成未清/可疑，防止账实分裂。"""
    from services import adulteration_svc

    with __import__("db").connect() as conn:
        row = conn.execute(
            "SELECT id FROM adulteration_screen WHERE shift_no='SH-勐腊-05' ORDER BY id DESC LIMIT 1"
        ).fetchone()
    item_id = int(row["id"])
    adulteration_svc.update_status(item_id, "已清", "dispatcher")
    with pytest.raises(ValueError, match="回刷"):
        adulteration_svc.update_status(item_id, "可疑", "dispatcher")
    assert adulteration_svc.get_item(item_id)["status"] == "已清"
