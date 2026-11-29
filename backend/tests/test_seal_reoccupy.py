"""忙点卸封〔21〕· 再占断言（与再卸断言分文件）。

消费夹具分册：
* ``fixtures/21-忙点卸封/卸封同票册/同票样本.json``：卸成与封印同笔、摘要整段可辨；
* ``fixtures/21-忙点卸封/占忙缺口册/缺口与两臂样本.json``：擦封再占须按选定 21 臂收口。

选定臂 = **同票卸封臂**：擦封印后再占忙 **整拒**（忙点卸封缺失），已卸灯 **灭**。
两臂在本脚本分开验（另一臂「可点但灯灭」不得在本基线成立），禁双写。

运行：
    .venv/bin/python tests/test_seal_reoccupy.py
"""
from __future__ import annotations

import json
import os
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data-seal-reoccupy-test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["数据目录"] = str(TMP)
os.environ["预置目录"] = str(ROOT.parent / "fixtures")

FIX = Path(os.environ["预置目录"]) / "21-忙点卸封"
同票 = FIX / "卸封同票册" / "同票样本.json"
缺口 = FIX / "占忙缺口册" / "缺口与两臂样本.json"

封印缺失 = "忙点卸封缺失"


def _加载(p: Path) -> dict:
    with open(p, "r", encoding="utf-8") as f:
        return json.load(f)


def _建挂载(c, 名: str = "再占") -> str:
    ns = c.post("/演示/入册", json={"别名": 名}).json()
    return c.post(
        "/演示/申请挂载",
        json={"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
    ).json()["挂载号"]


def _种忙点(忙点号列表: list[str], 挂载号: str) -> None:
    """按指定标签种占用（用于摘要整段可辨样本）。忙点号=标签，占用说明=标签。"""
    from app.db import 连接
    with 连接() as conn:
        for 号 in 忙点号列表:
            conn.execute("DELETE FROM 忙点闸 WHERE 忙点号=?", (号,))
            conn.execute(
                "INSERT INTO 忙点闸(忙点号,挂载号,占用说明,状态,占用时) VALUES (?,?,?,?, '')",
                (号, 挂载号, 号, "占用"),
            )
        conn.commit()


def 卸封同票册() -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        for 样本 in _加载(同票)["样本"]:
            mid = _建挂载(c)
            忙点 = 样本["前置"]["忙点"]
            if 忙点:
                _种忙点(忙点, mid)
            v = c.post(
                f"/mnt/{mid}/umount/ticket",
                json={"水位政策": 样本["水位政策"], "注入": 样本["注入"]},
            ).json()
            e = 样本["期望"]
            名 = 样本["名"]

            assert v["回滚否"] is e["回滚否"], (名, v)
            assert v["挂载状态"] == e["挂载状态"], (名, v)
            核 = v["卸封"]
            assert 核["封印有无"] is e["封印有无"], (名, 核)
            assert 核["已卸灯"] is e["已卸灯"], (名, 核)
            if "集合摘要" in e:
                assert 核["集合摘要"] == e["集合摘要"], (名, 核["集合摘要"], e["集合摘要"])
            if "集合摘要不得等于" in e:
                assert 核["集合摘要"] != e["集合摘要不得等于"], (名, 核["集合摘要"])

            # 同票：成功票尝试账落封印号，且与实际活封印一致
            if e["回滚否"] is False:
                assert v["封印号"], (名, "成功票缺封印号")
                assert v["封印号"] == 核["封印号"], (名, v["封印号"], 核["封印号"])
            else:
                assert not v["封印号"], (名, "回滚票不得留封印号")

            # 再占忙：成功票整拒；回滚后可占
            再 = e["再占忙"]
            r = c.post("/演示/占忙点", json={"挂载号": mid, "占用说明": "卸封同票册再占"})
            if 再["允许"]:
                assert r.status_code == 200, (名, r.status_code, r.text)
            else:
                assert r.status_code == 409, (名, r.status_code, r.text)
                assert 再["错码前缀"] in r.text, (名, r.text)
                # 已卸灯不得假亮：拒绝再占后仍必须核到活封印
                核2 = c.get(f"/mnt/{mid}/核对").json()
                assert 核2["已卸灯"] is True and 核2["封印有无"] is True, (名, 核2)

        # 载界验自洽（成功票均带封印）
        ov = c.get("/载界验").json()
        assert ov["valid"] is True, ov
    print("卸封同票册 OK：卸成与封印同笔，摘要整段可辨，封印补登失败整票回滚")


def 占忙缺口册_选定臂() -> None:
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import 连接

    with TestClient(app) as c:
        for 样本 in _加载(缺口)["选定臂样本"]:
            mid = _建挂载(c)
            # 先卸成（产生活封印），再擦封印，制造缺口
            v = c.post(f"/mnt/{mid}/umount").json()
            assert c.get(f"/mnt/{mid}/核对").json()["已卸灯"] is True
            with 连接() as conn:
                conn.execute("DELETE FROM 忙点卸封表 WHERE 挂载号=?", (mid,))
                conn.commit()

            核 = c.get(f"/mnt/{mid}/核对").json()
            e = 样本["期望"]
            assert 核["缺口"] is True, (样本["名"], 核)
            assert 核["已卸灯"] is e["已卸灯"], (样本["名"], 核)
            assert 核["封印有无"] is False, (样本["名"], 核)
            assert e["核对位含"] in 核["核对位"], (样本["名"], 核["核对位"])
            assert 核["错码"] == 封印缺失, (样本["名"], 核)

            # 同票卸封臂：擦封再占整拒
            r = c.post("/演示/占忙点", json={"挂载号": mid, "占用说明": "擦封再占"})
            assert r.status_code == 409, (样本["名"], r.status_code, r.text)
            assert e["再占忙"]["错码前缀"] in r.text, (样本["名"], r.text)

            # 缺口证据补登（落在唯一家，状态=缺口，不冒充活封印）
            核3 = c.get(f"/mnt/{mid}/核对").json()
            assert 核3["缺口"] is True and 核3["已卸灯"] is False, (样本["名"], 核3)
            with 连接() as conn:
                行 = conn.execute(
                    "SELECT 状态 FROM 忙点卸封表 WHERE 挂载号=? ORDER BY 编号 DESC LIMIT 1",
                    (mid,),
                ).fetchone()
            assert 行 is not None and 行["状态"] == "缺口", (样本["名"], dict(行) if 行 else None)

        # 载界验必须钉出缺口（无证不得维持已卸绿）
        ov = c.get("/载界验").json()
        assert ov["valid"] is False, ov
        assert any(封印缺失 in x for x in ov["issues"]), ov["issues"]
    print("占忙缺口册 OK：擦封再占整拒（同票卸封臂），已卸灯灭，缺口证据可观测")


def 两臂判别() -> None:
    """两臂分开验：本基线只允许同票卸封臂；缺口占忙臂必须不成立。"""
    from fastapi.testclient import TestClient
    from app.main import app
    from app.db import 连接

    判别 = _加载(缺口)["两臂判别样本"][0]["两臂"]
    同票臂 = 判别["同票卸封臂"]
    缺口臂 = 判别["缺口占忙臂"]
    assert 同票臂["再占忙"] == "整拒" and 缺口臂["再占忙"] == "可点"
    assert 同票臂["再占忙"] != 缺口臂["再占忙"], "两臂必须分离"

    with TestClient(app) as c:
        mid = _建挂载(c)
        c.post(f"/mnt/{mid}/umount")
        with 连接() as conn:
            conn.execute("DELETE FROM 忙点卸封表 WHERE 挂载号=?", (mid,))
            conn.commit()
        r = c.post("/演示/占忙点", json={"挂载号": mid, "占用说明": "两臂判别"})
        # 判据一：再占忙是否整拒 → 整拒，则同票臂成立
        整拒 = r.status_code == 409
        # 判据二：已卸灯是否点亮 → 必须灭
        核 = c.get(f"/mnt/{mid}/核对").json()
        灯亮 = 核["已卸灯"]
        assert 整拒 is True, ("缺口占忙臂不得成立：再占必须整拒", r.status_code)
        assert 灯亮 is False, ("两臂都要求已卸灯灭，不得假亮", 核)
    print("两臂判别 OK：擦封再占整拒（非同票臂不成立），已卸灯灭")


def 无忙对照占忙钮不可用() -> None:
    """无忙对照：已卸条目即便无忙点也不得占忙（占忙钮可用性=后端拒绝语义）。"""
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        mid = _建挂载(c)
        # 先造无封印缺口（无忙对照）：已卸 + 无封印 + 无忙点
        from app.db import 连接
        with 连接() as conn:
            conn.execute("UPDATE 挂载账 SET 状态='已卸' WHERE 挂载号=?", (mid,))
            conn.commit()
        核 = c.get(f"/mnt/{mid}/核对").json()
        assert 核["占用忙点数"] == 0 and 核["缺口"] is True, 核
        r = c.post("/演示/占忙点", json={"挂载号": mid, "占用说明": "无忙对照"})
        assert r.status_code == 409 and 封印缺失 in r.text, r.text
    print("无忙对照 OK：无忙点也不得占忙（缺口必须整拒）")


if __name__ == "__main__":
    卸封同票册()
    占忙缺口册_选定臂()
    两臂判别()
    无忙对照占忙钮不可用()
    print("REOCCUPY ALL OK")
