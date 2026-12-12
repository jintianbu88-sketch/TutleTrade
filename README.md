# TutleTrade

个人 A 股日线趋势交易研究系统。提供账户总览、行情与观察池、交易计划、成交与持仓账本，以及 Phase 04 研究中心。默认进入 PAPER 模拟账本。腾讯沪深主板日线和新浪交易日历已进行真实接口抽验。

## macOS 快速安装

准备 Python 3.12、Node.js 24 LTS、npm 和 Git。安装及兼容性详见 [macOS 安装指南](docs/MACOS_INSTALLATION_GUIDE.md)。

```bash
git clone --branch release/v1.0.0-rc.1 https://github.com/jintianbu88-sketch/TutleTrade.git
cd TutleTrade
./scripts/setup.sh
./scripts/start.sh
```

访问 <http://127.0.0.1:8000>。运行 `./scripts/stop.sh` 停止，也可双击三个 `.command` 文件。个人数据默认存于 `~/Library/Application Support/TutleTrade/`。首次使用请看[简明使用说明](docs/QUICKSTART.md)，更多操作见 [用户手册](docs/USER_GUIDE.md)，交付状态详见 [最终验收报告](docs/FINAL_ACCEPTANCE_REPORT.md)。

## 开发环境安装

需要 Python 3.12 与 Node.js 22.12+（本次使用 24）。在仓库根目录执行：

```bash
cd backend
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
cp -n .env.example .env
.venv/bin/alembic upgrade head
cd ../frontend
npm ci
```

后端环境变量见 [backend/.env.example](backend/.env.example)。SQLite 相对路径从后端工作目录解析。前端可通过环境变量 `TUTLE_API_URL` 覆盖开发代理目标。

## 启动

后端终端从仓库根目录执行：

```bash
cd backend
.venv/bin/uvicorn app.main:app --reload --port 8765
```

前端在另一个终端从仓库根目录执行：

```bash
cd frontend
npm run dev -- --host 127.0.0.1
```

前端默认端口 5173，后端 Swagger UI 路径为 `/docs`。健康检查为 `GET /api/health`，可在页面确认开发代理链路。固定风险示例：

```bash
curl -fsS http://127.0.0.1:8765/api/risk/size \
  -H 'Content-Type: application/json' \
  -d '{"equity":"60000","cash":"60000","entry":"20","n":"0.6","fees":{"commission":"0","minimum_commission":"0","transfer":"0","stamp_duty":"0"}}'
```

## 验证

在后端目录执行：

```bash
.venv/bin/python -m pytest -q
.venv/bin/alembic check
.venv/bin/python -m scripts.check_market
```

最后一项为独立真实探测，检查沪市代码 600519 在 2024-01-02 至 2024-01-10 的三种日线口径、日期和新浪交易日历，任何失败均返回非零。真实探测使用临时 SQLite 数据库。Phase 01 验证状态见 [测试说明](docs/TEST_CASES.md)。

在前端目录执行：

```bash
npm test
npm run build
npx playwright install chromium
npm run test:e2e
```

Playwright 自动启动独立的合成后端，也可指定系统 Chromium，例如 `PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm run test:e2e`。

## 规格

- [产品需求](docs/PRD.md) · [风控规则](docs/RISK_RULES.md) · [设计决策](docs/DECISIONS.md)
- [数据模型](docs/DATA_SCHEMA.md) · [API](docs/API_SPEC.md) · [路线图](docs/ROADMAP.md)

## 同花顺行情源

后端从密钥管理器读取 `HITHINK_FINANCE_API_KEY`。在云端环境设置中配置该密钥并授权 HTTPS 域名 `fuyao.aicubes.cn`，然后重启后端。AKShare 仍为默认源。通过 `provider=hithink` 选择单次请求，或设置 `MARKET_PROVIDER=hithink` 切换默认源。

```bash
curl -fsS 'http://127.0.0.1:8765/api/market/bars?symbol=600519&start=2024-01-02&end=2024-01-10&adjustment=raw&provider=hithink'
curl -fsS 'http://127.0.0.1:8765/api/market/calendar?provider=hithink'
```

同花顺交易日历覆盖上海时区过去一年至当天。响应标注数据源，两家供应商的缓存分别存储。[同花顺 Financial API](https://github.com/Hithink-Tech-Org/Financial-API)

## Phase 02 工作台

完成安装及升级后，从仓库根目录分别启动两个终端：

```bash
cd backend
.venv/bin/alembic upgrade head
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765
```

```bash
cd frontend
npm run dev -- --host 127.0.0.1
```

在本机浏览器进入 `http://127.0.0.1:5173`。在「行情与观察池」搜索并选中证券，编辑关注原因、条件、标签和备注。在「交易计划」填写入场参数、计算头寸、保存草稿，然后确认计划。确认前由后端重新取行情并校验可用预算，只有状态变为「已校验」才有预占。取消、过期和启用新风险配置会释放相应预占。计划操作不会生成真实成交，也不会扣减实验账户现金。

默认账户首次访问时初始化为 60,000 元，初始入金只记录一次。实验账户以外的真实成交和持仓生命周期留待 Phase 03。可用余额按现金减冻结资金及计划预占计算。

### 证券参考数据

内置名称索引只含一小组沪深代码。其它证券可按六位代码查询，或导入来源可靠的本地参考资料扩充名称索引。确认计划需要证券在指定交易日的正常交易状态、行业、主板资格和公司行为证据。当前通过本地操作员复核导入这些字段，行情 K 线自身不提供核验依据。请用交易所或可信供应商资料核验后形成 JSON 数组，并在 `backend` 下执行：

```bash
.venv/bin/python -m scripts.import_instruments /path/to/verified-instruments.json
```

每条记录字段为 `symbol`、`name`、`exchange`（SH/SZ）、`board`（当前启用 MAIN）、`industry`（允许空但阻止确认）、`status`（TRADING、SUSPENDED、ST、DELISTING 或 UNKNOWN）、`actions_clear`、`verified_day`（北京时间交易日 YYYY-MM-DD）、`source`（可核查出处）。参考资料修改会释放相关有效预占并要求重新校验。若同花顺或 AKShare 无法提供有效行情或日历，草稿仍可保存，但不可确认。

### Phase 02 验收

后端在 `backend` 执行 `.venv/bin/python -m pytest -q` 和 `.venv/bin/alembic check`。前端在 `frontend` 执行：

```bash
npm test
npm run build
PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm run test:e2e
```

没有系统 Chromium 时，先执行 `npx playwright install chromium`，然后直接运行 `npm run test:e2e`。测试在 8766 启动独立的合成后端并自动升级临时 SQLite，在 5173 启动带合成标记的前端。请先关闭同端口的开发服务。E2E 无需外部行情。可设置 `TUTLE_SCREENSHOTS=/path/to/output` 保存关键页面截图。普通开发模式默认只绑定回环地址，当前未开放远程访问。

## Phase 03 账本与 Phase 04 研究

启动方式沿用两个本地终端，先在 `backend` 执行 `.venv/bin/alembic upgrade head`。`0003` 追加成交与账本，`0004` 持久化研究账户类别。原实验库默认 `simulation`；新建隔离数据库可在首次迁移时用 `TUTLE_RESEARCH_KIND=real|simulation|backtest|test` 指定类型。类型与库绑定，既有库应继续使用原类别。真实、回测和试验数据应分别使用不同数据库。

成交从「成交录入」登记，待核对事实可通过更正入口重建；持仓和风险管理使用已入账流水。备份或恢复至新路径可执行 `.venv/bin/python -m scripts.backup_book 原数据库或备份 新文件路径`，工具核对完整性并拒绝覆盖已有文件。

「研究中心」可筛选交易绩效、账户净值、R 分布、加仓与策略归因、执行质量和置信区间。研究中出现空数据或估值缺口时，检查日任务及风险事件。资金对账提供转账前核验权益及依据输入，缺失时净值链标记不可核验。研究报告支持 CSV、JSON 及打印 HTML。[统计口径](docs/STATISTICS_RULES.md) · [研究方法](docs/RESEARCH_METHODS.md)

行情设置新增 `MARKET_PROVIDER=akshare_tencent`，显式使用 AKShare 腾讯日线与新浪交易日历。东方财富仍为默认源。行情页可在下拉框切换；计划、持仓及任务使用后端默认配置。真实独立读探测可执行 `.venv/bin/python -m scripts.check_market --provider akshare_tencent --symbol 600519`。

## Phase 05 验证与运维

在 `backend` 执行 `.venv/bin/alembic upgrade head`，随后按原有说明在回环地址启动 FastAPI 与 Vite。浏览器通过「系统诊断」创建并切换 PAPER 账户，或使用「历史回放」选择时间区间和证券。模拟成交、真实记录及回放结果分别记账。详见 [模拟交易指南](docs/PAPER_TRADING_GUIDE.md)、[回放规则](docs/REPLAY_RULES.md)、[备份恢复](docs/BACKUP_RESTORE_GUIDE.md) 及 [工程验收](docs/INTEGRATION_TEST_REPORT.md)。

隔离验收例：`.venv/bin/python -m scripts.init_phase05_fixture /tmp/tutle-test-new.sqlite --case trend`。目标文件必须不存在。使用 `.venv/bin/python -m scripts.benchmark_phase05` 可复现性能；测试覆盖率可安装 coverage 后在 backend 执行 `.venv/bin/python -m coverage run --source=app -m pytest -q` 和 `.venv/bin/python -m coverage report`。
