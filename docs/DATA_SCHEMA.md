# 数据模型

Phase 01 SQLite 由 Alembic 管理。market_cache 使用 provider、symbol、adjustment、start_date、end_date 组成逻辑缓存键并序列化为一个主键。保存查询快照 JSON 和 UTC 获取时间。交易日历用同一表下独立键。行情 OHLC 使用 Decimal 字符串保存及传输。缓存按 TTL 失效，过期缓存不作为新鲜响应。复权序列分键且独立抓取，避免跨口径混用。上海时区判定交易日结束。

后续模型包括 instrument（证券、板块、行业、风险标记及规则版本）、risk_config_version（不可变参数及启用时间）、account_snapshot（权益、现金、回撤）、watchlist、plan（参数版本、撮合前行情依据、数量和约束）、trade（冻结 N 和 R₀）、fill（实际成交时间、价量及费用）、position_lot（成交来源及可卖交易日）、stop_history、corporate_action_cashflow 和 journal。货币用 Decimal 定点表示，证券代码使用字符串，实际成交保留原始输入和计划偏差。备份时使用 SQLite 一致性备份接口并验证迁移版本及完整性。
