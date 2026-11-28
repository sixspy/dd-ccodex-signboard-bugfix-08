"""BUGFIX-08 红测丙（锁服务）：双会话争用「影子升正标记互斥」。

两个会话同时升正同一影子，败方不得双成：至多一个会话写入正式并标记 promoted，
败方只允许在审计日志留痕，禁止留下第二条正式发布。
压锁入口统一调用 locks.duel_shadow_mark_pack。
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


def _login(client, username, password):
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    assert r.status_code == 200
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _shadow_on_fresh_screen(client, headers):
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
    r = client.post(
        "/api/publish/shadow",
        headers=headers,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "争用段互斥夹具",
        },
    )
    assert r.status_code == 200, r.text
    return r.json()["id"], screen_id


def test_duel_pack_contract(client):
    """压锁脚本入口：duel_shadow_mark_pack 须存在并按会话返回逐路账实。"""
    from locks import duel_shadow_mark_pack

    headers_a = _login(client, "writer", "writer123")
    headers_b = _login(client, "admin", "admin123")
    sid, screen_id = _shadow_on_fresh_screen(client, headers_a)

    pack = duel_shadow_mark_pack(client, sid, headers_a, headers_b)
    assert set(pack) == {"winner", "loser", "official_count", "shadow_status"}
    assert pack["winner"] in {"A", "B"}
    assert pack["loser"] in {"A", "B"}
    assert pack["winner"] != pack["loser"]


def test_two_sessions_cannot_both_promote(client):
    """争用失败测：两路抢升正同一影子，禁止无锁双成。"""
    from locks import duel_shadow_mark_pack

    headers_a = _login(client, "writer", "writer123")
    headers_b = _login(client, "admin", "admin123")
    sid, screen_id = _shadow_on_fresh_screen(client, headers_a)

    pack = duel_shadow_mark_pack(client, sid, headers_a, headers_b)

    with connect() as conn:
        official_count = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE screen_id=? AND official=1",
            (screen_id,),
        ).fetchone()["c"]
        shadow_status = conn.execute(
            "SELECT status FROM publish_shadows WHERE id=?", (sid,)
        ).fetchone()["status"]
        promoted_marks = conn.execute(
            "SELECT COUNT(*) c FROM change_history WHERE action='promote_shadow'"
        ).fetchone()["c"]

    # 埋雷点：当前实现两路都能升正，正式行被双写 —— 以下断言必须先红
    assert official_count == 1, "互斥失败：同影子被两个会话重复升正，正式区双写"
    assert shadow_status == "promoted", "争用结束后影子必须且只能被标记一次 promoted"
    assert promoted_marks == 1, "升正留痕只能有一条"
    assert pack["official_count"] == official_count
    assert pack["shadow_status"] == shadow_status


def test_loser_only_leaves_audit_trace(client):
    """抢败只留痕：败方不得写正式，只能在审计日志留一条争用失败记录。"""
    from locks import duel_shadow_mark_pack

    headers_a = _login(client, "writer", "writer123")
    headers_b = _login(client, "admin", "admin123")
    sid, screen_id = _shadow_on_fresh_screen(client, headers_a)

    pack = duel_shadow_mark_pack(client, sid, headers_a, headers_b)
    loser_actor = "writer" if pack["loser"] == "A" else "admin"

    with connect() as conn:
        traces = conn.execute(
            "SELECT action FROM audit_log WHERE actor=? ORDER BY id",
            (loser_actor,),
        ).fetchall()
    actions = [r["action"] for r in traces]
    assert "publish.promote.denied" in actions, "败方只能留一条争用失败审计痕"
    assert actions.count("publish.promote.denied") == 1
    winner_actor = "writer" if pack["winner"] == "A" else "admin"
    assert loser_actor != winner_actor
    # 败方名下不得出现成功升正痕
    assert "publish.promote" not in actions
