"""BUGFIX-08 红测甲（发布服务）：升正后影子仍 open。

夹具「升正后影子仍 open」复现打底。正确性口径走甲：
升正须在同一事务内既写正式发布又把影子标记为 promoted，缺一则整票回滚。
"""
from __future__ import annotations

import os
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from db import connect, init_db  # noqa: E402
from app import app  # noqa: E402


@pytest.fixture(autouse=True)
def _fresh_db(tmp_path, monkeypatch):
    db = tmp_path / "app.db"
    monkeypatch.setattr("db.DB_PATH", db)
    monkeypatch.setattr("db.DATA", tmp_path)
    if db.exists():
        db.unlink()
    init_db()
    yield


@pytest.fixture()
def client():
    with TestClient(app) as c:
        yield c


def _login(client, username="admin", password="admin123"):
    r = client.post("/api/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _ids(headers):
    with connect() as conn:
        screen_id = conn.execute(
            "SELECT id FROM screens WHERE code='scr_lobby_side'"
        ).fetchone()["id"]
        playlist_id = conn.execute(
            "SELECT id FROM playlists WHERE code='pl_lift_loop'"
        ).fetchone()["id"]
        window_id = conn.execute(
            "SELECT id FROM time_windows WHERE code='win_workday'"
        ).fetchone()["id"]
    return screen_id, playlist_id, window_id


def _open_shadow(client, headers):
    screen_id, playlist_id, window_id = _ids(headers)
    r = client.post(
        "/api/publish/shadow",
        headers=headers,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "升正后影子仍open夹具",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"], screen_id


def test_promote_must_mark_shadow_promoted(client):
    """失败测甲：升正成功后，影子行必须是 promoted 而不是 open。"""
    headers = _login(client, "writer", "writer123")
    sid, screen_id = _open_shadow(client, headers)

    pr = client.post(f"/api/publish/shadow/{sid}/promote", headers=headers, json={})
    assert pr.status_code == 200, pr.text

    with connect() as conn:
        shadow = conn.execute(
            "SELECT * FROM publish_shadows WHERE id=?", (sid,)
        ).fetchone()
        official = conn.execute(
            "SELECT * FROM publications WHERE screen_id=? AND official=1",
            (screen_id,),
        ).fetchone()
    # 正式行已落库
    assert official is not None and official["status"] == "published"
    # 埋雷点：当前实现漏标记，影子仍是 open —— 本断言必须先红
    assert shadow["status"] == "promoted", "升正后影子必须标记为 promoted"


def test_promote_is_one_ticket_atomic_rollback(client, monkeypatch):
    """同票同事务跨表账实：正式写入与影子标记必须同票（同一连接同一提交），缺一则回滚。"""
    import publish_svc

    headers = _login(client, "writer", "writer123")
    sid, screen_id = _open_shadow(client, headers)

    real_connect = publish_svc.connect
    tickets: list[dict] = []

    class _ConnProxy:
        def __init__(self, conn, ticket):
            object.__setattr__(self, "_conn", conn)
            object.__setattr__(self, "_ticket", ticket)

        def execute(self, sql, params=()):
            head = sql.lstrip().upper()
            if head.startswith("INSERT INTO PUBLICATIONS"):
                self._ticket["official_insert"] += 1
            if head.startswith("UPDATE PUBLISH_SHADOWS"):
                self._ticket["shadow_mark"] += 1
            return self._conn.execute(sql, params)

        def commit(self):
            self._ticket["commits"] += 1
            return self._conn.commit()

        def __enter__(self):
            self._conn.__enter__()
            return self

        def __exit__(self, *exc):
            return self._conn.__exit__(*exc)

        def close(self):
            return self._conn.close()

        def __getattr__(self, name):
            return getattr(object.__getattribute__(self, "_conn"), name)

    def instrumented_connect():
        conn = real_connect()
        ticket = {"official_insert": 0, "shadow_mark": 0, "commits": 0}
        tickets.append(ticket)
        return _ConnProxy(conn, ticket)

    monkeypatch.setattr(publish_svc, "connect", instrumented_connect)
    pr = client.post(f"/api/publish/shadow/{sid}/promote", headers=headers, json={})
    monkeypatch.setattr(publish_svc, "connect", real_connect)
    assert pr.status_code == 200, pr.text

    # 升正只能开一张票：正式 INSERT 与影子 UPDATE 必须落在同一连接的同一次 commit 上
    promote_tickets = [t for t in tickets if t["official_insert"] or t["shadow_mark"]]
    assert len(promote_tickets) == 1, "升正必须收拢为单事务单票，禁止跨连接拆票"
    ticket = promote_tickets[0]
    assert ticket["official_insert"] == 1, "同票须含一次正式发布写入"
    assert ticket["shadow_mark"] == 1, "同票须含一次影子 promoted 标记（埋雷点：当前缺这一笔）"
    assert ticket["commits"] == 1, "正式写入与影子标记必须同一次提交，缺一则整票回滚"

    # 再注入标记故障，验证半票会被整体回滚
    class _FlakyProxy:
        def __init__(self, conn):
            object.__setattr__(self, "_conn", conn)

        def execute(self, sql, params=()):
            if sql.lstrip().upper().startswith("UPDATE PUBLISH_SHADOWS"):
                raise RuntimeError("模拟影子标记写失败")
            return self._conn.execute(sql, params)

        def __enter__(self):
            self._conn.__enter__()
            return self

        def __exit__(self, *exc):
            return self._conn.__exit__(*exc)

        def __getattr__(self, name):
            return getattr(object.__getattribute__(self, "_conn"), name)

    def flaky_connect():
        return _FlakyProxy(real_connect())

    sid2, screen2 = _open_shadow(client, headers)
    # 同屏正式区至多一条；记录故障前基线，回滚后必须原样保持（前一影子的合法升正不得被误算）
    with real_connect() as conn:
        baseline = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE screen_id=? AND official=1",
            (screen2,),
        ).fetchone()["c"]
    monkeypatch.setattr(publish_svc, "connect", flaky_connect)
    with pytest.raises(Exception):
        client.post(f"/api/publish/shadow/{sid2}/promote", headers=headers, json={})
    monkeypatch.setattr(publish_svc, "connect", real_connect)

    with real_connect() as conn:
        shadow = conn.execute(
            "SELECT status FROM publish_shadows WHERE id=?", (sid2,)
        ).fetchone()
        official = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE screen_id=? AND official=1",
            (screen2,),
        ).fetchone()["c"]
    assert shadow["status"] == "open", "标记失败时影子不得被升正"
    assert official == baseline, "同票事务：影子标记失败，正式写入必须回滚，不得留半票"
