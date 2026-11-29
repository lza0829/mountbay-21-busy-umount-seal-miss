"""忙点卸封〔21〕· 对撞脚本：卸写与封印补登同窗，禁「已卸 + 封印空 + 再占仍绿」。

并发两车道对同一挂载对撞：
* 卸载车道：开卸载票（含待遇）；
* 再占车道：立刻再占忙。

任何时刻都不得出现：挂载=已卸 且 无活封印 且 再占被放行（即「已卸仍绿」）。
并发失败闭：要么整票成功并同笔留下唯一活封印（再占被拒），要么整票回滚
到卸前（已挂，可再占）。封印永不半截。

运行：
    .venv/bin/python tests/test_seal_collide.py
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

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = ROOT / "data-seal-collide-test"
shutil.rmtree(TMP, ignore_errors=True)
os.environ["数据目录"] = str(TMP)
os.environ["预置目录"] = str(ROOT.parent / "fixtures")

封印缺失 = "忙点卸封缺失"


def _http(method, base, path, data=None):
    # 查询串与路径段可能含中文，逐段 quote 后再发（与既有压测脚本一致）
    import re
    from urllib.parse import quote

    head, _, qs = path.partition("?")
    安全路径 = "/".join(seg if seg.isascii() else quote(seg) for seg in head.split("/"))
    if qs:
        # 只对查询值里的非 ASCII 编码，保留 = 与 &
        pairs = []
        for kv in qs.split("&"):
            k, eq, val = kv.partition("=")
            k2 = k if k.isascii() else quote(k)
            v2 = val if val.isascii() else quote(val)
            pairs.append(f"{k2}{eq}{v2}")
        安全路径 += "?" + "&".join(pairs)
    body = None if data is None else json.dumps(data).encode()
    req = urllib.request.Request(
        base + 安全路径, data=body, method=method,
        headers={"Content-Type": "application/json"} if body else {},
    )
    try:
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def _建挂载(base, 名) -> str:
    st, ns = _http("POST", base, "/演示/入册", {"别名": 名})
    assert st == 200, ns
    st, m = _http(
        "POST", base, "/演示/申请挂载",
        {"名空间键": ns["名空间键"], "源路径": "/a", "目标路径": "/b"},
    )
    assert st == 200, m
    return m["挂载号"]


def 对撞() -> None:
    import uvicorn
    from app.main import app

    port = 12388
    cfg = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(cfg)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    base = f"http://127.0.0.1:{port}"
    for _ in range(100):
        try:
            _http("GET", base, "/健康")
            break
        except Exception:
            time.sleep(0.05)

    try:
        mids = [_建挂载(base, f"对撞{i}") for i in range(8)]
        结果, 箱锁 = [], threading.Lock()

        def 卸(mid, 注入):
            st, v = _http("POST", base, f"/mnt/{mid}/umount/ticket", {"注入": 注入})
            with 箱锁:
                结果.append(("卸", mid, st, v))

        def 占(mid):
            st, v = _http("POST", base, "/演示/占忙点", {"挂载号": mid, "占用说明": "对撞再占"})
            with 箱锁:
                结果.append(("占", mid, st, v))

        注入轮 = ["", "seal_fail", "", "mark_unmounted_fail", "", "seal_fail", "", "concurrent_busy"]
        线程 = []
        for i, mid in enumerate(mids):
            线程.append(threading.Thread(target=卸, args=(mid, 注入轮[i])))
            线程.append(threading.Thread(target=占, args=(mid,)))
            # 同一挂载再来一对，制造同窗对撞
            线程.append(threading.Thread(target=占, args=(mid,)))
        for th in 线程:
            th.start()
            time.sleep(0.001)
        for th in 线程:
            th.join(timeout=20)
            assert not th.is_alive(), "对撞线程未结束（锁未释放）"

        # 终态核对：禁「已卸 + 封印空 + 再占仍绿」
        st, 账 = _http("GET", base, "/挂载账")
        assert st == 200, 账
        for m in 账:
            mid = m["挂载号"]
            st, b = _http("GET", base, f"/核证/忙点卸封/单件?挂载号={mid}")
            assert st == 200, b
            有封, 灯, 缺口 = b["封印有无"], b["已卸灯"], b["缺口"]
            if m["状态"] == "已卸":
                # 已卸必须有活封印（同票），灯必须亮；绝不允许封印空
                assert 有封 is True, ("已卸但封印空（半截封印）", m, b)
                assert 灯 is True, ("已卸灯应亮", m, b)
                assert 缺口 is False, ("已卸不得同时为缺口", m, b)
                # 已卸后再占必被拒
                st2, v2 = _http("POST", base, "/演示/占忙点", {"挂载号": mid, "占用说明": "终态再占"})
                assert st2 == 409, ("已卸仍放行再占（已卸仍绿）", m, st2, v2)
            else:
                # 已挂不得带活封印（封印随回滚整票撤销）
                assert 有封 is False, ("已挂却残留活封印", m, b)
                assert 缺口 is False, ("已挂不应为缺口", m, b)

        # 尝试账：成功票必带封印号，活封印与尝试账一致；回滚票无封印号
        st, tickets = _http("GET", base, "/卸载尝试账")
        for t_ in tickets:
            if t_["回滚否"]:
                assert not t_["封印号"], ("回滚票残留封印号", t_)
            else:
                assert t_["封印号"], ("成功票缺封印号", t_)
                st, b = _http("GET", base, f"/核证/忙点卸封/单件?挂载号={t_['挂载号']}")
                assert b["封印号"] == t_["封印号"], (t_, b)

        # 载界验
        st, ov = _http("GET", base, "/载界验")
        assert ov["valid"] is True, ov
    finally:
        server.should_exit = True
        t.join(timeout=5)
    print(f"对撞 OK：{len(线程)} 线程同窗，封印永不半截，已卸灯不假亮，无已卸仍绿")


if __name__ == "__main__":
    对撞()
    print("COLLIDE ALL OK")
