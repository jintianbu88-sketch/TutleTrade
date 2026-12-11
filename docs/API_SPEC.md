# Phase 01 API

- GET /api/health 返回应用健康状态和数据库连通性。
- GET /api/market/bars?symbol=600519&start=2024-01-02&end=2024-01-10&adjustment=raw 返回 provider、symbol、adjustment、as_of、bars。adjustment 支持 raw、qfq、hfq。OHLC 为十进制字符串。日期为上海交易日期，区间含首尾。
- GET /api/market/calendar 返回 provider、as_of、dates。交易日历与日 K 线的查询口径独立。
- POST /api/risk/size 接收权益、可用现金、入场价、ATR、现金占用和风险输入以及可选风险参数及费用覆盖。返回风险预算、止损、理论海龟股数、整手股数、名义金额、预计支出和计划风险。OpenAPI 提供字段契约及校验范围。

无效参数返回 422；上游不可用或数据异常返回 502。请求当天日线仅在上海时间收盘后可返回，结果带获取时间。缓存过期刷新失败时返回上游错误。交易日历及日线真实覆盖范围受数据源限制。
