"""忙点卸封（tip_21 · nn=21）。

一句话不变量
------------
**卸成与封印同笔；封印是「已卸」的唯一证据；无证不得恢复可占态，也不得维持已卸绿。**

拍板（须拍板）
--------------
两条候选臂在「擦封印后再占忙」处分离：

* **同票卸封臂**（本实现选定）：卸成与封印在同一事务落库；擦封印后再占忙
  → **整拒**（HTTP 409，错码 ``忙点卸封缺失``），已卸灯**不得假亮**。
* **缺口占忙臂**（未选）：允许点占，但必须钉住卸封缺口并熄灭已卸宣称。

两臂分开验（见 ``backend/tests/test_seal_reoccupy.py`` 与
``fixtures/21-忙点卸封/占忙缺口册/两臂判别样本.json``），**禁双写**：
封印只有本模块的 :func:`记封印` 一个写入点，且只允许卸成事务调用。

证据只有一个家：``忙点卸封表``。任何页面 / 核对口 / 验账都只从
:func:`核验` 读取派生态，不各自维护「已卸」布尔量（藏徽标不算）。
"""
from __future__ import annotations

import json
import uuid
from datetime import datetime, timezone

# ---- 常量 -----------------------------------------------------------------

启用 = True
NN = "21"
KIND = "busy-umount-seal"
表 = "忙点卸封表"

封印_已封 = "已封"     # 活封印：挂载必须为「已卸」
封印_已消化 = "已消化"  # 已被后续动作消化（本刀口无重挂，保留语义位）
封印_撤销 = "撤销"     # 整票回滚时随事务撤销
封印_缺口 = "缺口"     # 已卸却无封印时补登的缺口证据（可观测、可区分）

错码_卸封缺失 = "忙点卸封缺失"

_建表 = (
    "CREATE TABLE IF NOT EXISTS 忙点卸封表 ("
    "编号 INTEGER PRIMARY KEY AUTOINCREMENT, "
    "挂载号 TEXT, 集合摘要 TEXT, 封印号 TEXT, 状态 TEXT, "
    "时刻 TEXT NOT NULL DEFAULT '', "
    "载荷 TEXT NOT NULL DEFAULT '{}')"
)

# 旧库若只有 编号/时刻/载荷，补齐证据列（幂等）
_补列 = (
    ("挂载号", "TEXT"),
    ("集合摘要", "TEXT"),
    ("封印号", "TEXT"),
    ("状态", "TEXT"),
)


# ---- 基础 -----------------------------------------------------------------

def 表名() -> str:
    return 表


def 时刻() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def 初始化(conn=None) -> None:
    """建表 / 补列 / 建索引（幂等）。``conn`` 为空时自开连接并提交。"""
    自开 = conn is None
    if 自开:
        from app.db import 连接
        conn = 连接()
    try:
        conn.execute(_建表)
        列 = {r[1] for r in conn.execute(f"PRAGMA table_info({表})").fetchall()}
        for 名, 型 in _补列:
            if 名 not in 列:
                conn.execute(f"ALTER TABLE {表} ADD COLUMN {名} {型}")
        conn.execute(
            f"CREATE INDEX IF NOT EXISTS idx_{表}_挂载号 ON {表}(挂载号, 编号)"
        )
        if 自开:
            conn.commit()
    finally:
        if 自开:
            conn.close()


def 对账(c) -> dict:
    """启动对账（在未用连接上执行，由调用方提交）。

    * ``半截封印退回卸前``：已有活封印、但挂载尚未写成「已卸」——瞬时半截，
      拉起时把挂载退回「已挂」（卸前），不冒充已卸。
    * 已卸却无活封印 → 缺口：已卸灯自然熄灭（无证不得维持已卸绿），
      不在这里伪造封印（证据只能来自卸成事务）。

    返回对账摘要（计数）。
    """
    修正 = {"半截退回卸前": 0, "缺口": 0}
    try:
        活封 = c.execute(
            f"SELECT DISTINCT 挂载号 FROM {表} WHERE 状态=? AND 挂载号 IS NOT NULL",
            (封印_已封,),
        ).fetchall()
    except Exception:
        活封 = []
    for row in 活封:
        mid = row[0]
        m = c.execute("SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (mid,)).fetchone()
        if m is not None and m["状态"] != "已卸":
            # 退回卸前：挂载回已挂，且把未随卸成提交的半截封印撤销（不是活证据）
            c.execute("UPDATE 挂载账 SET 状态='已挂', 卸载时='' WHERE 挂载号=?", (mid,))
            c.execute(
                f"UPDATE {表} SET 状态=? WHERE 挂载号=? AND 状态=?",
                (封印_撤销, mid, 封印_已封),
            )
            修正["半截退回卸前"] += 1
    try:
        已卸 = c.execute("SELECT 挂载号 FROM 挂载账 WHERE 状态='已卸'").fetchall()
    except Exception:
        已卸 = []
    for row in 已卸:
        mid = row[0]
        v = 核验(c, mid)
        if v["缺口"]:
            记缺口(c, mid)
            修正["缺口"] += 1
    return 修正


def 求摘要(忙点列表) -> str:
    """忙点集合摘要：字典序 + 竖线连接。

    例：``["丙点", "甲点", "乙点"]`` → ``"丙点|甲点|乙点"``（字典序）。
    抽掉其中一点，整段摘要随之改变（抽样须整段可辨）。
    """
    return "|".join(sorted(str(x) for x in 忙点列表))


# ---- 写：唯一入口（仅卸成事务调用） --------------------------------------

def 记封印(c, *, 挂载号: str, 集合摘要: str,
          尝试号: str = "", 政策: str = "", 占用数: int = 0) -> dict:
    """**唯一封印写入点**。只允许卸成事务在同一事务/保存点内调用。

    写入失败时异常向上抛出，令整票回滚——卸写与封印补登并发失败闭，
    半截封印退回卸前（绝不留下「已卸 + 封印空」）。
    """
    号 = "seal-" + uuid.uuid4().hex[:12]
    时 = 时刻()
    载荷 = json.dumps(
        {"尝试号": 尝试号, "政策": 政策, "占用数": 占用数},
        ensure_ascii=False,
    )
    c.execute(
        f"INSERT INTO {表}(挂载号, 集合摘要, 封印号, 状态, 时刻, 载荷)"
        " VALUES (?,?,?,?,?,?)",
        (挂载号, 集合摘要, 号, 封印_已封, 时, 载荷),
    )
    return {
        "挂载号": 挂载号,
        "集合摘要": 集合摘要,
        "封印号": 号,
        "状态": 封印_已封,
        "时刻": 时,
    }


def 取最新封印(c, 挂载号: str) -> dict | None:
    try:
        r = c.execute(
            f"SELECT * FROM {表} WHERE 挂载号=? ORDER BY 编号 DESC LIMIT 1",
            (挂载号,),
        ).fetchone()
    except Exception:
        return None
    return dict(r) if r else None


def 记缺口(c, 挂载号: str) -> dict | None:
    """补登「缺口」证据（已卸却无活封印）。

    仍写在唯一家 :data:`表`，但**不**冒充活封印：``核验`` 只看 ``已封``。
    幂等：最新一条已是缺口则不重复写。仅当挂载确为「已卸」且无活封印时写。
    """
    v = 核验(c, 挂载号)
    if not v["缺口"]:
        return None
    最新 = 取最新封印(c, 挂载号)
    if 最新 and 最新.get("状态") == 封印_缺口:
        return 最新
    时 = 时刻()
    c.execute(
        f"INSERT INTO {表}(挂载号, 集合摘要, 封印号, 状态, 时刻, 载荷)"
        " VALUES (?,?,?,?,?,?)",
        (挂载号, v["集合摘要"], "", 封印_缺口, 时,
         json.dumps({"错码": 错码_卸封缺失}, ensure_ascii=False)),
    )
    return {"挂载号": 挂载号, "状态": 封印_缺口, "时刻": 时}


# ---- 读：只读核证（唯一派生态来源） --------------------------------------

def 核验(c, 挂载号: str) -> dict:
    """只读核证〔21〕：交回 挂载号 / 集合摘要 / 封印有无 / 已卸灯 / 核对位。

    * ``已卸灯``：仅当 挂载状态 == 已卸 **且** 存在活封印时为真——
      无证不得维持已卸绿。
    * ``缺口``：已卸却无活封印（错码 ``忙点卸封缺失``）。
    * ``核对位``：稳定的可核对串，缺口与整封必须可区分。
    """
    m = c.execute(
        "SELECT 状态 FROM 挂载账 WHERE 挂载号=?", (挂载号,)
    ).fetchone()
    状态 = m["状态"] if m is not None else ""
    封印 = 取最新封印(c, 挂载号)
    有效封印 = 封印 if (封印 and 封印.get("状态") == 封印_已封) else None
    有封 = 有效封印 is not None
    已卸 = 状态 == "已卸"
    已卸灯 = bool(已卸 and 有封)
    缺口 = bool(已卸 and not 有封)
    摘要 = (有效封印.get("集合摘要") or "") if 有效封印 else ""
    核对位 = (
        f"{挂载号}:{'封' if 有封 else '缺'}:"
        f"{'亮' if 已卸灯 else '灭'}:{摘要 or '空'}"
    )
    return {
        "挂载号": 挂载号,
        "挂载状态": 状态,
        "集合摘要": 摘要,
        "摘要": 摘要,
        "封印有无": 有封,
        "封印号": (有效封印.get("封印号") or "") if 有效封印 else "",
        "封印时刻": (有效封印.get("时刻") or "") if 有效封印 else "",
        "封印状态": (有效封印.get("状态") or "") if 有效封印 else "",
        "已卸灯": 已卸灯,
        "缺口": 缺口,
        "核对位": 核对位,
        "错码": (错码_卸封缺失 if 缺口 else ""),
    }


def 卸成后再占放行(conn, 键: str = "") -> bool:
    """兼容所用的薄闸：仅当挂载仍「已挂」且无活封印时放行再占忙。

    真正的拒绝原因由 :func:`核验` 给出，路由层据此区分
    「已卸(封印有效)」与「已卸缺封印(忙点卸封缺失)」。
    ``conn`` 为空即失败闭（不得空连接放行）。
    """
    if conn is None or not 键:
        return False
    try:
        v = 核验(conn, 键)
    except Exception:
        return False
    return v["挂载状态"] == "已挂" and not v["封印有无"]


# ---- 设备巡检面（保留旧接口，接线后如实反映） ----------------------------

def _全部封印(conn) -> list[dict]:
    try:
        return [dict(r) for r in conn.execute(
            f"SELECT * FROM {表} ORDER BY 编号 DESC LIMIT 200"
        )]
    except Exception:
        return []


def 查现场(conn, 键: str | None = None) -> dict:
    rows = _全部封印(conn)
    if 键:
        v = 核验(conn, 键)
        v.update({
            "证明": [r for r in rows if r.get("挂载号") == 键],
            "闸口": "同票卸封臂·擦封再占整拒",
            "接写": True,
            "nn": NN,
            "kind": KIND,
            "valid": (v["挂载状态"] == "已挂" and not v["封印有无"])
            or (v["挂载状态"] == "已卸" and v["封印有无"]),
        })
        return v
    活封 = [r for r in rows if r.get("状态") == 封印_已封]
    return {
        "证明": rows,
        "闸口": "同票卸封臂·擦封再占整拒",
        "接写": True,
        "nn": NN,
        "kind": KIND,
        "valid": True,
        "汇总": {
            "封印数": len(活封),
            "封印挂载号": sorted({r.get("挂载号") for r in 活封 if r.get("挂载号")}),
        },
    }


def 巡检包(payload: dict | None = None) -> dict:
    base = {
        "kind": KIND,
        "nn": NN,
        "linked": True,
        "enforce": True,
        "臂": "同票卸封臂",
        "擦封再占": "整拒",
        "禁双写": True,
        "证据家": 表,
        "matrix": [i * i for i in range(12)],
        "slots": [f"s-{i}" for i in range(16)],
    }
    if payload:
        base.update(payload)
    return base


def 现场摘要() -> dict:
    return {
        "nn": NN,
        "mod": "忙点卸封",
        "table": 表,
        "臂": "同票卸封臂",
        "checklist": list(range(24)),
        "vectors": [{"k": i, "v": i * 3} for i in range(18)],
    }
