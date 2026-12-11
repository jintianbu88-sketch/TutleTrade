# Phase 01 API

- GET /api/health 返回应用健康状态和数据库连通性。
- GET /api/market/bars?symbol=600519&start=2024-01-02&end=2024-01-10&adjustment=raw 返回 provider、symbol、adjustment、as_of、bars。adjustment 支持 raw、qfq、hfq。OHLC 为十进制字符串。日期为上海交易日期，区间含首尾。
- GET /api/market/calendar 返回 provider、as_of、dates。交易日历与日 K 线的查询口径独立。
- POST /api/risk/size 接收权益、可用现金、入场价、ATR、现金占用和风险输入以及可选风险参数及费用覆盖。返回风险预算、止损、理论海龟股数、整手股数、名义金额、预计支出和计划风险。OpenAPI 提供字段契约及校验范围。

无效参数返回 422；上游不可用或数据异常返回 502。请求当天日线仅在上海时间收盘后可返回，结果带获取时间。缓存过期刷新失败时返回上游错误。交易日历及日线真实覆盖范围受数据源限制。

行情与日历路径均支持可选 `provider=akshare|hithink`。缺省读取服务端的 `MARKET_PROVIDER`，初始值为 `akshare`。如选择同花顺且服务端未配置凭据，返回 503；上游请求失败、业务错误或响应异常返回 502。每个请求仅访问选定的数据源。同花顺日线使用官方历史 K 线端点，`raw/qfq/hfq` 依次映射 `none/forward/backward`；请求范围遵循上游最长十年限制。同花顺交易日历提供过去一年至当天的数据。

## Phase 02 接口

| 方法和路径 | 行为 |
|---|---|
| GET /api/account/summary | 幂等初始化实验账户，返回权益、现金、冻结、预占、剩余资金与风险 |
| GET /api/account/ledger | 实验账户资金流水 |
| GET /api/instruments/search?q= | 本地参考名称和六位代码查询 |
| GET /api/market/{symbol}/bars | 已完成日 K，支持 start/end、adjustment、provider；volume 单位为股 |
| GET /api/market/{symbol}/indicators | 不复权 ATR、MA20、MA60、前 20 日区间、涨跌幅、行情及参考状态 |
| GET, POST /api/watchlist | 搜索、排序、创建观察项 |
| PATCH, DELETE /api/watchlist/{id} | 更新观察字段及删除 |
| POST /api/plans/calculate | 后端计算及逐项校验，不创建计划或预占 |
| POST, GET /api/plans | 创建草稿、查询列表 |
| GET, PATCH /api/plans/{id} | 查询或替换计划输入；编辑必须带当前 revision |
| POST /api/plans/{id}/validate | 按当前配置及市场数据重新核验，以同一条预占记录替换原预占 |
| POST /api/plans/{id}/cancel | 取消并释放预占，重复取消返回当前记录 |
| GET /api/risk/portfolio | 组合及行业开放风险和计划预占 |
| GET, POST /api/risk/profiles | 查询版本或提交含 parameters 和 reason 的新版本 |
| GET /api/audit | 最近 100 条关键操作审计 |

Phase 01 路径继续有效。日期输入为 YYYY-MM-DD，金额、报价、比例用 Decimal 字符串。计划输入字段包括 symbol、entry、trade_day、risk_ratio、mode（fixed 或 turtle）、stop_multiple、add_interval、max_units、strategy、entry_reason、exit_rule、target。确认要求任一校验均未 BLOCK。被风控拦截的确认或编辑返回 HTTP 409 和 detail.calculation；修订冲突返回 409。计划不得通过 API 改为成交状态。
