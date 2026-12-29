<p align="left">
  <img src="./docs/assets/logo-horizontal.svg" alt="法智合规 LegalGuard Logo" height="68" />
</p>

# 法智合规 LegalGuard — 企业合同与方案 AI 合规审查系统

面向企业法务、合规与业务团队的**混合安全架构 AI 合规审查系统**：文档解析、合规知识库检索与可逆脱敏全部运行在公司本地；经人工确认放行后的脱敏文本再调用外部商业大模型 API 进行 **Checklist + RAG 双引擎并发审查**与 **Verifier 二次复核**；最终在本地还原真实实体并输出带**多维可解释置信度**的双栏联动审阅台、Word 原生批注回写、A4 排版级 PDF 报告与 Excel 风险台账。

---

## 核心功能特性（Phase 1 + Phase 2 已就绪）

### 1. 全格式本地文档解析与扫描件 OCR
- **多格式支持**：原生支持 `.docx`、`.pptx`（幻灯片标题、正文、原生表格与演讲者备注）、`.pdf`、`.txt` / `.md`，全部采用纯 Python OpenXML 解析（零 `lxml` C 编译依赖，兼容 Python 3.11–3.15）。
- **扫描件 PDF 自动路由**：逐页检测文字覆盖率，低覆盖扫描页自动路由至本地纯 CPU **RapidOCR (ONNX)** 识别（Docker 生产镜像已内置）。
- **坐标锚定与修订检测**：保留章节路径、表格 Markdown 结构、Word 段落定位符（`xml_xpath`）与修订痕迹（Tracked Changes）预警。

### 2. 本地三层可逆脱敏网关与人工放行阀门
- **三层离线识别**：高精度正则层（身份证/信用代码/银行账号/手机/邮箱）+ 中文实体识别层（公司主体保留甲乙方角色语义如 `[甲方_主体A]`、自然人、地址）+ 企业自定义敏感词与白名单。
- **合规阈值保护**：自动保留违约金比例、账期天数、质保期、SLA 等判定特征；合同金额支持 **数量级区间化（推荐）** / **严格隐藏** / **保留原值**。
- **人工预览放行与白名单闭环**：Web 端彩色实体对照预览，支持鼠标划选补充漏网敏感词（可选实体类型）、一键加入全局白名单；确认放行前 0 字节数据离开内网。
- **本地加密映射与自动还原**：AES 加密存储实体映射库，审阅台与所有导出报告均在本地自动还原真实主体名称。

### 3. 合规知识库与双引擎并发审查
- **主从（Master-Detail）向量库管理**：导入公司制度文档（支持 `.docx`/`.pptx`/`.pdf`/`.txt`/`.md`）本地切片并向量化；提供**切片详情抽屉**（全文复制、128 维本地向量/BM25 高频词透视、相邻切片顺读、在线编辑并自动重算向量）与本地混合检索召回测试。
- **AI 一键提炼 Checklist 规则草稿**：从已入库制度文档自动提炼结构化 `DRAFT` 规则并绑定原法条切片，法务审核微调后支持**一键批量发布**；支持 Checklist 规则集 **CSV 批量导入与导出**（兼容 UTF-8 / GBK，可直接用 Excel 维护）。
- **Checklist + RAG 双引擎并发审查**：
  - 按「文档类型 × 我方立场（甲方/乙方/中立）」隔离规则集，Checklist 引擎采用可控并发池 + 指数退避自动重试 + 单条异常隔离，彻底解决「必备条款缺失漏检」与立场混淆；
  - RAG 兜底引擎按章节聚合正文后精选 Top-N 高相关章节并发排查，兼顾上下文完整度与 Token 成本控制；
  - 支持对已完成/失败任务一键 **「重新审查」**（复用已放行脱敏文本，按最新规则/模型直接重跑）。

### 4. 多维可解释置信度与防幻觉熔断
- **四态结论 + 三级风险**：`合规` / `不合规` / `条款缺失` / `存疑待核` × `高风险（红线阻断）` / `中风险` / `低风险`。
- **四维加权置信度模型**：综合计算 `原文锚定校验 (35%) + 规则客观度 (20%) + Verifier 二次独立复核一致性 (30%) + 结构化推理清晰度 (15%)`。
- **防幻觉熔断机制**：若大模型引用的合同原文在文档中定位失败，自动触发熔断（置信度封顶 ≤ 45%、强制降级为 `存疑待核` 且不错误挂载段落）。

### 5. 双栏原文联动审阅台 & 多格式交付
- **高对比高亮与精确双向定位**：左侧展示本地还原后的原文，支持焦点段落脉冲高亮、句内精确 `<mark>` 划亮、原文关键词搜索及「上一处 / 下一处」步进导航；右侧支持筛选、采纳、一键采纳全部高置信建议、改判合规、标误报并沉淀为规则例外案例（Few-shot）。
- **四种专业导出格式**：
  1. **带 Word 原生批注的原合同（`.docx` Comments）**：OpenXML 精准回写批注，100% 保留原合同排版与表格；
  2. **结构化合规审查汇总报告（`.docx`）**；
  3. **A4 排版级可打印 / 另存为 PDF 报告**；
  4. **Excel 兼容风险明细台账（UTF-8 BOM `.csv`）**。

### 6. 企业级安全治理与体验细节
- **RBAC 权限隔离与成员管理**：支持 `ADMIN`（系统管理员）、`LEGAL`（法务审核员）、`BUSINESS`（业务经办人）角色权限控制与管理员后台增删改成员。
- **出境审计与定时自动销毁**：每次调用外部商业大模型强制落盘脱敏载荷快照、Token 与耗时日志；内置后台定时清理协程（每 6 小时自动销毁过期原件并清空过期映射表），支持手动即时清理。
- **多模型热切换与连通探针**：统一 OpenAI 兼容适配层（内置 DeepSeek / 通义千问 Qwen / 智谱 GLM 预设），支持后台热更新与 **一键测试 API 连通性**。
- **全站列表分页、搜索、批量删除与统一反馈**：所有业务列表均支持服务端分页与多选批量删除，全站操作配备统一浮动 Toast 与高危二次确认弹窗。

---

## 快速启动（本地零 Docker 开发模式）

### 方式一：Windows 一键启动
先分别安装前后端依赖后，在项目根目录运行：
```powershell
.\start-dev.ps1
```

### 方式二：分终端手动启动

1. **启动后端（FastAPI）**：
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```
首次启动会自动初始化 SQLite 数据库、内置示例规则集与政策知识库，并在 `backend/data/sample_docs/` 下生成 3 份真实测试样本（`.docx` 采购合同、`.docx` 技术方案、`.pptx` 招投标演示方案）。

2. **启动前端（React + TypeScript + Vite）**：
```powershell
cd frontend
npm install
npm run dev
```
启动后访问 **http://localhost:5173**（后端 Swagger API 文档：**http://127.0.0.1:8000/docs**）。

> **零 Key 演示模式**：未填写 `LLM_API_KEY` 时，系统自动启用内置「本地演示推理与复核引擎」，可直接零配置体验全链路。前往左侧 **「系统与模型设置」** 填入 DeepSeek / 通义千问 / 智谱 API Key 并点击「测试 API 连通性」通过后保存，即可无缝热切换为真实大模型审查。

---

## 生产部署（纯 CPU 服务器 Docker Compose）

目标硬件建议：普通无 GPU 服务器（8~16 核 CPU，16~32GB 内存），镜像内置 PostgreSQL 16 + `pgvector`、Redis 与纯 CPU **RapidOCR (ONNX)**：

```bash
cp .env.example .env
# 编辑 .env 填入 LLM_API_KEY、APP_SECRET_KEY 与数据库密码
docker compose up -d --build
```
部署完成后访问 `http://<server-ip>:3000`。

---

## 项目目录结构

```text
contract-audit-rag/
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI 入口与定时销毁 lifespan 调度
│   │   ├── models.py              # SQLAlchemy ORM 数据模型
│   │   ├── pagination.py          # 通用分页查询工具
│   │   ├── security.py            # AES / HMAC 本地映射加密
│   │   ├── seed.py                # 初始化 RBAC 用户、规则集、政策库与 3 份真实样本
│   │   ├── routers/
│   │   │   ├── tasks.py           # 上传解析、脱敏网关、并发审查、重审、双栏审阅与 4 种导出
│   │   │   ├── kb.py              # 规则集/规则 CRUD、CSV 导入导出、切片详情、AI 提炼草稿
│   │   │   └── governance.py      # 出境审计日志、模型配置与连通探针、敏感词库、RBAC 成员管理
│   │   └── services/
│   │       ├── parser.py          # 统一多格式文档解析（DOCX/PPTX/PDF/TXT）
│   │       ├── docx_xml.py        # 纯 Python OpenXML Word 读写与原生批注回写
│   │       ├── pptx_xml.py        # 纯 Python OpenXML PPTX 幻灯片/表格/备注解析
│   │       ├── ocr_engine.py      # RapidOCR (ONNX) 扫描件 PDF 本地识别封装
│   │       ├── desensitizer.py    # 三层本地可逆脱敏与阈值保护引擎
│   │       ├── retriever.py       # 本地 BM25 + 向量混合检索引擎
│   │       ├── llm_client.py      # OpenAI 兼容并发客户端与指数退避重试
│   │       ├── audit_engine.py    # Checklist 并发 + 按章节聚合 RAG 双引擎编排
│   │       ├── confidence.py      # 四维可解释置信度与防幻觉锚定熔断器
│   │       ├── rule_extractor.py  # 制度文档一键 AI 提炼 Checklist 规则草稿
│   │       ├── report_exporter.py # 原生批注 Word / 汇总 Word / PDF 打印版 / Excel CSV 导出
│   │       └── scheduler.py       # 过期原件与加密映射表后台定时销毁协程
│   ├── tests/test_pipeline.py     # 端到端隔离自动化测试套件（7 组用例）
│   ├── requirements.txt           # 本地轻量纯 Python 依赖
│   ├── requirements-docker.txt    # 生产 Docker 扩展依赖（pgvector / RapidOCR / FastEmbed）
│   └── Dockerfile
├── frontend/                      # React 18 + TypeScript + Vite + TailwindCSS 前端应用
├── docs/ARCHITECTURE.md           # 完整系统架构与详细设计方案
├── docker-compose.yml             # 生产级纯 CPU 一键部署编排
└── start-dev.ps1                  # Windows 本地一键开发启动脚本
```

## 自动化测试

```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

## 架构文档与路线图
- 详细架构设计：[docs/ARCHITECTURE.md](./docs/ARCHITECTURE.md)
- **Phase 1（已完成）**：核心全链路 MVP、双引擎并发审查、AI 提炼规则草稿、双栏高亮联动、分页与批量删除。
- **Phase 2（已完成）**：`.pptx` 解析、RapidOCR 扫描件路由、打印级 PDF 与 Excel CSV 导出、规则集 CSV 导入导出、定时自动销毁、API 连通探针与 RBAC 成员管理。
- **Phase 3（规划中）**：批量多文件队列审查、合同前后版本 Diff 增量复审、误报率/准确率统计看板与 OA/飞书/钉钉 Webhook 集成。
