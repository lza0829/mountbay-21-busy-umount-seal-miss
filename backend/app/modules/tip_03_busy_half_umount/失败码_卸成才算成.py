
"""水位政策一：「卸成才算成」失败码。

政策语义：忙点检查与改已卸必须同成败，任一失败整票回滚到
“已挂且占用仍在”的点卸载前水位。

本文件只放该政策的失败码，与「先清占用」政策失败码分文件存放。
"""
from __future__ import annotations


E_NOT_MOUNTED = "uat.success_only.not_mounted"

E_BUSY_BLOCK = "uat.success_only.busy_block"

E_CLEAR_BUSY = "uat.success_only.clear_busy_failed"

E_MARK_UMOUNTED = "uat.success_only.mark_unmounted_failed"

E_CONCURRENT_BUSY = "uat.success_only.concurrent_busy_interrupt"

E_TICKET_LOCKED = "uat.success_only.ticket_locked"

# 硬约束〔21〕：卸写与封印补登同票。以下两码只在「同票卸封臂」出现。
E_SEAL_COMMIT = "uat.success_only.seal_commit_failed"

E_SEAL_MISSING = "忙点卸封缺失"

E_SEALED_UNMOUNTED = "uat.success_only.sealed_unmounted"


码说明 = {
    E_NOT_MOUNTED: "挂载非已挂，不能开卸载票",
    E_BUSY_BLOCK: "忙点占用中，卸成才算成票判失败，整票回滚",
    E_CLEAR_BUSY: "同票清忙失败，整票回滚到点卸前水位",
    E_MARK_UMOUNTED: "同票改已卸失败，整票回滚到点卸前水位",
    E_CONCURRENT_BUSY: "并发再占忙打断卸载，整票回滚到点卸前水位",
    E_TICKET_LOCKED: "该挂载已有卸载票在途，拒绝并发卸载",
    E_SEAL_COMMIT: "封印补登失败，整票回滚到点卸前水位（卸写与封印同票失败闭）",
    E_SEAL_MISSING: "已卸无封印证据，禁止恢复可占态",
    E_SEALED_UNMOUNTED: "已卸并留有封印，封印未消化前禁止再占忙",
}
