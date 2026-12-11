# TutleTrade

个人 A 股日线趋势交易研究系统。Phase 01 提供开发页面、独立 Decimal 风险引擎、FastAPI 接口、AKShare 接入和 SQLite 缓存。真实行情在当前云环境等待网络放行复验。当前版本用于研究和开发验收。

## 全新环境安装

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

Playwright 测试需要已启动的后端，也可指定系统 Chromium，例如 `PLAYWRIGHT_CHROMIUM_EXECUTABLE=/usr/bin/chromium npm run test:e2e`。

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
