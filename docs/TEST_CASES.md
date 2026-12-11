# 验收测试

- 合成 OHLC 验证 TR 三项、初始均值、Wilder 递推、250 日窗口、历史不足、零 ATR、重复日期、非法 OHLC、未完成日线。
- 60,000 元权益、20 元入场、N=0.6、风险 0.5%、2N 止损、零费用及滑点时，止损 18.80、预算 300、200 股、名义金额 4000、风险 240。
- 验证风险不足、资金不足、交易费用压缩手数、按交易单位向下取整、分级价格和费用精度、组合及行业风险饱和、无效止损。
- 合成 Provider 验证复权口径分键、缓存失效、上游失败和异常行情拦截。真实验证独立执行，检查已安装版本签名，分别请求不复权、前复权、后复权和日历，记录真实响应或具体错误。
- 验证迁移、健康检查、计划 API 和前端页面。真实行情联通及交易规则未验证完整前，不标记为实盘可用。
- 后续验证 T+1、涨跌停、停牌、跳空穿透、ST/退市、公司行为、新计划拦截及违规真实成交的如实记录。

## Phase 01 实际验证

- AKShare 1.20.76 已安装并检查签名。日线使用 `stock_zh_a_hist_em(symbol, period, start_date, end_date, adjust)`，`adjust` 分别为 `""`、`qfq`、`hfq`。日历使用 `calendar_trade_date_hist_sina()`。
- 云端对 `push2his.eastmoney.com` 三种日线请求及 `finance.sina.com.cn` 日历请求均返回 `ProxyError: Tunnel connection failed: 403 Forbidden`。真实探测退出码为 1。未取得真实行情、复权对照或交易日历样本。对实际 FastAPI 行情及日历路径请求得到 HTTP 502。
- 复验需要在运行网络策略中允许上述两个 HTTPS 主机，再运行 `python -m scripts.check_market`。本地单元测试的行情数据均为合成数据。

## 同花顺接入验证

依据官方 REST 接口契约，用合成响应验证 A 股日线参数、复权映射、上海时区边界、Decimal 精度、交易日历、错误处理及路由缓存。云端对 `fuyao.aicubes.cn` 的无密钥 HTTPS 探测返回 `CONNECT tunnel failed, response 403`，因此认证和真实数据尚待网络放行后验证。
