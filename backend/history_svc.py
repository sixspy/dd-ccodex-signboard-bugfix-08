"""变更历史。"""
from __future__ import annotations

from fastapi import APIRouter, Header

from auth import current_user
from db import connect, rows_to_list

router = APIRouter(prefix="/api/history", tags=["history"])

# BUGFIX-08：与影子升正相关的历史动作，供变更历史页按链路追溯。
PROMOTE_ACTIONS = ("promote_shadow", "promote_denied")


@router.get("")
def list_history(
    limit: int = 100,
    action: str = "",
    authorization: str | None = Header(default=None),
):
    current_user(authorization)
    cap = max(1, min(limit, 300))
    action = (action or "").strip()
    with connect() as conn:
        if action:
            rows = rows_to_list(
                conn.execute(
                    "SELECT * FROM change_history WHERE action=? ORDER BY id DESC LIMIT ?",
                    (action, cap),
                ).fetchall()
            )
        else:
            rows = rows_to_list(
                conn.execute(
                    "SELECT * FROM change_history ORDER BY id DESC LIMIT ?",
                    (cap,),
                ).fetchall()
            )
    return {"items": rows}
