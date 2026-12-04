# -*- coding: utf-8 -*-
"""共用测试夹具：每个用例一份独立 sqlite，避免相互污染。

注意：这里不能在模块导入时 import db —— 其它用例模块会先设置
WAXCOMB_DATA 再导入 db，导入时机必须交给它们。
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "backend") not in sys.path:
    sys.path.insert(0, str(ROOT / "backend"))


def _insert_line(conn, shift_no: str, *, screen_status: str, make_fill: bool) -> None:
    """铺一条可直接灌装的班次；screen_status 决定掺假门是否放行。"""
    from db import now_iso

    ts = now_iso()
    hive_no = "HV-" + shift_no.split("-", 1)[-1]
    conn.execute(
        "INSERT INTO hive_registry(hive_no, yard, frames, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (hive_no, "勐腊线", 22, "正式", "夹具", "fixture", ts, ts),
    )
    conn.execute(
        "INSERT INTO harvest_shift(shift_no, hive_no, target_baum, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (shift_no, hive_no, 41.5, "已收工", "夹具", "fixture", ts, ts),
    )
    conn.execute(
        "INSERT INTO comb_sample(sample_no, shift_no, cells_pct, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        ("CB-" + shift_no, shift_no, 88.0, "已抽", "夹具", "fixture", ts, ts),
    )
    conn.execute(
        "INSERT INTO extract_batch(extract_no, shift_no, kg, gap_hours, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?,?)",
        ("EX-" + shift_no, shift_no, 120.0, 90.0, "已落桶", "夹具", "fixture", ts, ts),
    )
    conn.execute(
        "INSERT INTO moisture_refract(refract_no, shift_no, brix, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        ("MR-" + shift_no, shift_no, 18.5, "已测", "夹具", "fixture", ts, ts),
    )
    conn.execute(
        "INSERT INTO adulteration_screen(screen_no, shift_no, flag, status, note, actor, created_at, updated_at) "
        "VALUES (?,?,?,?,?,?,?,?)",
        ("AD-" + shift_no, shift_no, "糖浆掺入", screen_status, "夹具", "fixture", ts, ts),
    )
    if make_fill:
        conn.execute(
            "INSERT INTO fill_batch(fill_no, shift_no, liters, status, note, actor, created_at, updated_at) "
            "VALUES (?,?,?,?,?,?,?,?)",
            ("FL-" + shift_no, shift_no, 500.0, "待灌", "未清偷立样例", "fixture", ts, ts),
        )


def _stamp_clear(conn, shift_no: str) -> None:
    """模拟掺假页清键捺进账册（只记班次，不写筛查状态）。"""
    from db import now_iso

    conn.execute(
        "INSERT OR IGNORE INTO adulteration_clear_ledger(shift_no, screen_no, actor, created_at) "
        "VALUES (?,?,?,?)",
        (shift_no, "AD-" + shift_no, "fixture", now_iso()),
    )


@pytest.fixture
def fill_line_db(tmp_path, monkeypatch):
    """SH-勐腊-04：掺假仍可疑，却已有一条偷立的灌装批。

    SH-勐腊-05：掺假已清且已捺账册 → 并发立批用例 + 对照绿灯。
    SH-勐腊-06：筛查页填“已清”但没捺账册 → 假绿场景，齐套灯不得洗绿。
    SH-勐腊-07：掺假退蜜 → 不得立批。
    """
    import db

    data_dir = tmp_path / "waxdata"
    data_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setattr(db, "DATA", data_dir)
    monkeypatch.setattr(db, "DB_PATH", data_dir / "waxcomb.sqlite3")

    from seed import seed_data

    seed_data()
    with db.connect() as conn:
        # SH-勐腊-04 的掺假可疑 + 偷立灌装批由 seed 现场自带。
        _insert_line(conn, "SH-勐腊-05", screen_status="已清", make_fill=False)
        _stamp_clear(conn, "SH-勐腊-05")
        _insert_line(conn, "SH-勐腊-06", screen_status="已清", make_fill=False)
        _insert_line(conn, "SH-勐腊-07", screen_status="退蜜", make_fill=False)
        conn.commit()
    return data_dir
