
"""忙点半截卸载 · 失败闭服务（tip_03 核心）。

不变式（硬约束）：
1. 改已卸与清占忙同票同成败——一个 SQLite 事务 + 保存点，任一失败整票
   回到点卸载前水位，绝不出现“已卸仍留占用”或“占用已清却仍显示已挂”；
2. 卸载与占忙并发失败闭：挂载行级在途票锁把并发请求线性化，忙点检查在
   锁内复核，占忙必须看到已挂才能落账，杜绝半截成功；
3. 每张卸载票落「卸载尝试账」，尝试号 ``uat-`` 前缀，回滚票带点卸前水位
   快照（挂载状态 + 占用忙点数），尝试号可回查；
4. 本刀口仅 已挂/已卸 两终态，无任何延迟/懒卸中间态。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.db import 连接

from . import 状态 as Z
from . import 失败码_卸成才算成 as 码A
from . import 失败码_先清占用 as 码B

建表 = """
CREATE TABLE IF NOT EXISTS 卸载尝试账 (
  尝试号 TEXT PRIMARY KEY,
  挂载号 TEXT NOT NULL,
  水位政策 TEXT NOT NULL,
  结果 TEXT NOT NULL,
  失败码 TEXT NOT NULL DEFAULT '',
  回滚否 INTEGER NOT NULL DEFAULT 0,
  锁名 TEXT NOT NULL DEFAULT '',
  点卸前挂载状态 TEXT NOT NULL,
  点卸前占用忙点数 INTEGER NOT NULL,
  回滚挂载状态 TEXT NOT NULL DEFAULT '',
  回滚占用忙点数 INTEGER NOT NULL DEFAULT 0,
  注入点 TEXT NOT NULL DEFAULT '',
  尝试时 TEXT NOT NULL,
  完票时 TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS 卸载在途票 (
  挂载号 TEXT PRIMARY KEY,
  尝试号 TEXT NOT NULL,
  锁名 TEXT NOT NULL DEFAULT '',
  起票时 TEXT NOT NULL
);
"""


class 票失败(Exception):
    """同票内可回滚失败：携带失败码，服务层捕获后整票回滚并落账。"""

    def __init__(self, 码: str, http码: int = 409):
        super().__init__(码)
        self.码 = 码
        self.http码 = http码


def 此刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 新尝试号() -> str:
    return Z.尝试号前缀 + uuid.uuid4().hex[:12]


def 初始化() -> None:
    with 连接() as c:
        c.executescript(建表)
        c.commit()


def _占用数(c, 挂载号: str) -> int:
    return c.execute(
        "SELECT COUNT(*) n FROM 忙点闸 WHERE 挂载号=? AND 状态=?",
        (挂载号, Z.忙点_占用),
    ).fetchone()["n"]


def _落账(
    c,
    *,
    尝试号: str,
    挂载号: str,
    政策: str,
    结果: str,
    失败码: str,
    回滚否: bool,
    锁名: str,
    前状态: str,
    前占用: int,
    回滚状态: str,
    回滚占用: int,
    注入点: str,
) -> None:
    c.execute(
        """INSERT INTO 卸载尝试账(
             尝试号,挂载号,水位政策,结果,失败码,回滚否,锁名,
             点卸前挂载状态,点卸前占用忙点数,
             回滚挂载状态,回滚占用忙点数,注入点,尝试时,完票时)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            尝试号, 挂载号, 政策, 结果, 失败码, 1 if 回滚否 else 0, 锁名,
            前状态, 前占用, 回滚状态, 回滚占用, 注入点,
            此刻(), 此刻(),
        ),
    )


def 开卸载票(挂载号: str, 政策: str = Z.默认政策, 注入: str = "") -> dict:
    """开一张同票同成败的卸载票。

    返回最终核对视图（含尝试号、回滚否、水位、valid）。
    失败抛 :class:`票失败`，调用方转 HTTP 码；失败票同样落账。
    """
    if 政策 not in Z.政策集合:
        raise ValueError(f"未知水位政策: {政策}")
    if 注入 and 注入 not in Z.注入集合:
        raise ValueError(f"未知注入点: {注入}")
    码表 = 码A if 政策 == Z.政策_卸成才算成 else 码B
    尝试号 = 新尝试号()

    with 连接() as c:
        c.execute("BEGIN IMMEDIATE")
        
        锁 = c.execute(
            "SELECT 尝试号 FROM 卸载在途票 WHERE 挂载号=?", (挂载号,)
        ).fetchone()
        if 锁 is not None:
            c.execute("COMMIT")
            raise 票失败(码表.E_TICKET_LOCKED, 409)

        m = c.execute(
            "SELECT * FROM 挂载账 WHERE 挂载号=?", (挂载号,)
        ).fetchone()
        if m is None:
            c.execute("COMMIT")
            raise 票失败(码表.E_NOT_MOUNTED, 404)
        if m["状态"] != Z.挂载_已挂:
            c.execute("COMMIT")
            raise 票失败(码表.E_NOT_MOUNTED, 400)

        
        前状态 = m["状态"]
        前占用 = _占用数(c, 挂载号)

        c.execute(
            "INSERT INTO 卸载在途票(挂载号,尝试号,锁名,起票时) VALUES (?,?,?,?)",
            (挂载号, 尝试号, Z.夹具锁 if 注入 else "", 此刻()),
        )
        try:
            if 政策 == Z.政策_卸成才算成:
                结果, 失败码 = _跑卸成才算成(c, 尝试号, 挂载号, 注入, 码表)
            else:
                结果, 失败码 = _跑先清占用(c, 尝试号, 挂载号, 注入, 码表)

            
            后占用 = _占用数(c, 挂载号)
            后状态 = c.execute(
                "SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
            ).fetchone()["状态"]
            if 后状态 == Z.挂载_已卸 and 后占用 > 0:
                
                raise 票失败(码表.E_CONCURRENT_BUSY)
            if 后状态 == Z.挂载_已挂 and 后占用 != 前占用:
                raise 票失败(码表.E_CONCURRENT_BUSY)

            c.execute("DELETE FROM 卸载在途票 WHERE 挂载号=?", (挂载号,))
            _落账(
                c, 尝试号=尝试号, 挂载号=挂载号, 政策=政策,
                结果=Z.尝试_成功, 失败码="", 回滚否=False,
                锁名=Z.夹具锁 if 注入 else "",
                前状态=前状态, 前占用=前占用,
                回滚状态="", 回滚占用=0, 注入点=注入,
            )
            c.execute("COMMIT")
        except 票失败 as e:
            c.execute("ROLLBACK TO SAVEPOINT sp_uat")
            c.execute("RELEASE SAVEPOINT sp_uat")
            
            回滚状态 = c.execute(
                "SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
            ).fetchone()["状态"]
            回滚占用 = _占用数(c, 挂载号)
            c.execute("DELETE FROM 卸载在途票 WHERE 挂载号=?", (挂载号,))
            _落账(
                c, 尝试号=尝试号, 挂载号=挂载号, 政策=政策,
                结果=Z.尝试_回滚, 失败码=e.码, 回滚否=True,
                锁名=Z.夹具锁 if 注入 else "",
                前状态=前状态, 前占用=前占用,
                回滚状态=回滚状态, 回滚占用=回滚占用, 注入点=注入,
            )
            c.execute("COMMIT")
            return _核对视图(c, 尝试号, 挂载号, 回滚=True, 失败码=e.码)

    with 连接() as c:
        return _核对视图(c, 尝试号, 挂载号, 回滚=False, 失败码="")


def _跑卸成才算成(c, 尝试号, 挂载号, 注入, 码表):
    """政策一：忙点检查与改已卸同成败。"""
    c.execute("SAVEPOINT sp_uat")
    
    if _占用数(c, 挂载号) > 0:
        raise 票失败(码表.E_BUSY_BLOCK)
    
    if 注入 == Z.注入_清忙失败:
        raise 票失败(码表.E_CLEAR_BUSY)
    c.execute(
        "UPDATE 忙点闸 SET 状态=?, 释放时=? WHERE 挂载号=? AND 状态=?",
        (Z.忙点_已释放, 此刻(), 挂载号, Z.忙点_占用),
    )
    
    if 注入 == Z.注入_改已卸失败:
        raise 票失败(码表.E_MARK_UMOUNTED)
    if 注入 == Z.注入_并发占忙:
        
        c.execute(
            "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,?,?)",
            ("busy-" + uuid.uuid4().hex[:8], 挂载号, "并发再占忙(注入)", Z.忙点_占用, 此刻()),
        )
        raise 票失败(码表.E_CONCURRENT_BUSY)
    c.execute(
        "UPDATE 挂载账 SET 状态=?, 卸载时=? WHERE 挂载号=?",
        (Z.挂载_已卸, 此刻(), 挂载号),
    )
    return Z.尝试_成功, ""


def _跑先清占用(c, 尝试号, 挂载号, 注入, 码表):
    """政策二：先清占用，清忙成功与改已卸仍须同成败。"""
    c.execute("SAVEPOINT sp_uat")
    if _占用数(c, 挂载号) > 0:
        if 注入 == Z.注入_清忙失败:
            raise 票失败(码表.E_CLEAR_BUSY)
        
        c.execute(
            "UPDATE 忙点闸 SET 状态=?, 释放时=? WHERE 挂载号=? AND 状态=?",
            (Z.忙点_已释放, 此刻(), 挂载号, Z.忙点_占用),
        )
        if _占用数(c, 挂载号) != 0:
            raise 票失败(码表.E_CLEAR_BUSY)
    elif 注入 == Z.注入_清忙失败:
        raise 票失败(码表.E_CLEAR_BUSY)

    
    if 注入 == Z.注入_并发占忙:
        c.execute(
            "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,?,?)",
            ("busy-" + uuid.uuid4().hex[:8], 挂载号, "清忙后并发再占忙(注入)", Z.忙点_占用, 此刻()),
        )
        raise 票失败(码表.E_CONCURRENT_BUSY)
    if 注入 == Z.注入_改已卸失败:
        raise 票失败(码表.E_MARK_UMOUNTED)
    c.execute(
        "UPDATE 挂载账 SET 状态=?, 卸载时=? WHERE 挂载号=?",
        (Z.挂载_已卸, 此刻(), 挂载号),
    )
    return Z.尝试_成功, ""


def 占忙(c, 挂载号: str, 占用说明: str) -> dict:
    """占忙点：必须在挂载行锁外复核已挂，且与卸载票互斥。

    由路由层在自身事务内调用；若该挂载有在途卸载票则拒绝（失败闭）。
    """
    锁 = c.execute(
        "SELECT 1 FROM 卸载在途票 WHERE 挂载号=?", (挂载号,)
    ).fetchone()
    if 锁 is not None:
        raise 票失败(码A.E_TICKET_LOCKED, 409)
    m = c.execute(
        "SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
    ).fetchone()
    if m is None:
        raise 票失败(码A.E_NOT_MOUNTED, 404)
    if m["状态"] != Z.挂载_已挂:
        raise 票失败(码A.E_NOT_MOUNTED, 400)
    bid = "busy-" + uuid.uuid4().hex[:8]
    c.execute(
        "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,?,?)",
        (bid, 挂载号, 占用说明, Z.忙点_占用, 此刻()),
    )
    return bid


def _核对视图(c, 尝试号: str, 挂载号: str, *, 回滚: bool, 失败码: str) -> dict:
    t = c.execute(
        "SELECT * FROM 卸载尝试账 WHERE 尝试号=?", (尝试号,)
    ).fetchone()
    m = c.execute(
        "SELECT * FROM 挂载账 WHERE 挂载号=?", (挂载号,)
    ).fetchone()
    占用 = _占用数(c, 挂载号)
    挂载状态 = m["状态"] if m else ""
    
    账自洽 = not (挂载状态 == Z.挂载_已卸 and 占用 > 0)
    
    
    回滚到位 = True
    if 回滚 and t is not None:
        回滚到位 = (
            t["回滚挂载状态"] == t["点卸前挂载状态"]
            and t["回滚占用忙点数"] == t["点卸前占用忙点数"]
        )
    valid = bool(账自洽 and 回滚到位 and t is not None)
    return {
        "尝试号": 尝试号,
        "挂载号": 挂载号,
        "挂载状态": 挂载状态,
        "占用忙点数": 占用,
        "回滚否": 回滚,
        "失败码": 失败码,
        "valid": valid,
        "水位政策": t["水位政策"] if t else "",
        "点卸前": {
            "挂载状态": t["点卸前挂载状态"] if t else "",
            "占用忙点数": t["点卸前占用忙点数"] if t else 0,
        },
        "回滚水位": {
            "挂载状态": t["回滚挂载状态"] if t else "",
            "占用忙点数": t["回滚占用忙点数"] if t else 0,
        },
    }


def 查尝试(尝试号: str) -> dict | None:
    if not 尝试号.startswith(Z.尝试号前缀):
        return None
    with 连接() as c:
        t = c.execute(
            "SELECT * FROM 卸载尝试账 WHERE 尝试号=?", (尝试号,)
        ).fetchone()
        if t is None:
            return None
        m = c.execute(
            "SELECT * FROM 挂载账 WHERE 挂载号=?", (t["挂载号"],)
        ).fetchone()
        占用 = _占用数(c, t["挂载号"])
        挂载状态 = m["状态"] if m else ""
        账自洽 = not (挂载状态 == Z.挂载_已卸 and 占用 > 0)
        回滚 = bool(t["回滚否"])
        回滚到位 = True
        if 回滚:
            
            回滚到位 = (
                t["回滚挂载状态"] == t["点卸前挂载状态"]
                and t["回滚占用忙点数"] == t["点卸前占用忙点数"]
            )
        return {
            "尝试号": t["尝试号"],
            "挂载号": t["挂载号"],
            "挂载状态": 挂载状态,
            "占用忙点数": 占用,
            "回滚否": 回滚,
            "结果": t["结果"],
            "失败码": t["失败码"],
            "锁名": t["锁名"],
            "valid": bool(账自洽 and 回滚到位),
            "水位政策": t["水位政策"],
            "注入点": t["注入点"],
            "尝试时": t["尝试时"],
            "完票时": t["完票时"],
            "点卸前": {
                "挂载状态": t["点卸前挂载状态"],
                "占用忙点数": t["点卸前占用忙点数"],
            },
            "回滚水位": {
                "挂载状态": t["回滚挂载状态"],
                "占用忙点数": t["回滚占用忙点数"],
            },
        }


def 尝试列表() -> list[dict]:
    with 连接() as c:
        rows = c.execute(
            "SELECT * FROM 卸载尝试账 ORDER BY 尝试时 DESC"
        ).fetchall()
        return [dict(r) for r in rows]
