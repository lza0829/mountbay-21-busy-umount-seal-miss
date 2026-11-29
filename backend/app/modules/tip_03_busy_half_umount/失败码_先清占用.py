
"""水位政策二：「先清占用再允许改已卸」失败码。

政策语义：清忙失败不得改已卸；清忙成功与改已卸仍须同成败，
任一失败整票回到点卸载前水位。

本文件只放该政策的失败码，与「卸成才算成」政策失败码分文件存放。
"""
from __future__ import annotations


E_NOT_MOUNTED = "uat.clear_first.not_mounted"

E_CLEAR_BUSY = "uat.clear_first.clear_busy_failed"

E_MARK_UMOUNTED = "uat.clear_first.mark_unmounted_failed"

E_CONCURRENT_BUSY = "uat.clear_first.concurrent_busy_interrupt"

E_TICKET_LOCKED = "uat.clear_first.ticket_locked"

# 硬约束〔21〕：卸写与封印补登同票（同票卸封臂）。
E_SEAL_COMMIT = "uat.clear_first.seal_commit_failed"

# 卸封证据只能有一个家，缺口错码全局唯一、不带政策前缀。
E_SEAL_MISSING = "忙点卸封缺失"

E_SEALED_UNMOUNTED = "uat.clear_first.sealed_unmounted"


码说明 = {
    E_NOT_MOUNTED: "挂载非已挂，不能开卸载票",
    E_CLEAR_BUSY: "先清占用失败，不得改已卸，整票回滚",
    E_MARK_UMOUNTED: "清忙后改已卸失败，同成败回滚并恢复占用",
    E_CONCURRENT_BUSY: "清忙后并发再占忙，整票回滚并恢复占用",
    E_TICKET_LOCKED: "该挂载已有卸载票在途，拒绝并发卸载",
    E_SEAL_COMMIT: "封印补登失败，整票回滚到点卸前水位（卸写与封印同票失败闭）",
    E_SEAL_MISSING: "已卸无封印证据，禁止恢复可占态",
    E_SEALED_UNMOUNTED: "已卸并留有封印，封印未消化前禁止再占忙",
}
