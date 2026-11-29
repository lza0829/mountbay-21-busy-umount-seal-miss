"""忙点卸封〔21〕· 再卸断言（与再占断言分文件）。

覆盖：
* 卸成后再卸：被拒（已卸不是可卸态），且重试后活封印仍唯一、不被改写；
* 封印补登失败回滚后再卸：可重试并成功，同票留下新封印；
* 再卸必须先消化既有封印（同票卸封臂：封印未消化前不可再卸/不可再占）。

运行：
    .venv/bin/python tests/test_seal_reunmount.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data-seal-reunmount-test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["数据目录"] = str(TMP)
os.environ["预置目录"] = str(ROOT.parent / "fixtures")


def _建挂载(c) -> str:
    ns = c.post("/演示/入册", json={"别名": "再卸"}).json()
    return c.post(
        "/演示/申请挂载",
        json={"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
    ).json()["挂载号"]


def 卸成后再卸被拒() -> None:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import 连接

    with TestClient(app) as c:
        mid = _建挂载(c)
        v1 = c.post(f"/mnt/{mid}/umount/ticket", json={}).json()
        assert v1["挂载状态"] == "已卸" and v1["封印号"], v1
        封1 = v1["封印号"]

        # 再卸：已卸不是可卸态 → 拒绝（闭）
        r = c.post(f"/mnt/{mid}/umount/ticket", json={})
        assert r.status_code == 400, (r.status_code, r.text)
        assert "not_mounted" in r.text, r.text

        # 活封印不被再卸改写：仍唯一且封印号不变
        with 连接() as conn:
            活 = conn.execute(
                "SELECT 封印号 FROM 忙点卸封表 WHERE 挂载号=? AND 状态='已封'",
                (mid,),
            ).fetchall()
        assert len(活) == 1 and 活[0]["封印号"] == 封1, [dict(x) for x in 活]
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["已卸灯"] is True and 核["封印号"] == 封1, 核

        # 载界验自洽：成功票均带封印
        assert c.get("/载界验").json()["valid"] is True
    print("再卸·卸成后再卸 OK：拒绝且不改写既有封印")


def 回滚后可重卸并留新封() -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        mid = _建挂载(c)
        # 先注入封印失败得到回滚票
        v = c.post(f"/mnt/{mid}/umount/ticket", json={"注入": "seal_fail"}).json()
        assert v["回滚否"] is True and v["挂载状态"] == "已挂", v

        # 回滚后仍已挂、可重试；重试成功并同票留下新封印
        v2 = c.post(f"/mnt/{mid}/umount/ticket", json={}).json()
        assert v2["回滚否"] is False and v2["挂载状态"] == "已卸", v2
        assert v2["封印号"], v2
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["已卸灯"] is True and 核["封印号"] == v2["封印号"], 核
    print("再卸·回滚后可重卸 OK：重试成功并同票留新封印")


def 封印未消化前禁止再卸() -> None:
    """同票卸封臂：封印是唯一证据，未消化前不可再卸（无重挂，故幂等拒绝）。"""
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        mid = _建挂载(c)
        c.post(f"/mnt/{mid}/umount")
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["封印有无"] is True
        # 已卸拒绝再卸；已卸灯继续亮（证据仍在）
        r = c.post(f"/mnt/{mid}/umount")
        assert r.status_code in (400, 409), (r.status_code, r.text)
        核2 = c.get(f"/mnt/{mid}/核对").json()
        assert 核2["已卸灯"] is True
    print("再卸·封印未消化前 OK：再卸被拒且证据不丢")


if __name__ == "__main__":
    卸成后再卸被拒()
    回滚后可重卸并留新封()
    封印未消化前禁止再卸()
    print("REUNMOUNT ALL OK")
