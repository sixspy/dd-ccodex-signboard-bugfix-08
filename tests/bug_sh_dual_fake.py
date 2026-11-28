"""BUGFIX-08 红测乙（求值服务）：双影并存时的假绿。

升正后影子漏标记会让 open 影子与正式行同时存在；求值必须只认正式发布，
不得把 open 影子当成可生效来源（source='dual_shadow' 即假绿）。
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


def _eval(client, headers, screen_id):
    return client.post(
        "/api/evaluate/screen",
        headers=headers,
        json={"screen_id": screen_id, "now_hm": "10:00", "weekday": "1"},
    )


def test_dual_shadow_must_not_fake_green(client):
    """失败测乙：open 影子 + 正式行并存时，求值只认正式，禁止 dual_shadow 假绿。"""
    headers = _login(client, "writer", "writer123")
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

    # 乙路径草案（保持 open）+ 甲路径正式发布，制造双影并存
    sh = client.post(
        "/api/publish/shadow",
        headers=headers,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "双影假绿夹具",
        },
    )
    assert sh.status_code == 200, sh.text
    pub = client.post(
        "/api/publish/official",
        headers=headers,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "同屏正式发布",
        },
    )
    assert pub.status_code == 200, pub.text

    ev = _eval(client, headers, screen_id)
    assert ev.status_code == 200, ev.text
    body = ev.json()
    # 埋雷点：当前实现返回 dual_shadow 假绿 —— 本断言必须先红
    assert body["source"] != "dual_shadow", "求值不得把 open 影子当可生效来源"
    assert body["source"] == "publication", "双影并存时求值只认正式发布"
    assert body["play"] is not None and body["play"]["items"], "正式清单内容必须照常求值"


def test_promoted_shadow_is_never_effective(client):
    """终修态：升正后的影子（promoted）绝不能再参与求值。"""
    headers = _login(client, "writer", "writer123")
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

    sh = client.post(
        "/api/publish/shadow",
        headers=headers,
        json={
            "screen_id": screen_id,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "升正后求值只认正式",
        },
    ).json()["id"]
    pr = client.post(f"/api/publish/shadow/{sh}/promote", headers=headers, json={})
    assert pr.status_code == 200, pr.text

    body = _eval(client, headers, screen_id).json()
    assert body["source"] == "publication"
    assert "shadow_id" not in body, "求值结果不得再携带任何影子标识"


def test_open_shadow_alone_does_not_publish(client):
    """只有 open 影子、没有正式行时，求值必须为空屏，不得越权生效。"""
    headers = _login(client, "writer", "writer123")
    with connect() as conn:
        target = conn.execute(
            "SELECT id FROM screens WHERE code='scr_corr_c2'"
        ).fetchone()["id"]
        playlist_id = conn.execute(
            "SELECT id FROM playlists WHERE code='pl_lobby_day'"
        ).fetchone()["id"]
        window_id = conn.execute(
            "SELECT id FROM time_windows WHERE code='win_evening'"
        ).fetchone()["id"]
        conn.execute("UPDATE screens SET status='online' WHERE id=?", (target,))
        conn.commit()

    sh = client.post(
        "/api/publish/shadow",
        headers=headers,
        json={
            "screen_id": target,
            "playlist_id": playlist_id,
            "window_id": window_id,
            "summary": "仅影子草案",
        },
    )
    assert sh.status_code == 200, sh.text

    body = _eval(client, headers, target).json()
    assert body["source"] == "empty"
    assert body["play"] is None
