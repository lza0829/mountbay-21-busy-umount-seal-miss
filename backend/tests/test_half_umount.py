
"""忙点半截卸载（tip_03）两套预置，可直接：

    .venv/bin/python tests/test_half_umount.py

预置一：卸载尝试账/状态机物化 + 核对口（驱动 fixtures/03-busy-half-umount）
预置二：卸载与再占忙真实并发交错自动化（失败闭压测）

约束自检：
* 尝试号一律 uat- 前缀；本测试不读、不引用任何 lazy/延迟态；
* 成功样本与失败闭样本来自分文件 fixtures；
* 总览已挂徽标瞬时同源单独断言。
"""
from __future__ import annotations

import json
import os
import shutil
import sys
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data-half-umount-test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["数据目录"] = str(TMP)
os.environ["预置目录"] = str(ROOT.parent / "fixtures")

FIX = Path(os.environ["预置目录"]) / "03-busy-half-umount" / "half-umount"


def _加载(名: str) -> dict:
    with open(FIX / 名, "r", encoding="utf-8") as f:
        return json.load(f)


def 预置一_尝试账核对() -> None:
    from fastapi.testclient import TestClient
    from app.main import app

    with TestClient(app) as c:
        ns = c.post("/演示/入册", json={"别名": "夹具名空间"}).json()

        def 建挂载(占用数: int) -> str:
            m = c.post(
                "/演示/申请挂载",
                json={"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
            ).json()
            for _ in range(占用数):
                rr = c.post("/演示/占忙点", json={"挂载号": m["挂载号"], "占用说明": "夹具占用"})
                assert rr.status_code == 200, rr.text
            chk = c.get(f"/mnt/{m['挂载号']}/核对").json()
            assert chk["挂载状态"] == "已挂" and chk["占用忙点数"] == 占用数, chk
            return m["挂载号"]

        def 跑(样本: dict) -> dict:
            mid = 建挂载(样本["前置"]["占用忙点数"])
            r = c.post(
                f"/mnt/{mid}/umount/ticket",
                json={"水位政策": 样本["水位政策"], "注入": 样本["注入"]},
            )
            assert r.status_code == 200, r.text
            v = r.json()
            assert v["尝试号"].startswith("uat-"), v
            
            chk = c.get(f"/mnt/{mid}/核对").json()
            assert chk["挂载状态"] == v["挂载状态"]
            assert chk["占用忙点数"] == v["占用忙点数"]
            assert chk["最近尝试号"] == v["尝试号"]
            
            账行 = next(x for x in c.get("/挂载账").json() if x["挂载号"] == mid)
            assert 账行["最近尝试号"] == v["尝试号"]
            assert 账行["占用忙点数"] == v["占用忙点数"]  
            detail = c.get(f"/uat?id={v['尝试号']}").json()
            assert detail["valid"] is True, detail
            return v

        
        for 样本 in _加载("成功样本.json")["样本"]:
            v = 跑(样本)
            e = 样本["期望"]
            assert v["回滚否"] is e["回滚否"], (样本["名"], v)
            assert v["挂载状态"] == e["挂载状态"]
            assert v["占用忙点数"] == e["占用忙点数"]
            assert v["valid"] is e["valid"]

        
        for 样本 in _加载("失败闭样本.json")["样本"]:
            v = 跑(样本)
            e = 样本["期望"]
            assert v["回滚否"] is True, (样本["名"], v)
            assert v["失败码"].startswith(样本["期望失败码前缀"]), (样本["名"], v)
            assert v["挂载状态"] == e["挂载状态"]
            assert v["占用忙点数"] == e["占用忙点数"]
            
            assert v["回滚水位"]["挂载状态"] == v["点卸前"]["挂载状态"]
            assert v["回滚水位"]["占用忙点数"] == v["点卸前"]["占用忙点数"]
            assert v["回滚水位"]["挂载状态"] == e["回滚水位"]["挂载状态"]
            assert v["回滚水位"]["占用忙点数"] == e["回滚水位"]["占用忙点数"]

        
        tickets = c.get("/卸载尝试账").json()
        assert len(tickets) == len(_加载("成功样本.json")["样本"]) + len(
            _加载("失败闭样本.json")["样本"]
        )
        assert all(t["尝试号"].startswith("uat-") for t in tickets)
        
        注入票 = [t for t in tickets if t["注入点"]]
        assert 注入票 and all(t["锁名"] == "half-umount-uat" for t in 注入票)
        assert all(t["锁名"] == "" for t in tickets if not t["注入点"])

        
        mid = 建挂载(1)
        r = c.post(f"/mnt/{mid}/umount")
        assert r.status_code == 409
        assert c.get(f"/mnt/{mid}/核对").json()["挂载状态"] == "已挂"

        
        v = c.get("/载界验").json()
        assert v["valid"] is True, v

        
        回滚后总览 = c.get("/总览").json()
        账已挂 = sum(1 for x in c.get("/挂载账").json() if x["状态"] == "已挂")
        assert 回滚后总览["已挂数"] == 账已挂, (回滚后总览, 账已挂)
        
        空闲 = 建挂载(0)
        c.post(f"/mnt/{空闲}/umount")
        assert c.get("/总览").json()["已挂数"] == sum(
            1 for x in c.get("/挂载账").json() if x["状态"] == "已挂"
        )
    print("预置一 OK：尝试账物化 + 核对口 + 水位快照 + 总览同源")


def _http(method: str, base: str, path: str, data=None):
    
    安全路径 = "/".join(seg if seg.isascii() else quote(seg) for seg in path.split("/"))
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        base + 安全路径,
        data=body,
        method=method,
        headers={"Content-Type": "application/json"} if body else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def 预置二_交错自动化() -> None:
    import uvicorn

    from app.main import app

    cfg = uvicorn.Config(app, host="127.0.0.1", port=12399, log_level="warning")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    
    for _ in range(100):
        try:
            _http("GET", "http://127.0.0.1:12399", "/健康")
            break
        except Exception:
            time.sleep(0.05)
    base = "http://127.0.0.1:12399"
    try:
        st, ns = _http("POST", base, "/演示/入册", {"别名": "交错名空间"})
        assert st == 200
        挂载号 = []
        for _ in range(6):
            st, m = _http(
                "POST", base, "/演示/申请挂载",
                {"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
            )
            挂载号.append(m["挂载号"])
        for mid in 挂载号[:3]:
            _http("POST", base, "/演示/占忙点", {"挂载号": mid, "占用说明": "初始占用"})

        结果箱, 箱锁 = [], threading.Lock()

        def 卸(mid, 政策, 注入):
            st, v = _http(
                "POST", base, f"/mnt/{mid}/umount/ticket",
                {"水位政策": 政策, "注入": 注入},
            )
            with 箱锁:
                结果箱.append(("卸", st, v))

        def 占(mid):
            st, v = _http("POST", base, "/演示/占忙点", {"挂载号": mid, "占用说明": "并发占忙"})
            with 箱锁:
                结果箱.append(("占", st, v))

        线程 = []
        政策 = ["卸成才算成", "先清占用再改已卸"]
        注入轮 = ["", "", "concurrent_busy", "mark_unmounted_fail", "clear_busy_fail"]
        for i in range(5):
            mid = 挂载号[i % len(挂载号)]
            线程.append(threading.Thread(target=卸, args=(mid, 政策[i % 2], 注入轮[i])))
            线程.append(threading.Thread(target=占, args=(挂载号[(i + 2) % len(挂载号)],)))
        
        mid = 挂载号[0]
        for _ in range(4):
            线程.append(threading.Thread(target=卸, args=(mid, "卸成才算成", "")))
            线程.append(threading.Thread(target=占, args=(mid,)))
        for th in 线程:
            th.start()
            time.sleep(0.002)  
        for th in 线程:
            th.join(timeout=15)
            assert not th.is_alive(), "交错线程未结束（锁未释放）"

        
        st, 账 = _http("GET", base, "/挂载账")
        st, 忙 = _http("GET", base, "/忙点闸")
        占用数 = {}
        for b in 忙:
            if b["状态"] == "占用":
                占用数[b["挂载号"]] = 占用数.get(b["挂载号"], 0) + 1
        for m in 账:
            占 = 占用数.get(m["挂载号"], 0)
            
            assert not (m["状态"] == "已卸" and 占 > 0), f"半截态：{m}"
            assert m["状态"] in ("已挂", "已卸"), f"出现懒卸/非法态：{m}"
            
            assert m["占用忙点数"] == 占, (m, 占)

        st, tickets = _http("GET", base, "/卸载尝试账")
        assert all(x["尝试号"].startswith("uat-") for x in tickets)
        回滚票 = [x for x in tickets if x["回滚否"]]
        成功票 = [x for x in tickets if not x["回滚否"]]
        assert 回滚票 and 成功票, "压测须同时产生回滚与成功样本"
        for x in 回滚票:
            
            assert x["回滚挂载状态"] == x["点卸前挂载状态"]
            assert x["回滚占用忙点数"] == x["点卸前占用忙点数"]
            st, d = _http("GET", base, f"/uat?id={x['尝试号']}")
            assert st == 200 and d["valid"] is True, d
        for x in 成功票:
            m = next(z for z in 账 if z["挂载号"] == x["挂载号"])
            assert m["状态"] == "已卸" and m["占用忙点数"] == 0

        
        assert (FIX / "失败闭样本.json").is_file() and (FIX / "成功样本.json").is_file()
        assert "lazy" not in "".join(
            p.name for p in FIX.rglob("*")
        ), "half-umount 目录不得出现 lazy"

        
        st, ov = _http("GET", base, "/总览")
        assert ov["已挂数"] == sum(1 for m in 账 if m["状态"] == "已挂")

        st, v = _http("GET", base, "/载界验")
        assert v["valid"] is True, v
    finally:
        server.should_exit = True
        t.join(timeout=5)
    print(f"预置二 OK：{len(线程)} 线程交错，回滚票/成功票均失败闭，无半截态")


if __name__ == "__main__":
    预置一_尝试账核对()
    预置二_交错自动化()
    print("ALL PRESETS OK")
