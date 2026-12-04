# -*- coding: utf-8 -*-
"""争用失败测：同班次两名灌装员同刻立批，只能落一份正式灌装。

shot（race_wc_fill_06 脚本同形）：线程屏障对齐起跑，两个请求各自走
真实 WSGI 入口 POST /api/fills，断言至多一条 201/200 成功落库。
"""
from __future__ import annotations

import json
import threading

import pytest


def _post_fill(app, token: str, body: dict) -> tuple[int, dict]:
    res = app.post(
        "/api/fills",
        params=json.dumps(body).encode("utf-8"),
        headers={"X-Waxcomb-Token": token, "Content-Type": "application/json"},
        expect_errors=True,
    )
    try:
        payload = res.json
    except Exception:
        payload = {"body": res.text[:200]}
    return res.status_int, payload


def _fills_for(shift_no: str) -> list[dict]:
    from db import connect

    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id", (shift_no,)
        ).fetchall()
    return [dict(r) for r in rows]


def test_two_fillers_same_instant_only_one_fill(fill_line_db):
    """SH-勐腊-05 掺假已清：两名灌装员同刻立批，正式行只许涨一条。"""
    from app_factory import create_app
    from webtest import TestApp

    from auth import login

    app = TestApp(create_app())
    t1 = login("dispatcher", "waxcomb")
    t2 = login("dispatcher", "waxcomb")
    assert t1 and t2

    before = len(_fills_for("SH-勐腊-05"))
    barrier = threading.Barrier(2)
    results: list[tuple[int, dict]] = []
    lock = threading.Lock()

    def worker(fill_no: str, token: str):
        body = {"fill_no": fill_no, "shift_no": "SH-勐腊-05", "liters": 505, "status": "待灌"}
        barrier.wait()
        try:
            out = _post_fill(app, token, body)
        except Exception as e:  # 网络/线程异常也视作抢占失败
            out = (0, {"error": str(e)})
        with lock:
            results.append(out)

    threads = [
        threading.Thread(target=worker, args=("FL-RACE-A", t1)),
        threading.Thread(target=worker, args=("FL-RACE-B", t2)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    codes = [c for c, _ in results]
    successes = [r for c, r in results if c in (200, 201) and "item" in r]
    assert len(successes) == 1, f"应恰好一单成功，实际 {len(successes)}，响应码={codes}"
    after = _fills_for("SH-勐腊-05")
    assert len(after) == before + 1, f"正式灌装应只增一条，实际 {len(after) - before}"
    assert after[-1]["fill_no"] == successes[0]["item"]["fill_no"]


def test_service_layer_double_create_one_fill(fill_line_db):
    """服务层并发同样只落一条：库里最后只有一份该班次正式灌装。"""
    from services import fill_svc

    before = len(_fills_for("SH-勐腊-05"))
    barrier = threading.Barrier(2)
    results: list[dict] = []
    errors: list[str] = []
    lock = threading.Lock()

    def worker(fill_no: str):
        barrier.wait()
        try:
            item = fill_svc.create_item(
                {"fill_no": fill_no, "shift_no": "SH-勐腊-05", "liters": 500, "status": "待灌"},
                "dispatcher",
            )
            with lock:
                results.append(item)
        except Exception as e:
            with lock:
                errors.append(str(e))

    threads = [
        threading.Thread(target=worker, args=("FL-SVC-A",)),
        threading.Thread(target=worker, args=("FL-SVC-B",)),
    ]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=20)

    assert len(results) + len(errors) == 2
    assert len(results) == 1, f"服务层应只落一单，成功={len(results)} 错误={errors}"
    assert len(_fills_for("SH-勐腊-05")) == before + 1
