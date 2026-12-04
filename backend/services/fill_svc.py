# -*- coding: utf-8 -*-
"""蜂巢脾蜜检台 · 灌装批（养蜂主链，非渥堆/色牢度/冷链同骨）。"""
from __future__ import annotations

import sqlite3
from typing import Any

from db import audit, audit_detail, atomic_write, connect, now_iso
from services.adulteration_svc import cleared_shift_set, fill_gate


def _gate_screen(conn, shift_no: str) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1",
        (shift_no,),
    ).fetchone()
    return dict(row) if row else None


def gate_banner(shift_no: str, conn=None) -> dict[str, Any]:
    """灌装条上的拦阻码：灌装列表逐行读它，不臆造绿标。"""
    own = conn is None
    if own:
        conn = connect()
    try:
        screen = _gate_screen(conn, shift_no)
        cleared = shift_no in cleared_shift_set(conn)
        ok, msg = fill_gate_for(shift_no, conn)
    finally:
        if own:
            conn.close()
    code = "可立灌装" if ok else "掺假未清"
    if not ok and screen and str(screen.get("status")) == "已清" and not cleared:
        code = "清键未捺账"
    if not ok and screen and str(screen.get("status")) == "退蜜":
        code = "掺假退蜜"
    return {
        "shift_no": shift_no,
        "code": code,
        "ok": ok,
        "detail": msg,
        "adulteration_status": screen.get("status") if screen else None,
        "adulteration_flag": screen.get("flag") if screen else None,
        "cleared": cleared,
    }


def fill_gate_for(shift_no: str, conn) -> tuple[bool, str]:
    """灌装门（带库内校验）：账册已清 + 最新筛查为已清 + 三项齐套。"""
    ok, msg = fill_gate(shift_no, conn)
    if not ok:
        return ok, msg
    comb = conn.execute(
        "SELECT status FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
    ).fetchone()
    moisture = conn.execute(
        "SELECT status FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)
    ).fetchone()
    if not comb or comb["status"] != "已抽":
        return False, "巢脾未抽禁立灌装批"
    if not moisture or moisture["status"] != "已测":
        return False, "水分未测禁立灌装批"
    return True, msg


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    """灌装列表：每行带 gate 拦阻码，掺假未清的旧脏行不会被读成可放行。"""
    with connect() as conn:
        rows = conn.execute("SELECT * FROM fill_batch ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        banners = [gate_banner(str(r["shift_no"]), conn) for r in rows]
    return [{**dict(r), "gate": b} for r, b in zip(rows, banners)]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM fill_batch WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '待灌')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    if data.get("fill_no") in (None, ""):
        raise ValueError("fill_no不能为空")
    if data.get("shift_no") in (None, ""):
        raise ValueError("shift_no不能为空")
    if data.get("liters") in (None, ""):
        raise ValueError("liters不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")
    data["liters"] = float(data["liters"])
    shift_no = str(data["shift_no"]).strip()
    fill_no = str(data["fill_no"]).strip()

    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['fill_no', 'shift_no', 'liters', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    try:
        with atomic_write() as conn:
            # 门禁与占槽在同一立即事务里：两名灌装员同刻立批只容一人穿门。
            ok, msg = fill_gate_for(shift_no, conn)
            if not ok:
                raise ValueError(msg)
            existing = conn.execute(
                "SELECT fill_no FROM fill_batch WHERE shift_no=? ORDER BY id LIMIT 1", (shift_no,)
            ).fetchone()
            if existing:
                raise ValueError(f"该班次已有正式灌装批 {existing['fill_no']}，禁叠双份")
            conn.execute(
                "INSERT INTO fill_claim(shift_no, fill_no, actor, created_at) VALUES (?,?,?,?)",
                (shift_no, fill_no, actor or "system", now_iso()),
            )
            cur = conn.execute(
                "INSERT INTO fill_batch (" + ", ".join(cols) + ") VALUES (" + ph + ")",
                values,
            )
            item_id = int(cur.lastrowid)
    except sqlite3.IntegrityError as e:
        audit_detail(f"同刻立批撞槽 {shift_no} / {fill_no}", actor or "system")
        raise ValueError(f"同刻立批撞槽：{shift_no} 已有正式灌装批，禁叠双份") from e
    except ValueError as e:
        audit_detail(f"拒立灌装批 {shift_no} / {fill_no}：{e}", actor or "system")
        raise
    audit("fill_batch", item_id, "create", "灌装批写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("fill_batch", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    with connect() as conn:
        conn.execute(
            "UPDATE fill_batch SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        conn.commit()
    audit("fill_batch", item_id, "status", transition_note("fill_batch", str(old.get("status")), status), actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("记录不存在")
    return item


def search_keyword(kw: str) -> list[dict[str, Any]]:
    kw = (kw or "").strip()
    rows = list_items(500)
    if not kw:
        return rows
    return [r for r in rows if kw in "|".join(str(v) for v in r.values())]


def summarize() -> dict[str, Any]:
    rows = list_items(500)
    by: dict[str, int] = {}
    for r in rows:
        st = str(r.get("status") or "未知")
        by[st] = by.get(st, 0) + 1
    return {"title": "灌装批", "total": len(rows), "by_status": by}


def page_bundle() -> dict[str, Any]:
    return {
        "service": "fill_svc.py",
        "title": "灌装批",
        "table": "fill_batch",
        "summary": summarize(),
        "note": "灌装批写口只服务本工序；下游可读须走 hive_gate 联读。",
    }


def harvest_snapshot(shift_no: str) -> dict[str, Any]:
    with connect() as conn:
        shift = conn.execute("SELECT * FROM harvest_shift WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        hive = None
        if shift:
            hive = conn.execute("SELECT * FROM hive_registry WHERE hive_no=? ORDER BY id DESC LIMIT 1", (shift["hive_no"],)).fetchone()
        comb = conn.execute("SELECT * FROM comb_sample WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        extract = conn.execute("SELECT * FROM extract_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        moisture = conn.execute("SELECT * FROM moisture_refract WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        adul = conn.execute("SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        fill = conn.execute("SELECT * FROM fill_batch WHERE shift_no=? ORDER BY id DESC LIMIT 1", (shift_no,)).fetchone()
        label = None
        if fill:
            label = conn.execute("SELECT * FROM label_seal WHERE fill_no=? ORDER BY id DESC LIMIT 1", (fill["fill_no"],)).fetchone()
        cleared = shift_no in cleared_shift_set(conn)
    return {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "adulteration_cleared": cleared,
        "fill": dict(fill) if fill else None,
        "label": dict(label) if label else None,
    }


def wax_check_01() -> str:
    """蜂场值班核对 1：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_02() -> str:
    """蜂场值班核对 2：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_03() -> str:
    """蜂场值班核对 3：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_04() -> str:
    """蜂场值班核对 4：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_05() -> str:
    """蜂场值班核对 5：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_06() -> str:
    """蜂场值班核对 6：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_07() -> str:
    """蜂场值班核对 7：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_08() -> str:
    """蜂场值班核对 8：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_09() -> str:
    """蜂场值班核对 9：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_10() -> str:
    """蜂场值班核对 10：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_11() -> str:
    """蜂场值班核对 11：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_12() -> str:
    """蜂场值班核对 12：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_13() -> str:
    """蜂场值班核对 13：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_14() -> str:
    """蜂场值班核对 14：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_15() -> str:
    """蜂场值班核对 15：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_16() -> str:
    """蜂场值班核对 16：灌装批与邻工序对照。"""
    s = summarize()
    return '灌装批核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def wax_bundle() -> list[str]:
    return [fn() for fn in [wax_check_01, wax_check_02, wax_check_03, wax_check_04, wax_check_05, wax_check_06, wax_check_07, wax_check_08, wax_check_09, wax_check_10, wax_check_11, wax_check_12, wax_check_13, wax_check_14, wax_check_15, wax_check_16]]
