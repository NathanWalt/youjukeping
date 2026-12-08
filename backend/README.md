# Backend Service (`backend/`)

FastAPI REST + 6 阶段 SSE 流式服务，负责 PDF 文档解析与隐私元数据剥离、临时会话沙箱管理与一键物理销毁、`AuditOrchestrator` 动态引擎编排以及基于 SQLite WAL 的人工复核与伦理护栏审计持久化。

---

## 目录结构

```text
backend/
├── requirements.txt                  # FastAPI, Uvicorn, PyMuPDF, Pydantic, Pytest 依赖
├── app/
│   ├── config.py                     # 读取根目录 .env 的运行时配置 (BackendConfig)
│   ├── main.py                       # 应用工厂 create_app()、CORS、异常处理与 /api/v1/health
│   ├── api/
│   │   ├── sessions.py               # POST /sessions/upload & DELETE /sessions/{id}/purge
│   │   ├── audit.py                  # POST /audit/run & POST /audit/stream (6-stage SSE)
│   │   ├── reviews.py                # POST /reviews/human-action, GET /reviews/{id}/history, GET /ethics/logs
│   │   └── cases_and_eval.py         # GET /cases, GET /cases/{id}, GET /eval/summary
│   ├── services/
│   │   ├── pdf_parser.py             # PyMuPDF 分页文本提取与作者/XMP 隐私元数据物理剥离
│   │   ├── session_sandbox.py        # 会话隔离目录管理与幂等一键物理清理
│   │   ├── orchestrator.py           # 动态加载 engine.EvidenceAuditEngine 与会话上下文水合
│   │   └── fallback_stub_engine.py   # 契约兼容的确定性回退桩引擎
│   └── storage/
│       └── audit_store.py            # SQLite WAL 持久化人工复核状态流转与伦理事件日志
└── tests/                            # 覆盖全部路由、安全边界与全链路生命周期的 Pytest 测试集
```

---

## 本地安装与启动

在仓库根目录执行：

```bash
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt
cp .env.example .env   # 填入 LLM_API_KEY, LLM_BASE_URL, LLM_MODEL

# 启动开发态后端服务（默认 http://127.0.0.1:8000）
PYTHONPATH=. .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload
```

---

## 运行单元测试

```bash
PYTHONPATH=. .venv/bin/pytest backend/tests -q
```
