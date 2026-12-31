<p align="left">
  <img src="./docs/assets/logo-horizontal.svg" alt="法智合规 LegalGuard Logo" height="68" />
</p>

# 法智合规 LegalGuard — 企业合同与方案 AI 合规审查系统

面向企业法务、合规与业务团队的**混合安全架构 AI 合规审查系统**：文档解析、多 Sheet Excel 合规库向量化与可逆脱敏全部运行在公司本地；经人工确认放行后的脱敏文本再调用外部商业大模型 API 或纯内网离线 Ollama 进行 **全文锚点批量审查 + RAG 兜底双引擎** 与 **Verifier 二次复核**；最终在本地还原真实实体并输出带**多维可解释置信度**、**归口部门**与**义务溯源**的双栏联动审阅台、Word 原生批注回写、A4 排版级 PDF 报告与 Excel 风险台账。

---

## 核心功能特性

### 1. 全格式本地文档解析与多 Sheet Excel 合规库原生导入
- **多格式解析**：原生支持 `.doc`（Word 97–2003 OLE2 二进制、RTF、WordML 及 OA 导出 HTML/MHTML 兼容格式）、`.docx`、`.pptx`（幻灯片标题、正文、原生表格与备注）、`.xlsx`（多工作表合并单元格自动展开）、`.pdf`、`.txt` / `.md`，全部采用纯 Python 实现（零 `lxml` / LibreOffice / Office 外部依赖，完美兼容 Python 3.11–3.15）。
- **企业级多 Sheet Excel 合规库导入向导**：
  - 专为 GB/T 35770 / ISO 37301 企业合规义务库设计，原生适配 `序号 | 风险编号 | 业务领域 | 业务类别 | 合规义务 | 合规风险 | 风险等级 | 义务溯源 | 溯源类型 | 归口部门` 10 列格式，自动识别表头并向下补齐纵向合并单元格；
  - 支持勾选任意工作表（如 14 个业务领域 Sheet），逐表预览前 3 行数据与字段映射，一键按 **「每 Sheet 建独立业务领域规则集」** 或合并导入，并同步写入本地 RAG 向量库；
  - **归口部门与义务溯源全链路透传**：自动展示在规则列表、双栏审阅台卡片以及 Word 原生批注、汇总 Word、PDF 报告与 Excel CSV 台账中。
- **扫描件 PDF 自动路由**：逐页检测文字覆盖率，低覆盖扫描页自动路由至本地纯 CPU **RapidOCR (ONNX)** 识别（Docker 生产镜像已内置）。

### 2. 真实语义向量引擎（纯离线高安全 Ollama + 在线免费 API）
- **本地纯离线最高安全**：原生支持本机/内网 **Ollama `bge-m3`**（1024 维中英多语，企业合规库 100% 不出内网、永久免费）。
- **在线免费与商业向量 API**：兼容 OpenAI `/embeddings` 协议（内置硅基流动免费 `BAAI/bge-m3`、阿里云百炼 `text-embedding-v3` 预设）及零依赖本地兜底模式。
- **一键连通探针与全库重建向量**：支持后台热切换向量引擎、测试向量维度与延迟，以及一键对全库制度切片与结构化规则重算向量索引。

### 3. 本地三层可逆脱敏网关与人工放行阀门
- **三层离线识别**：高精度正则层（身份证/信用代码/银行账号/手机/邮箱）+ 中文实体识别层（公司主体保留甲乙方角色语义如 `[甲方_主体A]`、自然人、地址）+ 企业自定义敏感词与白名单。
- **合规阈值保护**：自动保留违约金比例、账期天数、质保期、SLA 等关键数值特征；合同金额支持 **数量级区间化（推荐）** / **严格隐藏** / **保留原值**。
- **人工预览放行与本地还原**：Web 端彩色实体对照预览，支持划选补充漏网敏感词与一键加入白名单；确认放行前 0 字节离开内网；AES/HMAC 加密保存实体映射库并在本地自动还原真实主体。

### 4. 全文锚点批量审查引擎 + 多领域规则集组合
- **全文锚点 `[B001]` 批量审查（≤ 35,000 字零漏检）**：常规合同与方案自动将带段落锚点的脱敏全文与每批 5 条规则打包并发核查，结合前缀缓存大幅降低 API 调用次数与成本，彻底消除片段检索漏掉例外条款与附件但书的问题；超长文档自动切换真实语义向量检索路由。
- **多领域规则集自由组合与语义预筛**：审查工作台支持同时多选多个业务领域规则集（如「数据安全 + 采购管理 + 知识产权」）；当规则超过 30 条时自动启用语义预筛保留高危必备红线与 Top 高相关义务。
- **多维可解释置信度 + 防幻觉熔断 + 独立 Verifier 复核**：
  - 四态结论（`合规` / `不合规` / `条款缺失` / `存疑待核`）× 三级风险（`高` / `中` / `低`）；
  - 四维加权置信度：`原文锚定校验 (35%) + 规则客观度 (20%) + Verifier 复核一致 (30%) + 推理清晰度 (15%)`，引文定位失败自动触发防幻觉熔断（≤ 45% 降级为存疑）；
  - 内置免费/离线模型一键预设：**智谱 `glm-4.7-flash`（官方免费）**、**硅基流动免费 7B**、**本地 Ollama `qwen3:8b`（纯内网离线）**、**DeepSeek V4（`deepseek-flash` / `deepseek-v4-pro`）**、**通义千问（`qwen4-max` / `qwen3.7-plus` / `qwen3.8-flash`）**。

### 5. 双栏原文联动审阅台 & 多格式交付
- **高对比高亮与精确双向定位**：左侧展示本地还原后的原文，支持焦点脉冲高亮、句内 `<mark>` 精确划亮、原文搜索与「上一处/下一处」步进跳转；右侧支持筛选、采纳、一键采纳全部高置信建议、改判合规、标误报并沉淀为规则例外案例（Few-shot）。
- **四种专业导出格式**：
  1. **带 Word 原生批注的原合同（`.docx` Comments）**：OpenXML 精准回写批注，100% 保留原排版与表格；
  2. **结构化合规审查汇总报告（`.docx`）**；
  3. **A4 排版级可打印 / 另存为 PDF 报告**；
  4. **Excel 兼容风险明细台账（UTF-8 BOM `.csv`，含归口部门与义务溯源列）**。

### 6. 生产级认证与动态 RBAC 权限体系
- **强安全身份认证与会话控制**：
  - 独立登录网关，采用 **PBKDF2-HMAC-SHA256**（310,000 次迭代）加盐密码哈希与密码复杂度策略；
  - 签发 HS256 **JWT + HttpOnly Cookie**，彻底移除客户端伪造请求头；
  - 支持连续 5 次错密自动锁定（`423 Locked`）、首次登录强制改密、以及基于 `token_version` 的**即时会话吊销**（改密、登出、变更角色、停用账号或管理员重置密码后旧令牌立即失效）。
- **组织、角色、成员全量 CRUD 与动态权限矩阵**：
  - **成员管理**：新增/弹窗修改/停用启用/重置密码/安全删除（删除离职成员时自动移交历史审查记录归档）；
  - **角色与权限矩阵**：内置 `ADMIN`、`LEGAL`、`BUSINESS` 三大系统角色，支持新增/编辑/删除**自定义角色**，细粒度勾选 20 项功能权限，并支持三档数据隔离范围（**`ALL` 全公司 / `DEPARTMENT` 本部门 / `OWN` 仅本人**），全量接口强制零 IDOR 防越权校验；
  - **部门架构管理**：支持多级上下级部门增删改查、防循环层级校验、部门重命名自动同步关联成员与删除保护。
- **模块化独立治理菜单与双审计日志**：
  - 侧边栏按权限动态划分为「合规业务」「安全与审计」「系统与权限」三大分区，将**脱敏敏感词库**、**安全与出境审计**（出境脱敏日志 + 安全与权限事件审计日志）、**组织与权限中心**、**模型与向量网关**、**存储与引擎治理**全部拆分为独立页面；
  - 内置后台定时销毁协程（每 6 小时自动清理过期原件并清空过期映射表），全站支持分页、搜索、批量删除与统一 Toast / 二次确认交互。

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
首次启动会自动初始化 SQLite 数据库、默认角色与部门、示例规则集与政策知识库。

2. **启动前端（React + TypeScript + Vite）**：
```powershell
cd frontend
npm install
npm run dev
```
启动后访问 **http://localhost:5173**（后端 Swagger API 文档：**http://127.0.0.1:8000/docs**）。

### 初始内置账号（生产上线后请务必通过左下角「修改密码」及时更换）

| 角色 | 账号 | 初始密码 | 数据可见范围与默认职责 |
|---|---|---|---|
| 系统管理员 (`ADMIN`) | `admin` | `Admin@123` | 全公司数据 · 组织/角色/成员、模型与向量网关、存储治理与全部审计 |
| 法务审核员 (`LEGAL`) | `legal` | `Legal@123` | 全公司数据 · 维护知识库/Excel 规则、全局复核、敏感词库与出境审计 |
| 业务经办人 (`BUSINESS`) | `business` | `Biz@123` | 仅本人数据 · 上传脱敏并审查导出本人合同，只读浏览知识库 |

### 推荐模型与纯离线向量组合
- **高安全纯离线（0 成本 · 数据 100% 不出内网）**：本机安装 Ollama 后执行 `ollama pull bge-m3` 与 `ollama pull qwen3:8b`，进入 **「模型与向量网关」** 套用本地 Ollama 预设即可。
- **高准确率混合安全（免费/低成本）**：向量引擎使用本地离线 **Ollama `bge-m3`**（确保企业合规库不出内网），大模型接入 **智谱 `glm-4.7-flash`（官方免费）** 或 **DeepSeek V4（`deepseek-flash` / `deepseek-v4-pro`）**（仅脱敏放行后的待审文本出境，完整留痕可审计）。

---

## 生产部署（纯 CPU 服务器 Docker Compose）

目标硬件建议：普通无 GPU 服务器（8~16 核 CPU，16~32GB 内存），镜像内置 PostgreSQL 16 + `pgvector`、Redis 与纯 CPU **RapidOCR (ONNX)**：

```bash
cp .env.example .env
# 生产环境务必修改 APP_SECRET_KEY、AUTH_COOKIE_SECURE=true、CORS_ALLOW_ORIGINS 及 LLM_API_KEY
docker compose up -d --build
```
部署完成后访问 `http://<server-ip>:3000`。

---

## 项目目录结构

```text
contract-audit-rag/
├── backend/
│   ├── app/
│   │   ├── main.py                # FastAPI 入口、CORS 配置与定时销毁 lifespan
│   │   ├── config.py              # 环境变量配置（密钥、JWT TTL、防爆破阈值、CORS）
│   │   ├── database.py            # SQLAlchemy 引擎与幂等无损字段迁移
│   │   ├── models.py              # ORM 数据模型（Role/Department/User/SecurityAuditLog/Task/KB 等）
│   │   ├── auth.py                # JWT 验签、动态权限目录、数据范围隔离与防 IDOR 校验
│   │   ├── security.py            # PBKDF2 密码哈希、HS256 JWT、AES/HMAC 脱敏映射加密
│   │   ├── seed.py                # 初始化系统角色/部门/账号、文档类型、规则集与政策库
│   │   ├── routers/
│   │   │   ├── auth.py            # 登录、登出、当前身份与自助改密接口
│   │   │   ├── tasks.py           # 上传解析、脱敏网关、多规则集并发审查、双栏审阅与 4 种导出
│   │   │   ├── kb.py              # 规则集/规则 CRUD、多 Sheet Excel/CSV 导入、向量重建、AI 提炼
│   │   │   └── governance.py      # 角色/部门/成员 CRUD、出境与安全审计、模型/向量配置与清理
│   │   └── services/
│   │       ├── parser.py          # 统一多格式文档解析（DOC/DOCX/PPTX/XLSX/PDF/TXT）
│   │       ├── doc_legacy.py      # 纯 Python .doc 解析（OLE2 MS-CFB/MS-DOC、RTF、WordML、HTML/MHTML）
│   │       ├── docx_xml.py        # 纯 Python OpenXML Word 读写与原生批注回写
│   │       ├── pptx_xml.py        # 纯 Python OpenXML PPTX 幻灯片/表格/备注解析
│   │       ├── xlsx_xml.py        # 纯 Python OpenXML 多 Sheet Excel 合规库解析与合并单元格展开
│   │       ├── ocr_engine.py      # RapidOCR (ONNX) 扫描件 PDF 本地识别封装
│   │       ├── desensitizer.py    # 三层本地可逆脱敏与阈值保护引擎
│   │       ├── embedding_client.py# 真实语义向量引擎（Ollama bge-m3 / OpenAI 兼容 / 本地兜底）
│   │       ├── retriever.py       # BM25 + 语义向量混合检索引擎
│   │       ├── llm_client.py      # OpenAI 兼容并发客户端与指数退避重试
│   │       ├── audit_engine.py    # 全文锚点批量审查 + 语义预筛 + RAG 兜底双引擎
│   │       ├── confidence.py      # 四维可解释置信度与防幻觉锚定熔断器
│   │       ├── rule_extractor.py  # 制度文档一键 AI 提炼 Checklist 规则草稿
│   │       ├── report_exporter.py # 原生批注 Word / 汇总 Word / PDF 打印版 / Excel CSV 导出
│   │       └── scheduler.py       # 过期原件与加密映射表后台定时销毁协程
│   ├── tests/test_pipeline.py     # 端到端隔离自动化测试套件（11 组全链路与安全用例）
│   ├── requirements.txt           # 本地轻量纯 Python 依赖
│   ├── requirements-docker.txt    # 生产 Docker 扩展依赖（pgvector / RapidOCR / FastEmbed）
│   └── Dockerfile
├── frontend/
│   └── src/pages/
│       ├── LoginPage.tsx          # 生产级安全登录页
│       ├── WorkbenchPage.tsx      # 审查工作台（多领域规则集勾选与任务队列）
│       ├── DesensitizationPage.tsx# 本地脱敏预览与人工放行网关
│       ├── ReviewPage.tsx         # 双栏原文联动审阅台
│       ├── KnowledgeBasePage.tsx  # Checklist、多 Sheet Excel 导入向导与向量库管理
│       ├── SensitiveDictPage.tsx  # 脱敏敏感词库与白名单独立页
│       ├── AuditLogsPage.tsx      # 出境脱敏审计 + 安全与权限审计日志页
│       ├── RbacManagementPage.tsx # 组织与权限中心（成员 / 角色权限矩阵 / 部门架构）
│       ├── ModelGatewayPage.tsx   # 大模型网关与语义向量引擎独立配置页
│       └── SystemSecurityPage.tsx # 本地解析 OCR 与自动销毁策略页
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
- **Phase 2（已完成）**：`.pptx` 解析、RapidOCR 扫描件路由、打印级 PDF 与 Excel CSV 导出、定时自动销毁、API 连通探针与品牌视觉 Logo。
- **Phase 2.5 生产化升级（已完成）**：14-Sheet 企业级 `.xlsx` 合规库导入向导、纯离线 Ollama `bge-m3` 语义向量引擎、全文锚点 `[B001]` 批量审查、归口部门与义务溯源透传、JWT 生产级认证与动态 RBAC（角色/部门/成员全量 CRUD + 数据范围隔离 + 独立模块化治理菜单）。
- **Phase 3（规划中）**：批量多文件队列审查、合同前后版本 Diff 增量复审、误报率/准确率统计看板与 OA/飞书/钉钉 Webhook 集成。
