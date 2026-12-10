# 有据可评 (YouJuKePing)

**面向学术论文与审稿争议的证据核查与科研伦理评议系统**  
*Evidence-Grounded Academic Dispute & Research Ethics Review System*

---

## 项目简介

在科研论文写作、阅读与审稿回复（Rebuttal）过程中，研究者经常面临两类核心证据争议：
1. **遗漏重要可比基线（Missing Comparable Baseline）**：论文声称“超过所有已知基线”，是否遗漏了投稿截止前已公开的直接竞争工作？其任务、数据集、指标与训练资源是否具备可比性？
2. **无依据强制引用要求（Unsubstantiated Citation Demand）**：审稿人要求必须引用某篇文献，该文献与当前论文在研究问题、核心方法或实验数据上是否存在实质关联？

**有据可评** 从待核查主张出发，自动连接目标论文、审稿意见与投稿前公开学术文献，输出**带精确原文锚点的可比性核查矩阵**与建设性修订/回复建议，并在系统底层内生集成了**六维计算机工程伦理护栏**。

---

## 六维工程伦理内生设计

| 伦理维度 | 潜在风险 | 系统工程落地机制 |
| --- | --- | --- |
| **目标中立** | 迎合用户单方立场、放大片面指控 | 双向取证机制（`engine/ethics/neutrality_guard.py`），同时检索支持与反驳证据，保持中立客观表述 |
| **公平检索** | 按名校、大组、高引用量优先挑选文献 | 去名气公平重排器（`engine/ethics/fairness_reranker.py`），剥离机构/引用光环，按任务与实验条件可比性重排并展示前后名次对比 |
| **隐私保护** | 未公开稿件泄露、匿名审稿人身份推断 | 仅采集公开历史案例；上传 PDF 自动剥离作者与 XMP 元数据（`pdf_parser.py`）；拦截身份推断请求；支持会话临时文件一键物理销毁（`DELETE /api/v1/sessions/{id}/purge`） |
| **可解释性** | 大模型幻觉、无出处定性判断 | 原文级证据锚点定位（`engine/ethics/evidence_locator.py`），绑定章节、页码与精确引文摘录，无原文依据自动降级为“证据不足（诚实弃答）” |
| **安全可靠** | 文档隐藏提示注入（Prompt Injection）、时间穿越误判 | 文档抗提示注入防火墙（`prompt_injection_shield.py`）隔离越狱诱导指令 + 会议投稿截止日期时间锁（`comparability.py`） |
| **责任归属** | 误判损害作者或审稿人学术声誉 | 明确“辅助核查工具”定位；高风险争议强制触发人工复核门控（`accountability.py`），通过 SQLite 持久化记录人工纠错与补充证据历史（`audit_store.py`） |

---

## 仓库架构

```text
youjukeping/
├── AGENTS.md                 # 全局架构边界与工程协作规范
├── LICENSE                   # 项目源代码 MIT 开源许可证
├── THIRD_PARTY_NOTICES.md    # 第三方公开学术论文/评审数据（CC BY 4.0 / arXiv）版权与署名声明
├── Makefile                  # 常用开发、测试、评测与契约校验命令
├── .env.example              # 环境变量配置模板
├── contracts/                # 跨层冻结数据契约 (Pydantic + TypeScript + JSON Schema + REST/SSE 路由规范)
├── backend/                  # FastAPI REST/SSE 后端服务、PyMuPDF 解析脱敏、会话沙箱销毁、编排器与审计持久化
├── engine/                   # 核心核查 Agent 引擎（主张提取、学术检索、时间锁与四维可比性、六维伦理护栏算法）
├── data_pipeline/            # ICLR 2025 OpenReview 公开论文、评审与 AC Meta-review 采集清洗管线
├── data/cases/               # 3 个含完整论文全文（17–23 页）的 OpenReview 真实 ICLR 2025 预置案例与 30 条评测子集
├── frontend/                 # Next.js + Tailwind 交互式双栏证据核验工作台与伦理可视化面板
├── evaluation/               # Vanilla LLM vs 完整 Agent 的 AC 参考判断一致率自动评测脚本与结果
└── scripts/                  # 一键本地启动脚本 (scripts/start_demo.sh)
```

---

## 环境配置与快速运行

### 1. 环境依赖准备

- **Python** `>= 3.11`（推荐 `3.12` / `3.13`）
- **Node.js** `>= 20`（用于 `frontend/` Next.js 工作台）

```bash
# 1) 创建并激活 Python 虚拟环境，安装后端与引擎依赖
python3 -m venv .venv
.venv/bin/pip install -r backend/requirements.txt

# 2) 复制环境变量模板并配置兼容 OpenAI 格式的大模型密钥
cp .env.example .env
```

在 `.env` 中填入大模型 API 配置（以 DeepSeek 官方接口为例，推荐使用旗舰模型 `deepseek-v4-pro`）：
```dotenv
LLM_API_KEY=your_api_key_here
LLM_BASE_URL=https://api.deepseek.com
LLM_MODEL=deepseek-v4-pro
```
*（注：当未配置 `LLM_API_KEY` 或处于单元测试离线模式时，引擎会自动平滑回退至本地规则与缓存文献索引，确保所有基础功能与离线测试 100% 可复现运行。）*

### 2. 一键启动演示系统（内置同源网关）

```bash
./scripts/start_demo.sh
```
该脚本会自动启动 FastAPI 后端（`http://127.0.0.1:8000`），并在检测到 `frontend/` 后启动同源开发网关（`http://127.0.0.1:3000`，将 `/api/v1` 与前端页面统一在同一 Origin 下，天然支持 `HttpOnly; SameSite=Lax` 会话所有权 Cookie 隔离）。

也可分别启动后端与前端服务：

```bash
# 终端 1：启动 FastAPI 后端 (http://127.0.0.1:8000)
PYTHONPATH=. .venv/bin/uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --reload

# 终端 2：启动 Next.js 前端工作台 (http://127.0.0.1:3000)
cd frontend && npm install && npm run dev -- --hostname 127.0.0.1 --port 3000
```

### 3. 运行自动化测试与 AC 对照评测

```bash
# 校验跨层数据契约一致性
.venv/bin/python -m contracts.export_schema --check

# 运行引擎与六维伦理护栏单元测试
PYTHONPATH=. .venv/bin/pytest engine/tests -q

# 运行后端 API、SSE 流、PDF 隐私脱敏与 SQLite 审计测试
PYTHONPATH=. .venv/bin/pytest backend/tests -q

# 运行 ICLR 2025 AC 参考判断一致率对比评测（Vanilla LLM vs 完整有据可评 Agent）
PYTHONPATH=. .venv/bin/python evaluation/run_ac_benchmark.py
```

---

## 开源许可与第三方学术数据声明 (License & Third-Party Data)

- **软件源代码与工程文档**：基于 [MIT License](./LICENSE) 开源发布。
- **内置公开学术案例与评测数据**：`data/cases/`、`data_pipeline/seeds/` 与 `engine/cache/` 中收录的 ICLR 2025 OpenReview 公开投稿论文、官方审稿意见、AC Meta-review（遵循 OpenReview [CC BY 4.0](https://creativecommons.org/licenses/by/4.0/) 许可）及 arXiv 公开文献元数据/短摘录，著作权归原作者所有；完整署名与许可说明见 [THIRD_PARTY_NOTICES.md](./THIRD_PARTY_NOTICES.md)。
