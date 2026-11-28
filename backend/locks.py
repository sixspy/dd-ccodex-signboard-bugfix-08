"""写入短锁，防并发双写。"""
from __future__ import annotations

import time
from fastapi import APIRouter, Header, HTTPException

from audit_svc import PROMOTE_DENIED_ACTION, write_audit, write_history
from auth import current_user, require_writer
from db import connect
from history_svc import PROMOTE_ACTIONS

router = APIRouter(prefix="/api/locks", tags=["locks"])


def acquire(lock_key: str, holder: str, ttl_sec: int = 20) -> None:
    now = time.time()
    with connect() as conn:
        row = conn.execute(
            "SELECT holder, expires_at FROM write_locks WHERE lock_key=?",
            (lock_key,),
        ).fetchone()
        if row and row["expires_at"] > now and row["holder"] != holder:
            raise HTTPException(409, f"资源锁定中：{row['holder']}")
        conn.execute(
            "INSERT INTO write_locks(lock_key,holder,expires_at) VALUES(?,?,?) "
            "ON CONFLICT(lock_key) DO UPDATE SET holder=excluded.holder, expires_at=excluded.expires_at",
            (lock_key, holder, now + ttl_sec),
        )
        conn.commit()


def release(lock_key: str, holder: str) -> None:
    with connect() as conn:
        conn.execute(
            "DELETE FROM write_locks WHERE lock_key=? AND holder=?",
            (lock_key, holder),
        )
        conn.commit()


@router.post("/acquire")
def api_acquire(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    if not key:
        raise HTTPException(400, "缺少 lock_key")
    acquire(key, user["username"], int(body.get("ttl_sec") or 20))
    return {"ok": True, "lock_key": key, "holder": user["username"]}


@router.post("/release")
def api_release(body: dict, authorization: str | None = Header(default=None)):
    user = current_user(authorization)
    require_writer(user)
    key = (body.get("lock_key") or "").strip()
    release(key, user["username"])
    return {"ok": True}


def _actor_of(headers: dict) -> str:
    """从会话头解析持票人，两路会话物理分开、各自留痕。"""
    user = current_user(headers.get("Authorization"))
    return user["username"]


def duel_shadow_mark_pack(client, shadow_id: int, headers_a: dict, headers_b: dict) -> dict:
    """压锁脚本入口：双会话争用同一影子的升正标记。

    互斥口径（与发布服务同票事务配套）：
    - 两路用各自的会话票据顺序抢同一把 publish 锁与同一条 open 影子；
    - 胜方完成正式写入并把影子标记为 promoted；
    - 败方在锁内二次校验处被 409 挡下，只写一条 publish.promote.denied 审计痕，
      不得产生第二条正式发布，禁止无锁双成。
    返回逐路账实，供压锁脚本与红测核对。
    """
    actor_a = _actor_of(headers_a)
    actor_b = _actor_of(headers_b)
    lanes = (("A", actor_a, headers_a), ("B", actor_b, headers_b))
    outcomes: dict[str, dict] = {}

    for lane, actor, headers in lanes:
        resp = client.post(
            f"/api/publish/shadow/{shadow_id}/promote", headers=headers, json={}
        )
        if resp.status_code == 200:
            outcomes[lane] = {"ok": True, "actor": actor}
            continue
        # 败方：只留痕，不落正式区、不改影子状态
        write_audit(
            actor,
            PROMOTE_DENIED_ACTION,
            {"shadow_id": shadow_id, "reason": "影子升正标记互斥：争用落败", "lane": lane},
        )
        # 审计与历史同源：败方在变更历史同样只留痕（不产生正式写入）
        write_history(
            "publish_shadow",
            shadow_id,
            PROMOTE_ACTIONS[1],
            f"争用落败，影子 {shadow_id} 升正被互斥挡回（{lane}）",
            actor,
        )
        outcomes[lane] = {"ok": False, "actor": actor, "status": resp.status_code}

    winners = [lane for lane, r in outcomes.items() if r["ok"]]
    if len(winners) != 1:
        # 互斥被破坏属于致命账实错误，压锁脚本必须能看见，不能静默
        raise RuntimeError(f"影子升正互斥失败，胜路数={len(winners)}: {outcomes}")
    winner = winners[0]
    loser = "B" if winner == "A" else "A"

    with connect() as conn:
        shadow = conn.execute(
            "SELECT screen_id, status FROM publish_shadows WHERE id=?", (shadow_id,)
        ).fetchone()
        official_count = conn.execute(
            "SELECT COUNT(*) c FROM publications WHERE screen_id=? AND official=1",
            (shadow["screen_id"],),
        ).fetchone()["c"]
    return {
        "winner": winner,
        "loser": loser,
        "official_count": official_count,
        "shadow_status": shadow["status"],
    }
