# 数据模型

Phase 01 SQLite 由 Alembic 管理。market_cache 使用 provider、symbol、adjustment、start_date、end_date 组成逻辑缓存键并序列化为一个主键。保存查询快照 JSON 和 UTC 获取时间。交易日历用同一表下独立键。行情 OHLC 使用 Decimal 字符串保存及传输。缓存按 TTL 失效，过期缓存不作为新鲜响应。复权序列分键且独立抓取，避免跨口径混用。上海时区判定交易日结束。

后续模型包括 instrument（证券、板块、行业、风险标记及规则版本）、risk_config_version（不可变参数及启用时间）、account_snapshot（权益、现金、回撤）、watchlist、plan（参数版本、撮合前行情依据、数量和约束）、trade（冻结 N 和 R₀）、fill（实际成交时间、价量及费用）、position_lot（成交来源及可卖交易日）、stop_history、corporate_action_cashflow 和 journal。货币用 Decimal 定点表示，证券代码使用字符串，实际成交保留原始输入和计划偏差。备份时使用 SQLite 一致性备份接口并验证迁移版本及完整性。

## Phase 02 增量迁移 0002

- accounts 单行实验账户，包含权益、现金、冻结、峰值、既有敞口快照与完整性标记。cash_entries 记录初始化入金。
- instruments 保存证券身份与独立的当日参考证据，watch_items 按证券唯一保存原因、入场条件、标签、备注、创建时间。
- risk_profiles 保存不可变参数、前一版本、变更时间和原因。plans 保存输入、当前引用版本、历史配置及校验快照、修订号、状态和有效期。
- plan_reservations 以计划 ID 为主键，记录证券、行业、计划现金和风险。planning_audit 记录初始化、预占、操作前后值、配置变更与历史校验结果。
- Decimal 以字符串持久化和传输。秒级时效对比使用 UTC 时间戳，交易日期按 Asia/Shanghai。计划写入和结算使用 SQLite BEGIN IMMEDIATE，校验行情请求置于写事务外；事务内重读余额、配置和计划版本。旧缓存记录保留，带成交量的新日线使用独立缓存键。

## Phase 03 / 04 迁移

迁移0003增加成交事实、追加式账本事件、交易与分批持仓投影、现金流水、每日账户快照、公司行为、风险事件及复盘。迁移0004增加 `research_scope`，每个 SQLite 实例持久化单账户类别。日度快照 JSON 追加前一交易日、已实现和未实现盈亏、资金占用、风险敞口及待核对标志。由 FIFO 事件推导 Unit 卖出、费用分配、股权登记分红份额及占用峰值。原始记录和旧快照保留。历史快照没有交易日连续性证明或估值细项时保留缺失，重新补算可更新。研究修订可由当前只读快照重新生成，无独立陈旧统计缓存。

Phase 05 迁移0005追加 account_mode、daily_job_runs、backup_records 及回放结构。账户业务表在物理数据库内以单账户聚合，原有行及模式分类保留；旧研究 scope 映射为 TEST／REPLAY／PAPER／LIVE。创建的 PAPER 文件按服务端生成的键路由，回放事实与历史行情保存在独立旁路库。未选定的未来K线仅供回放推进读取。

## Phase 06 候选交付

候选继续使用 0005。VERIFIED_LIVE_OPENING 明确区分已人工核对的 LIVE 期初流水。生产数据库与代码分离，回放的独立数据库纳入备份。
