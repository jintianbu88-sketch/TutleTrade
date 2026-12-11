# TutleTrade

- Follow the current phase in docs/ROADMAP.md. Keep changes on a development branch and commit by phase milestone.
- Keep risk calculations in the backend domain module, independent of storage and HTTP. Use Decimal for money. Keep synthetic test fixtures separate from real market data.
- Preserve actual fills even when they deviate from a plan. Never place broker orders or store broker credentials, API keys, or personal trading data in Git.
- Validate each market source against the installed version. Report network failures and coverage accurately. Do not describe unverified functionality as live-ready.
- Run backend and frontend checks documented in README.md before delivery. Update affected specifications and record unresolved rule choices in docs/DECISIONS.md.

## 候选交付约束

用隔离的测试数据目录验证安装、迁移、升级与恢复。Linux 冒烟、GitHub 托管 macOS 验证、用户设备验收分别记载。软件版本、策略版本与风险配置版本分别管理。
