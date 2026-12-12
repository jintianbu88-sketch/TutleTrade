# TutleTrade 1.0.0-rc.1 工程验收

软件版本 `1.0.0-rc.1`，策略 `turtle/v1`，数据库 Alembic `0005`，风控初始模板版本 1。实验风控默认值待用户确认。基线 `develop/phase-05` 的 `5c475a7633d1eb5ed4ec4e724695156d0c1e0055` 工作区干净，复跑后端 135、Vitest 5、Playwright 10。候选分支 `release/v1.0.0-rc.1`，官方远程见 [GitHub](https://github.com/jintianbu88-sketch/TutleTrade)。

| 范围 | 判定 | 实际证据及限制 |
|---|---|---|
| Phase 01 ATR20、头寸及交易单位 | PASS | 后端确定性测试覆盖标准 200 股、18.8 止损与 240 风险及边界 |
| Phase 01 腾讯沪深真实行情及新浪日历 | PASS | AKShare 1.20.76 真实调用，600519 与 000001 于 2024-01-02 至 01-10 的不复权、前复权、后复权均返回 7 根；新浪返回 8,797 个日历日期 |
| Phase 01 其他行情源 | BLOCKED | 既有东方财富返回非 JSON，同花顺未用有效安全配置在本轮验证 |
| Phase 02 账户、观察池、预占及校验 | PASS | 幂等、并发额度、取消、失败回滚和后端风险拦截及浏览器测试 |
| Phase 03 成交、资金账本、FIFO、R₀、T+1 | PASS | 后端确定性账本、重复成交、部分退出和期初核对回归通过 |
| Phase 03 加仓、动态止损及跳空／跌停事件 | PASS | 四 Unit 标准路径、正式风控、T+1 与止损穿透回归通过；实际卖出仍由用户录入 |
| Phase 03 公司行为 | PARTIAL | 分红、送转、历史 R₀ 保留经过测试；复杂事件的真实数据验证仍未覆盖 |
| Phase 03 每日权益快照 | PASS | 重复任务和交易日测试覆盖；Phase 06 增加缺失／未完整快照扫描，持续运行观察另行验收 |
| Phase 04 净盈亏、R 倍数、份额化净值、研究导出 | PASS | 现金流调整、样本排除、单位归因、修订重算、导出与 30 笔标准夹具经过自动化复验 |
| Phase 04 蒙特卡洛生产入口及不加仓反事实 | NOT_IMPLEMENTED | 仍为后续研究范围 |
| Phase 05 回放与账户隔离 | PASS | API 拒绝未来 K 线；TEST、REPLAY、PAPER 和 LIVE 隔离。历史 ST、交易权限及完整公司行为的时点数据有限 |
| Phase 05 模拟交易 | PARTIAL | 人工 PAPER 完整流程经过浏览器验证。20 交易日观察未完成；盘口撮合无数据依据 |
| Phase 05/06 对账及备份恢复 | PASS | 四组标准账本与备份恢复回归；Linux 含空格路径演练实际进行备份并恢复至独立目录 |
| Phase 06 安装、生产单服务、停止与升级 | PASS（Linux） | 锁定依赖安装、生产构建、HTTP 健康和页面、非本地 Host 拒绝、重复启动拦截、停服、模拟端口冲突；合成 Git 仓库验证升级、失败回滚及拒绝脏工作区 |
| Phase 06 Apple Silicon 及 Intel | BLOCKED（待独立验证） | 配置托管 macOS CI；Linux 测试不作 Mac 架构通过证据。用户设备验收尚未进行 |
| 正式 V1.0.0 | BLOCKED | 须复核候选 CI、目标 Mac、20 个交易日 PAPER 运行、未决 P0/P1 与参数确认 |

Linux x86_64：Python 3.12.14、Node 24.22.3、npm 11.19.1。运行 `.venv/bin/python -m pytest -q`、`npm test`、`npm run build`、`PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm run test:e2e`。本机最终通过 Pytest 142、Vitest 5、Playwright 10，最终失败和跳过均为 0。Playwright 首跑因默认浏览器未安装而在启动阶段失败，指定系统 Chromium 后完整复测通过。迁移演练包含全新库及 `0004 → 0005`，`alembic check` 无差异。Starlette 测试客户端有弃用警告，Vite 有包体大小警告。

标准趋势案例净盈亏 2,840 元、现金 62,840 元、R₀ 240 元、11.83333333R。标准止损 −240 元、−1R，跳空 −460 元、−1.91666667R，穿透 220 元。统计夹具 30 笔，胜率 36.6667%、净盈亏 4,860 元、平均 0.54R、金额和 R 口径 PF 都为 1.85263158。隔离生产 PAPER 新账本诊断为 PASS，差异 0。重新物化四组标准 TEST 账本并对账，四组均无差异。使用生产备份脚本恢复含 5 笔成交、4 个持仓批次和 1 笔关闭交易的标准趋势库，原库与恢复库全量 SQLite 逻辑转储一致。前阶段含持仓、关闭交易及审计日志的完整恢复证据和外部行情耗时见 [集成验收报告](INTEGRATION_TEST_REPORT.md)。

## 用户 Mac 验收

- 检查安装、重复启动、健康接口、PAPER 余额 60,000 元与停服。
- 检查观察池、诊断行情日期、模拟计划及成交、持仓风险、研究样本范围。
- 备份，并先恢复到独立目录核对；核对数据目录未被升级覆盖。
- 逐日填报 20 个交易日，并确认实验风控参数。见 [运行记录模板](PAPER_TRADING_LOG_TEMPLATE.md)。
