# macOS 本地安装

候选分支为 `release/v1.0.0-rc.1`，仓库位于 [GitHub](https://github.com/jintianbu88-sketch/TutleTrade)。目标环境为 macOS 14 及以上，Apple Silicon 或 Intel，Python 3.12、Node.js 24 LTS（含 npm）及 Git。架构的实际验收状态见最终报告。

从候选分支下载 ZIP 并解压，或运行下列命令。依赖缺失时，安装脚本会列出缺失项。可以从 Python 和 Node.js 官方站点下载安装包，或在已安装 Homebrew 的设备上自行执行 `brew install python@3.12 node@24 git` 并确保相应版本在 PATH 中。

```bash
git clone --branch release/v1.0.0-rc.1 https://github.com/jintianbu88-sketch/TutleTrade.git
cd TutleTrade
./scripts/setup.sh
./scripts/start.sh
./scripts/stop.sh
```

Finder 可双击 `安装TutleTrade.command`、`启动TutleTrade.command` 和 `停止TutleTrade.command`。若访问提示需要确认，可使用终端执行上述命令。保留系统安全设置。成功启动后可访问 <http://127.0.0.1:8000>。正式服务由 FastAPI 同时提供 API 及已构建的界面。

默认数据根目录是 `~/Library/Application Support/TutleTrade/`，包含 data、config、backups、logs、exports 和 runtime。可为所有命令一致设置 `TUTLETRADE_HOME`，使用独立路径隔离账户数据库。使用 `TUTLETRADE_PORT` 首次初始化端口，已有安装可在停机后编辑 `config/runtime.json` 的 port。密钥仅填入该数据目录的 `config/.env`。先运行 `./scripts/doctor.sh` 检查依赖、端口和状态，可用 `--json` 获得脱敏报告。日志在数据根目录下的 logs。

仓库目录和数据目录均支持空格。已有开发版 `backend/tutletrade.sqlite` 须作为单独数据库保留。先停旧服务并一致性备份，在独立数据根目录放入经核对的数据库，再运行安装迁移。若该库存有已有账户及账本，先检查账户模式及期初余额的来源。
