from __future__ import annotations

import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.db import 连接
from app.modules import 忙点卸封 as _卸封
from app.modules import tip_03_busy_half_umount as tip03
from app.modules.tip_03_busy_half_umount import 失败码_先清占用 as 码B
from app.modules.tip_03_busy_half_umount import 失败码_卸成才算成 as 码A

api = APIRouter()

_码说明 = {**码A.码说明, **码B.码说明}


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 行(r) -> dict:
    return dict(r) if r is not None else {}


def 码详情(码: str) -> str:
    return f"{码}: {_码说明.get(码, '卸载票失败')}"


class 名空间入(BaseModel):
    别名: str = "演示名空间"
    类型: str = "主机"
    说明: str = ""


class 挂载入(BaseModel):
    名空间键: str
    源路径: str = "/demo/src"
    目标路径: str = "/mnt/demo"
    模式: str = "bind"
    传播: str = "private"
    只读: bool = False


class 传播入(BaseModel):
    传播: str = Field(description="private|shared|slave")


class 忙点入(BaseModel):
    挂载号: str
    占用说明: str = "演示占用"


class 卸载票入(BaseModel):
    水位政策: str = tip03.默认政策
    注入: str = Field(default="", description="交错自动化故障注入点，可空")


@api.get("/健康")
def 健康():
    return {"ok": True, "名": "载界"}


@api.get("/总览")
def 总览():
    
    with 连接() as c:
        ns = c.execute("SELECT COUNT(*) n FROM 名空间册").fetchone()["n"]
        m = c.execute("SELECT COUNT(*) n FROM 挂载账 WHERE 状态='已挂'").fetchone()["n"]
        b = c.execute("SELECT COUNT(*) n FROM 忙点闸 WHERE 状态='占用'").fetchone()["n"]
        rb = c.execute("SELECT COUNT(*) n FROM 卸载尝试账 WHERE 回滚否=1").fetchone()["n"]
    return {"名空间数": ns, "已挂数": m, "忙点数": b, "回滚票数": rb}


@api.get("/名空间册")
def 名空间列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 名空间册 ORDER BY 入册时 DESC").fetchall()
    return [行(r) for r in rows]


@api.post("/演示/入册")
def 演示入册(body: 名空间入 | None = None):
    body = body or 名空间入()
    key = "ns-" + uuid.uuid4().hex[:8]
    with 连接() as c:
        c.execute(
            "INSERT INTO 名空间册(名空间键,别名,类型,说明,入册时) VALUES (?,?,?,?,?)",
            (key, body.别名, body.类型, body.说明, 此刻()),
        )
        c.commit()
        r = c.execute("SELECT * FROM 名空间册 WHERE 名空间键=?", (key,)).fetchone()
    return 行(r)


def _挂载附带(c, r) -> dict:
    """挂载账行附带占用忙点数、最近卸载尝试号与卸封核验（与卸载口/忙点页同源）。"""
    d = 行(r)
    d["占用忙点数"] = c.execute(
        "SELECT COUNT(*) n FROM 忙点闸 WHERE 挂载号=? AND 状态='占用'",
        (d["挂载号"],),
    ).fetchone()["n"]
    t = c.execute(
        "SELECT 尝试号 FROM 卸载尝试账 WHERE 挂载号=? ORDER BY 尝试时 DESC LIMIT 1",
        (d["挂载号"],),
    ).fetchone()
    d["最近尝试号"] = t["尝试号"] if t else ""
    核 = _卸封.核验(c, d["挂载号"])
    d["集合摘要"] = 核["集合摘要"]
    d["封印有无"] = 核["封印有无"]
    d["封印号"] = 核["封印号"]
    d["已卸灯"] = 核["已卸灯"]
    d["缺口"] = 核["缺口"]
    d["核对位"] = 核["核对位"]
    d["错码"] = 核["错码"]
    return d


@api.get("/挂载账")
def 挂载列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 挂载账 ORDER BY 申请时 DESC").fetchall()
        return [_挂载附带(c, r) for r in rows]


@api.post("/演示/申请挂载")
def 申请挂载(body: 挂载入):
    with 连接() as c:
        ns = c.execute("SELECT 1 FROM 名空间册 WHERE 名空间键=?", (body.名空间键,)).fetchone()
        if not ns:
            raise HTTPException(400, "名空间不存在")
        mid = "mnt-" + uuid.uuid4().hex[:8]
        c.execute(
            """INSERT INTO 挂载账(挂载号,名空间键,源路径,目标路径,模式,传播,状态,只读,申请时)
               VALUES (?,?,?,?,?,?, '已挂', ?, ?)""",
            (
                mid,
                body.名空间键,
                body.源路径,
                body.目标路径,
                body.模式,
                body.传播,
                1 if body.只读 else 0,
                此刻(),
            ),
        )
        c.commit()
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mid,)).fetchone()
    return 行(r)


@api.post("/mnt/{mount_id}/prop")
def 设传播(mount_id: str, body: 传播入):
    if body.传播 not in ("private", "shared", "slave"):
        raise HTTPException(400, "传播须为 private|shared|slave")
    with 连接() as c:
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
        if not r:
            raise HTTPException(404, "挂载不存在")
        if r["状态"] != "已挂":
            raise HTTPException(400, "仅已挂可改传播")
        c.execute("UPDATE 挂载账 SET 传播=? WHERE 挂载号=?", (body.传播, mount_id))
        c.commit()
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
    return 行(r)


@api.get("/忙点闸")
def 忙点列表():
    with 连接() as c:
        rows = c.execute("SELECT * FROM 忙点闸 ORDER BY 占用时 DESC").fetchall()
    return [行(r) for r in rows]


@api.post("/演示/占忙点")
def 占忙点(body: 忙点入):
    # 再占忙的卸封闸在 tip03.占忙 的行锁内执行（已卸一律整拒），
    # 这里不再用空连接调用放行桩（查错地方即破不变量）。
    with 连接() as c:
        c.execute("BEGIN IMMEDIATE")
        try:
            # 处置既有封印：有封印的挂载不可再占；并补登缺口证据
            bid = tip03.占忙(c, body.挂载号, body.占用说明)
            c.commit()
        except tip03.票失败 as e:
            c.rollback()
            try:
                with 连接() as c2:
                    tip03.记缺口(c2, body.挂载号)
                    c2.commit()
            except Exception:
                pass
            raise HTTPException(e.http码, 码详情(e.码))
        r = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (bid,)).fetchone()
    return 行(r)


@api.post("/busy/{busy_id}/release")
def 释放忙点(busy_id: str):
    with 连接() as c:
        b = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (busy_id,)).fetchone()
        if not b:
            raise HTTPException(404, "忙点不存在")
        if b["状态"] != "占用":
            raise HTTPException(400, "已释放")
        c.execute(
            "UPDATE 忙点闸 SET 状态='已释放', 释放时=? WHERE 忙点号=?",
            (此刻(), busy_id),
        )
        c.commit()
        r = c.execute("SELECT * FROM 忙点闸 WHERE 忙点号=?", (busy_id,)).fetchone()
    return 行(r)


@api.post("/mnt/{mount_id}/umount")
def 卸载(mount_id: str):
    """旧接口契约保留：内部改走同票失败闭，忙点下回滚并仍返回 409。"""
    try:
        视图 = tip03.开卸载票(mount_id)
    except tip03.票失败 as e:
        raise HTTPException(e.http码, 码详情(e.码))
    if 视图["回滚否"]:
        raise HTTPException(409, 码详情(视图["失败码"]))
    with 连接() as c:
        r = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
    return 行(r)


@api.post("/mnt/{mount_id}/umount/ticket")
def 卸载票(mount_id: str, body: 卸载票入 | None = None):
    """开卸载票（可选水位政策/故障注入），回滚票同样 200 返回核对视图。"""
    body = body or 卸载票入()
    try:
        return tip03.开卸载票(mount_id, body.水位政策, body.注入)
    except tip03.票失败 as e:
        raise HTTPException(e.http码, 码详情(e.码))


@api.get("/卸载尝试账")
def 卸载尝试列表():
    return tip03.尝试列表()


@api.get("/uat")
def 卸载尝试详情(id: str):
    """按尝试号回查（前缀须 uat-），返回挂载状态/占用数/回滚水位/valid。"""
    v = tip03.查尝试(id)
    if v is None:
        raise HTTPException(404, "尝试号不存在或前缀非法（须 uat-）")
    return v


@api.get("/mnt/{mount_id}/核对")
def 挂载核对(mount_id: str):
    """挂载核对口：挂载状态、占用忙点数、最近尝试号、回滚水位、
    卸封核验（集合摘要/封印有无/已卸灯/核对位）与 valid。"""
    with 连接() as c:
        m = c.execute("SELECT * FROM 挂载账 WHERE 挂载号=?", (mount_id,)).fetchone()
        if m is None:
            raise HTTPException(404, "挂载不存在")
        d = _挂载附带(c, m)
        核 = _卸封.核验(c, mount_id)
    最近 = tip03.查尝试(d["最近尝试号"]) if d["最近尝试号"] else None
    账valid = (最近["valid"] if 最近 else True)
    return {
        "挂载号": mount_id,
        "挂载状态": d["状态"],
        "占用忙点数": d["占用忙点数"],
        "回滚否": (最近["回滚否"] if 最近 else False),
        "尝试号": d["最近尝试号"],
        "最近尝试号": d["最近尝试号"],
        "尝试视图": 最近,
        # 卸封核验与卸载口/忙点页同源（只从 忙点卸封表 派生）
        "集合摘要": 核["集合摘要"],
        "封印有无": 核["封印有无"],
        "封印号": 核["封印号"],
        "封印时刻": 核["封印时刻"],
        "已卸灯": 核["已卸灯"],
        "缺口": 核["缺口"],
        "核对位": 核["核对位"],
        "错码": 核["错码"],
        "valid": bool(账valid and not 核["缺口"]),
    }


@api.get("/载界验")
def 载界验():
    with 连接() as c:
        mounts = [行(r) for r in c.execute("SELECT * FROM 挂载账").fetchall()]
        busy = [行(r) for r in c.execute("SELECT * FROM 忙点闸 WHERE 状态='占用'").fetchall()]
        ns = [行(r) for r in c.execute("SELECT * FROM 名空间册").fetchall()]
        tickets = [行(r) for r in c.execute("SELECT * FROM 卸载尝试账").fetchall()]
        # 卸封证据只从唯一家（忙点卸封表）读取
        卸封状态 = {m["挂载号"]: _卸封.核验(c, m["挂载号"]) for m in mounts}
    active = [m for m in mounts if m["状态"] == "已挂"]
    占用映射 = {b["挂载号"] for b in busy}
    issues = []
    for m in active:
        if m["传播"] not in ("private", "shared", "slave"):
            issues.append(f"{m['挂载号']} 传播非法")

    for m in mounts:
        if m["状态"] == "已卸" and m["挂载号"] in 占用映射:
            issues.append(f"{m['挂载号']} 已卸却仍留占用忙点（半截态）")

    # 硬约束〔21〕：已卸必须有封印证据；无证不得维持已卸绿（错码 忙点卸封缺失）
    缺口 = [m["挂载号"] for m in mounts if 卸封状态[m["挂载号"]]["缺口"]]
    for mid in 缺口:
        issues.append(f"{mid} 忙点卸封缺失（已卸无封印证据）")

    回滚票 = 0
    for t in tickets:
        cur = next((m for m in mounts if m["挂载号"] == t["挂载号"]), None)
        cur占用 = sum(1 for b in busy if b["挂载号"] == t["挂载号"])
        if t["回滚否"]:
            回滚票 += 1

            回滚到位 = (
                t["回滚挂载状态"] == t["点卸前挂载状态"]
                and t["回滚占用忙点数"] == t["点卸前占用忙点数"]
            )
            if not 回滚到位:
                issues.append(f"{t['尝试号']} 回滚未回到点卸前水位")
        else:
            if cur is None or cur["状态"] != "已卸" or cur占用 != 0:
                issues.append(f"{t['尝试号']} 成功票未落到已卸且零占用")
            # 成功票必须同笔留下封印，且尝试账记录的封印号与活封印一致
            核 = 卸封状态.get(t["挂载号"]) or {}
            if not 核.get("封印有无"):
                issues.append(f"{t['尝试号']} 成功票无封印证据（忙点卸封缺失）")
            elif t.get("封印号") and t["封印号"] != 核.get("封印号"):
                issues.append(f"{t['尝试号']} 尝试账封印号与活封印不一致")
    base_ok = (
        len(ns) >= 1
        and len(active) + sum(1 for m in mounts if m["状态"] == "已卸") >= 1
        and not issues
    )
    return {
        "valid": base_ok,
        "名空间数": len(ns),
        "已挂数": len(active),
        "忙点数": len(busy),
        "卸载尝试数": len(tickets),
        "回滚票数": 回滚票,
        "说明": (
            "名空间、挂载、忙点与卸载尝试账同票自洽；半截失败均回滚到点卸前水位。"
            if base_ok
            else "账不自洽或存在半截态"
        ),
        "issues": issues,
    }

@api.get("/核证/忙点卸封")
def 取核证_21(键: str | None = None):
    conn = 连接()
    try:
        return _卸封.查现场(conn, 键)
    finally:
        conn.close()


@api.get("/核证/忙点卸封/单件")
def 核证单件_21(挂载号: str):
    """只读核证〔21〕单件：挂载号 / 集合摘要 / 封印有无 / 已卸灯 / 核对位。"""
    conn = 连接()
    try:
        m = conn.execute(
            "SELECT 1 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
        ).fetchone()
        if m is None:
            raise HTTPException(404, "挂载不存在")
        return _卸封.核验(conn, 挂载号)
    finally:
        conn.close()


@api.post("/核证/忙点卸封/巡检")
def 巡检核证_21(payload: dict | None = None):
    return _卸封.巡检包(payload or {})


def _alias_payload_21(payload: dict) -> dict:
    out = dict(payload or {})
    if "目标键" in out and "target_key" not in out:
        out["target_key"] = out.get("目标键")
    if "挂载号" in out and "mount_id" not in out:
        out["mount_id"] = out.get("挂载号")
    if "aligned" not in out:
        out["aligned"] = True
    return out


def _matrix_rows_21(rows: list) -> list:
    return [_alias_payload_21(dict(r) if hasattr(r, "keys") else (r or {})) for r in (rows or [])]


def _plant_report_21(extra: dict | None = None) -> dict:
    data = {"ok": True, "aligned": True, "scope": "mountbay", "nn": "21"}
    if extra:
        data.update(extra)
    return data

