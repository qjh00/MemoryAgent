"""Q07 于 2026-12-14 批准的单批分析参数。

累计调用/Token 与人民币评测总预算是不同维度，必须由负责人在创建预算政策时
显式给出；本模块不根据人民币金额猜测供应商价格或自动换算额度。
"""

from __future__ import annotations

from datetime import timedelta

Q07_MAX_RECORDS_PER_BATCH = 10
Q07_RECORD_MAX_CHARS = 20_000
Q07_OUTPUT_TOKENS_PER_CALL = 2_000
Q07_MAX_ATTEMPTS = 2
Q07_REQUEST_TIMEOUT_SECONDS = 90  # 2026-12-18 从 60 放宽，覆盖 API 尾部抖动
Q07_WORKER_LEASE_SECONDS = 180
Q07_GRANT_TTL = timedelta(minutes=15)

# 由 10 条记录 × 每条最多 2 次尝试推导的单批最坏值，不是多记录合并调用计划。
Q07_MAX_CALLS_PER_BATCH = Q07_MAX_RECORDS_PER_BATCH * Q07_MAX_ATTEMPTS
Q07_MAX_OUTPUT_TOKENS_PER_BATCH = (
    Q07_MAX_CALLS_PER_BATCH * Q07_OUTPUT_TOKENS_PER_CALL
)
Q07_POLICY_NAME = "Q07_APPROVED_2026_12_14"
