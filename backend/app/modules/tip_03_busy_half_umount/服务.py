"""忙点半截卸载 · 失败闭服务（tip_03 核心）。

不变式（硬约束）：
1. 改已卸与清占忙同票同成败——一个 SQLite 事务 + 保存点，任一失败整票
   回到点卸载前水位，绝不出现“已卸仍留占用”或“占用已清却仍显示已挂”；
2. 卸载与占忙并发失败闭：挂载行级在途票锁把并发请求线性化，忙点检查在
   锁内复核，占忙必须看到已挂才能落账，杜绝半截成功；
3. 每张卸载票落「卸载尝试账」，尝试号 ``uat-`` 前缀，回滚票带点卸前水位
   快照（挂载状态 + 占用忙点数），尝试号可回查；
4. 本刀口仅 已挂/已卸 两终态，无任何延迟/懒卸中间态。

硬约束〔21〕·同票卸封臂：
5. **卸成与封印同笔**：改已卸后在同一保存点内补登封印（挂载号 + 卸时忙点
   集合摘要 + 封印时刻），并回填尝试账的封印号；封印补登失败整票回滚
   到卸前，绝不留下「已卸 + 封印空」；
6. 封印写入只有 ``忙点卸封.记封印`` 一个点，本模块不另写封印；
7. 已卸载下再占忙一律整拒（错码 ``忙点卸封缺失``），无证不得恢复可占态。
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from app.db import 连接
from app.modules import 忙点卸封 as 卸封

from . import 状态 as Z
from . import 失败码_卸成才算成 as 码A
from . import 失败码_先清占用 as 码B

建表 = """
CREATE TABLE IF NOT EXISTS 卸载尝试账 (
  尝试号 TEXT PRIMARY KEY,
  挂载号 TEXT NOT NULL,
  封印号 TEXT NOT NULL DEFAULT '',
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

# 旧库缺列时补齐（幂等）
_尝试账补列 = (
    ("封印号", "TEXT NOT NULL DEFAULT ''"),
    ("注入点", "TEXT NOT NULL DEFAULT ''"),
)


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
        列 = {r[1] for r in c.execute("PRAGMA table_info(卸载尝试账)").fetchall()}
        for 名, 型 in _尝试账补列:
            if 名 not in 列:
                c.execute(f"ALTER TABLE 卸载尝试账 ADD COLUMN {名} {型}")
        卸封.初始化(c)
        # 启动对账：半截封印退回卸前；已卸缺口钉缺口（拉起禁假已卸）
        卸封.对账(c)
        c.commit()


def _占用数(c, 挂载号: str) -> int:
    return c.execute(
        "SELECT COUNT(*) n FROM 忙点闸 WHERE 挂载号=? AND 状态=?",
        (挂载号, Z.忙点_占用),
    ).fetchone()["n"]


def _占用忙点号(c, 挂载号: str) -> list[str]:
    return [
        r["忙点号"]
        for r in c.execute(
            "SELECT 忙点号 FROM 忙点闸 WHERE 挂载号=? AND 状态=? ORDER BY 忙点号",
            (挂载号, Z.忙点_占用),
        ).fetchall()
    ]


def _快照摘要(c, 挂载号: str) -> str:
    """卸时忙点集合摘要（取卸前占用集合）。

    每点取占用说明标签（如「甲点」「乙点」「丙点」），缺标签回退忙点号；
    满集按字典序竖线连接。抽掉一点，整段摘要随之改变。
    """
    行 = c.execute(
        "SELECT 忙点号, 占用说明 FROM 忙点闸 WHERE 挂载号=? AND 状态=?",
        (挂载号, Z.忙点_占用),
    ).fetchall()
    标签 = [((r["占用说明"] or "").strip() or r["忙点号"]) for r in 行]
    return 卸封.求摘要(标签)


def _落账(
    c,
    *,
    尝试号: str,
    挂载号: str,
    封印号: str,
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
             尝试号,挂载号,封印号,水位政策,结果,失败码,回滚否,锁名,
             点卸前挂载状态,点卸前占用忙点数,
             回滚挂载状态,回滚占用忙点数,注入点,尝试时,完票时)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (
            尝试号, 挂载号, 封印号, 政策, 结果, 失败码, 1 if 回滚否 else 0, 锁名,
            前状态, 前占用, 回滚状态, 回滚占用, 注入点,
            此刻(), 此刻(),
        ),
    )


def 开卸载票(挂载号: str, 政策: str = Z.默认政策, 注入: str = "") -> dict:
    """开一张同票同成败的卸载票（成功票同票落封印）。

    返回最终核对视图（含尝试号、回滚否、水位、封印号、valid）。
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
        # 卸时忙点集合摘要：取**卸前**忙点集合（清忙会抹掉集合，故先快照）。
        # 字典序竖线连接；抽掉一点，整段摘要随之改变。
        卸时摘要 = _快照摘要(c, 挂载号)

        c.execute(
            "INSERT INTO 卸载在途票(挂载号,尝试号,锁名,起票时) VALUES (?,?,?,?)",
            (挂载号, 尝试号, Z.夹具锁 if 注入 else "", 此刻()),
        )
        try:
            if 政策 == Z.政策_卸成才算成:
                结果, 失败码, 封印号 = _跑卸成才算成(c, 尝试号, 挂载号, 卸时摘要, 注入, 码表)
            else:
                结果, 失败码, 封印号 = _跑先清占用(c, 尝试号, 挂载号, 卸时摘要, 注入, 码表)

            if not 封印号:
                # 卸写已发生却没有封印——整票回滚，绝不提交「已卸 + 封印空」
                raise 票失败(码表.E_SEAL_COMMIT)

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
                c, 尝试号=尝试号, 挂载号=挂载号, 封印号=封印号, 政策=政策,
                结果=Z.尝试_成功, 失败码="", 回滚否=False,
                锁名=Z.夹具锁 if 注入 else "",
                前状态=前状态, 前占用=前占用,
                回滚状态="", 回滚占用=0, 注入点=注入,
            )
            c.execute("COMMIT")
        except 票失败 as e:
            c.execute("ROLLBACK TO SAVEPOINT sp_uat")
            c.execute("RELEASE SAVEPOINT sp_uat")
            # 以保存点回滚后的真实水位重读（注入的并发忙点也随保存点撤销）
            回滚状态 = c.execute(
                "SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
            ).fetchone()["状态"]
            回滚占用 = _占用数(c, 挂载号)
            c.execute("DELETE FROM 卸载在途票 WHERE 挂载号=?", (挂载号,))
            _落账(
                c, 尝试号=尝试号, 挂载号=挂载号, 封印号="", 政策=政策,
                结果=Z.尝试_回滚, 失败码=e.码, 回滚否=True,
                锁名=Z.夹具锁 if 注入 else "",
                前状态=前状态, 前占用=前占用,
                回滚状态=回滚状态, 回滚占用=回滚占用, 注入点=注入,
            )
            c.execute("COMMIT")
            return _核对视图(c, 尝试号, 挂载号, 回滚=True, 失败码=e.码)
        except Exception:
            # 任何非票失败异常（如封印补登底层异常）同样整票回滚，失败闭
            c.execute("ROLLBACK TO SAVEPOINT sp_uat")
            c.execute("RELEASE SAVEPOINT sp_uat")
            c.execute("DELETE FROM 卸载在途票 WHERE 挂载号=?", (挂载号,))
            c.execute("COMMIT")
            raise

    with 连接() as c:
        return _核对视图(c, 尝试号, 挂载号, 回滚=False, 失败码="")


def _落封印(c, 挂载号: str, 尝试号: str, 政策: str, 注入: str, 摘要: str = "") -> str:
    """在保存点内补登封印（唯一写入点经 卸封.记封印）。返回封印号。"""
    if 注入 == Z.注入_封印失败:
        # 硬约束〔21〕：卸写已发生、封印补登失败——抛出让整票回滚到卸前
        raise 票失败(码A.E_SEAL_COMMIT if 政策 == Z.政策_卸成才算成 else 码B.E_SEAL_COMMIT)
    seal = 卸封.记封印(
        c, 挂载号=挂载号, 集合摘要=摘要, 尝试号=尝试号,
        政策=政策, 占用数=(len(摘要.split("|")) if 摘要 else 0),
    )
    return seal["封印号"]


def _跑卸成才算成(c, 尝试号, 挂载号, 卸时摘要, 注入, 码表):
    """政策一：忙点检查与改已卸（并同票封印）同成败。"""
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
    封印号 = _落封印(c, 挂载号, 尝试号, Z.政策_卸成才算成, 注入, 卸时摘要)
    return Z.尝试_成功, "", 封印号


def _跑先清占用(c, 尝试号, 挂载号, 卸时摘要, 注入, 码表):
    """政策二：先清占用，清忙成功与改已卸（并同票封印）仍须同成败。"""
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
    封印号 = _落封印(c, 挂载号, 尝试号, Z.政策_先清占用, 注入, 卸时摘要)
    return Z.尝试_成功, "", 封印号


def 占忙(c, 挂载号: str, 占用说明: str) -> dict:
    """占忙点：必须在挂载行锁外复核已挂，且与卸载票互斥。

    由路由层在自身事务内调用；若该挂载有在途卸载票则拒绝（失败闭）。
    同票卸封臂对已卸的处置：
    * 已卸且有活封印 → 整拒（封印未消化前不可占），错码 ``sealed_unmounted``；
    * 已卸却无封印 → 拒绝并钉 ``忙点卸封缺失``（已卸灯**不得**假亮）。
    两者都拒绝再占；前者封印完好，后者即缺口，错码可区分。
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
    if m["状态"] == Z.挂载_已卸:
        核 = 卸封.核验(c, 挂载号)
        if 核["封印有无"]:
            raise 票失败(码A.E_SEALED_UNMOUNTED, 409)
        raise 票失败(码A.E_SEAL_MISSING, 409)
    if m["状态"] != Z.挂载_已挂:
        raise 票失败(码A.E_NOT_MOUNTED, 400)
    bid = "busy-" + uuid.uuid4().hex[:8]
    c.execute(
        "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,?,?)",
        (bid, 挂载号, 占用说明, Z.忙点_占用, 此刻()),
    )
    return bid


def 记缺口(c, 挂载号: str) -> None:
    """补登缺口证据（错码 ``忙点卸封缺失``）。证据仍只落 忙点卸封表 一处。"""
    卸封.记缺口(c, 挂载号)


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
    核 = 卸封.核验(c, 挂载号)
    return {
        "尝试号": 尝试号,
        "挂载号": 挂载号,
        "挂载状态": 挂载状态,
        "占用忙点数": 占用,
        "回滚否": 回滚,
        "失败码": 失败码,
        "valid": valid,
        "水位政策": t["水位政策"] if t else "",
        "封印号": (t["封印号"] if t else "") or "",
        "卸封": 核,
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
        核 = 卸封.核验(c, t["挂载号"])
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
            "封印号": t["封印号"] or "",
            "卸封": 核,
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
