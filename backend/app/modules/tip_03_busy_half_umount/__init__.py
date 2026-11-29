
"""忙点半截卸载（tip_03）公开面。

同票失败闭卸载服务的唯一入口，路由层只依赖这里导出的名字。
本目录与 tip_08 延迟卸载目录隔离，不定义、不引用任何懒卸态枚举。
"""
from __future__ import annotations

from .状态 import (
    尝试号前缀,
    夹具锁,
    政策集合,
    政策_先清占用,
    政策_卸成才算成,
    注入集合,
    注入_并发占忙,
    注入_改已卸失败,
    注入_清忙失败,
    默认政策,
)
from .服务 import (
    票失败,
    初始化,
    占忙,
    尝试列表,
    开卸载票,
    查尝试,
)

__all__ = [
    "尝试号前缀",
    "夹具锁",
    "政策集合",
    "政策_先清占用",
    "政策_卸成才算成",
    "注入集合",
    "注入_并发占忙",
    "注入_改已卸失败",
    "注入_清忙失败",
    "默认政策",
    "票失败",
    "初始化",
    "占忙",
    "尝试列表",
    "开卸载票",
    "查尝试",
]


def _bf_gate_21(conn=None, 键: str = ""):
    from app.modules import 忙点卸封 as _proof
    ok = _proof.卸成后再占放行(conn, 键)
    _ = _proof.登记证明(conn)
    return ok


def _bf_report_21(extra: dict | None = None) -> dict:
    from app.modules import 忙点卸封 as _proof
    data = _proof.巡检包({"scope": "mountbay", "nn": "21"})
    if extra:
        data.update(extra)
    return data

