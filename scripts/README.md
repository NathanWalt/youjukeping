# Helper Scripts (`scripts/`)

- `scripts/start_demo.sh`: 一键启动本地演示环境（自动激活 `.venv`、启动 FastAPI 后端 `:8000` 并等待健康检查就绪，若 `frontend/` 已就绪则同时拉起 Next.js 工作台 `:3000`，按 `Ctrl+C` 自动清理全部子进程）。
