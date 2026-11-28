# -*- coding: utf-8 -*-
"""BUGFIX-08 压锁脚本：双会话争用「影子升正标记互斥」。

跑法：
    PYTHONPATH=backend python3 scripts/duel_shadow_mark.py

两路会话（writer/admin）物理分开，同时抢同一条 open 影子的升正：
- 胜方写正式并把影子标记 promoted；
- 败方只允许留一条 publish.promote.denied 审计痕，禁止双成。
统一入口：locks.duel_shadow_mark_pack。
"""
from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
os.environ.setdefault("PYTHONPATH", str(ROOT / "backend"))

from fastapi.testclient import TestClient  # noqa: E402

import db  # noqa: E402
from app import app  # noqa: E402
from locks import duel_shadow_mark_pack  # noqa: E402


def _login(client: TestClient, username: str, password: str) -> dict:
    r = client.post(
        "/api/auth/login", json={"username": username, "password": password}
    )
    r.raise_for_status()
    return {"Authorization": f"Bearer {r.json()['token']}"}


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="sb_duel_"))
    db.DB_PATH = tmp / "app.db"
    db.DATA = tmp
    db.init_db()

    with TestClient(app) as client:
        headers_a = _login(client, "writer", "writer123")
        headers_b = _login(client, "admin", "admin123")

        with db.connect() as conn:
            screen_id = conn.execute(
                "SELECT id FROM screens WHERE code='scr_lobby_side'"
            ).fetchone()["id"]
            playlist_id = conn.execute(
                "SELECT id FROM playlists WHERE code='pl_lift_loop'"
            ).fetchone()["id"]
            window_id = conn.execute(
                "SELECT id FROM time_windows WHERE code='win_workday'"
            ).fetchone()["id"]

        shadow_id = client.post(
            "/api/publish/shadow",
            headers=headers_a,
            json={
                "screen_id": screen_id,
                "playlist_id": playlist_id,
                "window_id": window_id,
                "summary": "压锁双会话争用",
            },
        ).json()["id"]

        pack = duel_shadow_mark_pack(client, shadow_id, headers_a, headers_b)

    print("压锁结果（duel_shadow_mark_pack）:")
    for key in ("winner", "loser", "official_count", "shadow_status"):
        print(f"  {key}: {pack[key]}")

    ok = (
        pack["official_count"] == 1
        and pack["shadow_status"] == "promoted"
        and pack["winner"] != pack["loser"]
    )
    print("互斥账实:", "通过（败方只留痕，无双成）" if ok else "失败（出现双成）")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
