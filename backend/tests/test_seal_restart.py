"""忙点卸封〔21〕· 掐断重启对账。

模拟两种被掐断的中间态，拉起后必须：
* 半截封印（有活封印、挂载仍非已卸）→ 退回卸前（已挂），不冒充已卸；
* 已卸却无封印（缺口）→ 拉起仍不得假已卸（灯灭、钉缺口、错码可查）。

运行：
    .venv/bin/python tests/test_seal_restart.py
"""
from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data-seal-restart-test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["数据目录"] = str(TMP)
os.environ["预置目录"] = str(ROOT.parent / "fixtures")

封印缺失 = "忙点卸封缺失"


def _建挂载(c) -> str:
    ns = c.post("/演示/入册", json={"别名": "重启"}).json()
    return c.post(
        "/演示/申请挂载",
        json={"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
    ).json()["挂载号"]


def _重放启动对账():
    """模拟掐断后重启：关闭当前连接池，重新执行 startup 的初始化+对账。"""
    from app.modules import tip_03_busy_half_umount as tip03
    tip03.初始化()


def 半截封印退回卸前() -> None:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import 连接

    with TestClient(app) as c:
        mid = _建挂载(c)
        # 直接伪造半截态：活封印存在，但挂载仍为已挂（模拟卸写与封印补登之间的窗口）
        with 连接() as conn:
            conn.execute(
                "INSERT INTO 忙点卸封表(挂载号,集合摘要,封印号,状态,时刻,载荷)"
                " VALUES (?,?,?,?,?,'{}')",
                (mid, "", "seal-half-" + mid[-6:], "已封", ""),
            )
            conn.commit()
        # 拉起前：仍显示已挂（未冒充已卸）
        assert c.get(f"/mnt/{mid}/核对").json()["挂载状态"] == "已挂"

        _重放启动对账()

        # 拉起后：挂载退回卸前（已挂），不冒充已卸；半截封印已撤销（非活证据）
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["挂载状态"] == "已挂", 核
        assert 核["已卸灯"] is False, 核
        assert 核["封印有无"] is False, ("半截封印退回卸前应无活封印", 核)
        assert 核["缺口"] is False, 核
        # 半截退回后可正常再卸；成功票再留下一枚活封印
        v = c.post(f"/mnt/{mid}/umount/ticket", json={}).json()
        assert v["挂载状态"] == "已卸" and v["封印号"], v
    print("重启·半截封印退回卸前 OK")


def 已卸缺口拉起禁假已卸() -> None:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import 连接

    with TestClient(app) as c:
        mid = _建挂载(c)
        c.post(f"/mnt/{mid}/umount")
        # 掐断后封印丢失，但挂载已落「已卸」
        with 连接() as conn:
            conn.execute("DELETE FROM 忙点卸封表 WHERE 挂载号=?", (mid,))
            conn.commit()

        _重放启动对账()

        # 拉起后：仍不得假已卸——灯灭，缺口可查，错码=忙点卸封缺失
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["挂载状态"] == "已卸", 核
        assert 核["已卸灯"] is False, ("拉起后不得假已卸", 核)
        assert 核["缺口"] is True and 核["错码"] == 封印缺失, 核
        # 再占被整拒（同票卸封臂）
        r = c.post("/演示/占忙点", json={"挂载号": mid, "占用说明": "重启再占"})
        assert r.status_code == 409 and 封印缺失 in r.text, r.text
        # 载界验钉缺口
        ov = c.get("/载界验").json()
        assert ov["valid"] is False and any(封印缺失 in x for x in ov["issues"]), ov
    print("重启·已卸缺口拉起禁假已卸 OK")


if __name__ == "__main__":
    半截封印退回卸前()
    已卸缺口拉起禁假已卸()
    print("RESTART ALL OK")
