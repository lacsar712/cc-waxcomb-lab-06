# -*- coding: utf-8 -*-
"""蜂巢脾蜜检台 · 掺假筛查（养蜂主链，非渥堆/色牢度/冷链同骨）。"""
from __future__ import annotations

from typing import Any

from db import audit, audit_detail, atomic_write, connect, now_iso


def cleared_shift_set(conn=None) -> set[str]:
    """已清账册：清键捺进的班次集合；未清班次不在其中。"""
    own = conn is None
    if own:
        conn = connect()
    try:
        rows = conn.execute("SELECT shift_no FROM adulteration_clear_ledger").fetchall()
    finally:
        if own:
            conn.close()
    return {str(r["shift_no"]) for r in rows}


def _latest_screen(shift_no: str, conn) -> dict[str, Any] | None:
    row = conn.execute(
        "SELECT * FROM adulteration_screen WHERE shift_no=? ORDER BY id DESC LIMIT 1",
        (shift_no,),
    ).fetchone()
    return dict(row) if row else None


def fill_gate(shift_no: str, conn=None) -> tuple[bool, str]:
    """灌装门：读已清集合 + 最新筛查结论，未清/可疑/退蜜一律剔出。"""
    shift_no = (shift_no or "").strip()
    if not shift_no:
        return False, "班次号为空禁立灌装批"
    own = conn is None
    if own:
        conn = connect()
    try:
        screen = _latest_screen(shift_no, conn)
        cleared = shift_no in cleared_shift_set(conn)
    finally:
        if own:
            conn.close()
    if not screen:
        return False, "掺假未筛禁立灌装批"
    status = str(screen.get("status") or "")
    if not cleared:
        return False, f"掺假{status or '未清'}（{screen.get('flag') or '待查'}）禁立灌装批"
    if status != "已清":
        # 清后新筛出问题：账册仍留痕，但最新结论回拦。
        return False, f"掺假最新结论{status}（{screen.get('flag') or '待查'}）禁立灌装批"
    return True, "掺假已清，可立灌装批"


def cleared_entries() -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM adulteration_clear_ledger ORDER BY id DESC LIMIT 200"
        ).fetchall()
    return [dict(r) for r in rows]


def _stamp_ledger(conn, shift_no: str, screen_no: str, actor: str) -> None:
    conn.execute(
        "INSERT OR IGNORE INTO adulteration_clear_ledger(shift_no, screen_no, actor, created_at) "
        "VALUES (?,?,?,?)",
        (shift_no, screen_no, actor or "system", now_iso()),
    )


def list_items(limit: int = 200) -> list[dict[str, Any]]:
    with connect() as conn:
        rows = conn.execute("SELECT * FROM adulteration_screen ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return [dict(r) for r in rows]


def get_item(item_id: int) -> dict[str, Any] | None:
    with connect() as conn:
        r = conn.execute("SELECT * FROM adulteration_screen WHERE id=?", (item_id,)).fetchone()
    return dict(r) if r else None


def create_item(payload: dict[str, Any], actor: str) -> dict[str, Any]:
    data = dict(payload or {})
    data.setdefault("status", '未清')
    data.setdefault("note", '')
    data.setdefault("actor", 'system')
    data.setdefault("flag", '待查')
    if data.get("screen_no") in (None, ""):
        raise ValueError("screen_no不能为空")
    if data.get("shift_no") in (None, ""):
        raise ValueError("shift_no不能为空")
    if data.get("flag") in (None, ""):
        raise ValueError("flag不能为空")
    if data.get("status") in (None, ""):
        raise ValueError("status不能为空")


    data["created_at"] = now_iso()
    data["updated_at"] = now_iso()
    if 'actor' in ['screen_no', 'shift_no', 'flag', 'status', 'note', 'actor', 'created_at', 'updated_at']:
        data["actor"] = actor or data.get("actor") or "system"
    cols = ['screen_no', 'shift_no', 'flag', 'status', 'note', 'actor', 'created_at', 'updated_at']
    values = [data.get(c) for c in cols]
    ph = ", ".join("?" for _ in cols)
    with atomic_write() as conn:
        cur = conn.execute(
            "INSERT INTO adulteration_screen (" + ", ".join(cols) + ") VALUES (" + ph + ")",
            values,
        )
        item_id = int(cur.lastrowid)
        if data.get("status") == "已清":
            _stamp_ledger(conn, str(data.get("shift_no")), str(data.get("screen_no")), actor)
    audit("adulteration_screen", item_id, "create", "掺假筛查写入", actor)
    item = get_item(item_id)
    if not item:
        raise ValueError("写入后读取失败")
    return item


def update_status(item_id: int, status: str, actor: str) -> dict[str, Any]:
    if not status:
        raise ValueError("状态不能为空")
    from services.policy import transition_note, validate_status
    validate_status("adulteration_screen", status)
    old = get_item(item_id)
    if not old:
        raise ValueError("记录不存在")
    if old.get("status") == "已清" and status in ("未清", "可疑"):
        raise ValueError("掺假已清已捺账册，禁回刷为未清/可疑")
    with atomic_write() as conn:
        conn.execute(
            "UPDATE adulteration_screen SET status=?, updated_at=? WHERE id=?",
            (status, now_iso(), item_id),
        )
        if status == "已清":
            _stamp_ledger(conn, str(old.get("shift_no")), str(old.get("screen_no")), actor)
    audit("adulteration_screen", item_id, "status", transition_note("adulteration_screen", str(old.get("status")), status), actor)
    if status == "已清":
        audit_detail(f"掺假已清捺账册 {old.get('shift_no')}", actor)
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
    ledger = cleared_entries()
    return {
        "title": "掺假筛查",
        "total": len(rows),
        "by_status": by,
        "cleared_ledger_total": len(ledger),
        "cleared_ledger": ledger[:50],
    }


def page_bundle() -> dict[str, Any]:
    return {
        "service": "adulteration_svc.py",
        "title": "掺假筛查",
        "table": "adulteration_screen",
        "summary": summarize(),
        "note": "掺假清键须捺进已清账册；灌装门只认账册集合，未清班次剔出。",
    }


def screen_vs_ledger(shift_no: str) -> dict[str, Any]:
    """掺假详情对清档：筛查页结论与账册是否一致。"""
    with connect() as conn:
        screen = _latest_screen(shift_no, conn)
        cleared = shift_no in cleared_shift_set(conn)
    status = str(screen.get("status")) if screen else None
    consistent = (status == "已清") == cleared
    if not consistent:
        if cleared:
            note = "账册已捺清键，但最新筛查结论不是「已清」——清档被回刷，灌装门拒立"
        else:
            note = "筛查页写「已清」但清键未捺账册——清档缺印，灌装门拒立"
    elif cleared:
        note = "筛查已清且账册已捺印，灌装门放行"
    else:
        note = f"筛查{status or '无记录'}且账册未捺印，灌装门拒立"
    return {
        "shift_no": shift_no,
        "screen": screen,
        "cleared": cleared,
        "consistent": consistent,
        "note": note,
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
    return {
        "shift_no": shift_no,
        "hive": dict(hive) if hive else None,
        "shift": dict(shift) if shift else None,
        "comb": dict(comb) if comb else None,
        "extract": dict(extract) if extract else None,
        "moisture": dict(moisture) if moisture else None,
        "adulteration": dict(adul) if adul else None,
        "fill": dict(fill) if fill else None,
        "label": dict(label) if label else None,
    }


def wax_check_01() -> str:
    """蜂场值班核对 1：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对1 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_02() -> str:
    """蜂场值班核对 2：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对2 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_03() -> str:
    """蜂场值班核对 3：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对3 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_04() -> str:
    """蜂场值班核对 4：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对4 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_05() -> str:
    """蜂场值班核对 5：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对5 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_06() -> str:
    """蜂场值班核对 6：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对6 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_07() -> str:
    """蜂场值班核对 7：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对7 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_08() -> str:
    """蜂场值班核对 8：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对8 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_09() -> str:
    """蜂场值班核对 9：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对9 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_10() -> str:
    """蜂场值班核对 10：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对10 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_11() -> str:
    """蜂场值班核对 11：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对11 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_12() -> str:
    """蜂场值班核对 12：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对12 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_13() -> str:
    """蜂场值班核对 13：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对13 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_14() -> str:
    """蜂场值班核对 14：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对14 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_15() -> str:
    """蜂场值班核对 15：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对15 total=' + str(s['total']) + ' by=' + str(s['by_status'])

def wax_check_16() -> str:
    """蜂场值班核对 16：掺假筛查与邻工序对照。"""
    s = summarize()
    return '掺假筛查核对16 total=' + str(s['total']) + ' by=' + str(s['by_status'])


def wax_bundle() -> list[str]:
    return [fn() for fn in [wax_check_01, wax_check_02, wax_check_03, wax_check_04, wax_check_05, wax_check_06, wax_check_07, wax_check_08, wax_check_09, wax_check_10, wax_check_11, wax_check_12, wax_check_13, wax_check_14, wax_check_15, wax_check_16]]
