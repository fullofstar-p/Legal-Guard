# 企业级合同与方案 AI 合规审查系统（Contract Audit RAG）架构与详细设计方案

> [!NOTE]
> 本文档基于前期 10 轮需求对齐形成，面向**纯 CPU 本地服务器（8~16 核、16~32GB 内存）+ 外部商业大模型 API** 的混合安全架构，目标是在保障核心商业秘密不出内网的前提下，实现合同与方案的自动化、可溯源、高可信合规审查。

---

## 1. 需求全景与补充盲区对照

在你的初始构想（本地知识库切片向量化 + 脱敏输入 + 输出带置信度合规报告）基础上，我们结合企业法务与合规审查的实际落地难点，系统性补齐了以下 **8 个核心盲区**：

| 序号 | 初始思路 / 常见盲区 | 实际落地痛点 | 本方案补充的工程设计 |
| :--- | :--- | :--- | :--- |
| **1** | 仅靠合规库切片向量化（纯 RAG） | 合同中**遗漏必备条款**（如漏写保密、违约金）时，用合同去搜向量库完全搜不到对应规则，导致严重漏检 | **Checklist（结构化审查清单）+ RAG 混合检索双引擎**：Checklist 逐条扫描防漏检，RAG 兜底扫描非标陷阱条款 |
| **2** | 所有合规规则混在一个知识库 | 采购合同（我方甲方）与销售合同（我方乙方）的利益立场相反，混检极易张冠李戴 | **按“文档类型 × 我方立场（甲方/乙方/中立）”隔离规则集**，支持导入制度文档后 AI 自动提炼可编辑清单 |
| **3** | 脱敏靠人工或“一刀切”全脱敏 | 人工脱敏耗时抵消提效；若把所有数字/比例全脱敏，AI 无法判断“违约金是否超 20%”“账期是否超 60 天” | **本地分级自动脱敏 + 人工预览放行 + 报告本地自动还原**：强脱敏实体身份信息，默认保留规则判定所需的比例/周期等数值特征 |
| **4** | 让大模型直接打 0~100% 置信度 | 大模型普遍存在“过度自信”与幻觉问题，胡说八道时也常输出 92% 置信度 | **四态结论 + 多维可解释置信度模型**：原文精准锚定校验（防幻觉熔断）+ 规则客观度 + 高风险/存疑项二次独立复核（Verifier） |
| **5** | 扫描件 PDF 与复杂表格失真 | 合同扫描件无法提取文字，付款节点表/报价表解析后行列错乱导致误判 | **纯 CPU 轻量化本地解析栈**：RapidOCR（ONNX）+ 表格结构还原为 Markdown + 段落/页码级坐标锚点留存 |
| **6** | 仅输出纯文本报告 | 审阅人需在几十页原合同中手动 `Ctrl+F` 定位，且修改意见难以直接发给对方谈判 | **Web 双栏原文联动审阅台 + 原生 Word（`.docx`）批注回写**（不破坏原排版）+ Word/PDF 汇总报告导出 |
| **7** | 越用越准的持续进化机制缺失 | 业务特例导致的误报每次审查都反复出现 | **人工纠偏闭环**：法务在审阅台标记“误报”并填原因，可一键沉淀为对应规则的例外案例（Negative Few-shot） |
| **8** | 混合模式下的内审与信息安全合规 | IT/安全部门会质疑“到底把什么文本发给了外部 API？原件留在服务器上安全吗？” | **RBAC 权限隔离 + 出境脱敏文本审计日志**（完整记录每次发往外部 API 的脱敏快照）+ **原件与映射表定时自动销毁** |

---

## 2. 总体系统架构设计

整个系统严格划分为**公司内网安全边界（纯 CPU 本地 Docker 集群）**与**外部商业大模型服务（仅接触人工确认放行后的脱敏文本）**两大区域：

```mermaid
flowchart TD
    subgraph Client["前端交互层 (React + TypeScript)"]
        UI_Upload["文档上传与立场配置"]
        UI_Desens["脱敏预览确认网关"]
        UI_Review["双栏原文联动审阅台"]
        UI_KB["合规知识库与规则清单管理"]
        UI_Audit["RBAC权限与出境审计日志"]
    end

    subgraph Intranet["公司内网安全边界 (纯CPU Docker Compose)"]
        API["FastAPI 核心服务层 (鉴权/任务编排/SSE推送)"]
        Queue["Redis + Celery 异步任务队列"]

        subgraph LocalAI["本地轻量化处理与AI模块 (全ONNX/CPU)"]
            Parser["文档解析引擎 (PyMuPDF/docx/pptx + RapidOCR)"]
            DesensEngine["本地可逆脱敏引擎 (正则 + ONNX NER + 敏感词库)"]
            Embedder["本地向量与重排 (BGE ONNX + BM25)"]
        end

        subgraph AuditCore["双引擎合规审查编排层"]
            RuleExtractor["AI规则提炼器 (制度文档转Checklist)"]
            ChecklistEngine["引擎1: Checklist逐条扫描 (防条款缺失)"]
            RagScanner["引擎2: 全文RAG兜底扫描 (捕获非标陷阱)"]
            ConfidenceEngine["多维置信度计算与Verifier二次复核"]
            ReportGen["报告生成与Word原生批注回写"]
        end

        subgraph Storage["本地持久化存储"]
            PG["PostgreSQL + pgvector (业务/规则/向量/审计日志)"]
            Vault["本地加密映射库 (AES-256 + TTL自动清理)"]
            LocalFS["本地文件卷 (原件/报告定时清理)"]
        end
    end

    subgraph External["外部商业大模型 API (OpenAI兼容协议 / Zero Data Retention)"]
        LLM_Main["主审查推理模型 (如 DeepSeek / Qwen-Max)"]
        LLM_Verify["二次复核模型 Verifier (独立批判视角)"]
        LLM_Fast["轻量提取模型 (如 Qwen-Plus / DeepSeek-Chat)"]
    end

    Client --> API
    API --> Queue
    API --> PG
    Queue --> Parser
    Parser --> DesensEngine
    DesensEngine <--> Vault
    DesensEngine --> UI_Desens
    UI_Desens -->|"人工点击确认放行"| AuditCore

    UI_KB --> Parser
    Parser --> Embedder
    Embedder --> PG
    RuleExtractor --> LLM_Fast

    ChecklistEngine <--> Embedder
    RagScanner <--> Embedder
    ChecklistEngine -->|"仅发送脱敏文本 + 写审计日志"| LLM_Main
    RagScanner -->|"仅发送脱敏文本 + 写审计日志"| LLM_Main
    ConfidenceEngine -->|"高风险/存疑项复核"| LLM_Verify
    ConfidenceEngine --> ReportGen
    ReportGen <-->|"本地反向还原真实实体"| Vault
    ReportGen --> LocalFS
    ReportGen --> UI_Review
```

> [!IMPORTANT]
> **核心安全红线**：
> 1. **合规知识库原文向量化完全在本地执行**（本地 ONNX Embedding + 本地 PostgreSQL `pgvector`），公司内部制度与历史案例原件不经外部 Embedding API。
> 2. **严格的放行阀门（Approval Gate）**：在状态机中，任务必须经过用户显式确认 `DESENSITIZATION_APPROVED` 后，后台 Worker 才被允许调用外部大模型网关，并在调用前强制落盘一条 `outbound_api_audit_logs` 出境审计记录。

---

## 3. 核心模块深度设计

### 3.1 模块 A：本地文档解析与统一坐标锚定（Document Ingestion）

为支持 Word / PDF（原生与扫描件）/ PPTX，并满足后续 **Web 原文高亮联动**与 **Word 原生批注回写**，所有待审文档在本地统一解析为结构化中间表示 `DocumentBlock`：

- **解析器路由**：
  - `.docx`：使用 `python-docx` + `lxml` 解析正文段落、嵌套表格（转为 Markdown 表格），记录每个段落的 XML 路径 `xml_xpath` 与运行索引，同时读取并提示文档中是否残留未接受的 Word 修订（Tracked Changes）。
  - `.pdf`：先用 `PyMuPDF (fitz)` 检测每页文本覆盖率；文字型页面直接提取文本与坐标 `bbox`，表格区域使用 `pdfplumber` 提取结构化表格；若页面为图片/扫描件（文字量低于阈值），自动切换至 **RapidOCR (ONNX CPU)** 进行行级识别与坐标提取。
  - `.pptx`：使用 `python-pptx` 按 Slide 页码提取文本框、表格和备注栏。
- **统一块结构（`DocumentBlock`）**：
  - 每段/每个表格生成一个记录，包含：`block_id`、`order_index`、`block_type`（heading / paragraph / table）、`section_path`（例如 `第三条 付款方式 > 3.2 违约金`）、`page_num`、`bbox`（PDF 坐标）或 `xml_xpath`（Word 定位符）、`raw_text`、`desensitized_text`。

---

### 3.2 模块 B：本地可逆脱敏网关与业务阈值保护

#### 1. 三层本地实体识别引擎（零外部依赖）
1. **高精度正则规则层**：身份证号、统一社会信用代码、银行账号、手机号/座机、邮箱、网址/IP、合同编号。
2. **轻量中文 NER 模型层**：本地运行 ONNX 量化版中文 NER（如基于 Lac / HanLP / MacBERT-NER-ONNX），识别组织机构名（ORG）、人名（PER）、具体地址（LOC）。
3. **企业自定义敏感词库层**：支持管理员在后台维护或批量导入 CSV（如：公司全称/简称、核心客户名单、供应商名单、内部项目代号、保密产品名），命中优先级最高。

#### 2. 分级脱敏策略（避免“过度脱敏导致无法审查”）
- **必须强脱敏（默认开启）**：主体名称（替换为 `[甲方_主体A]`、`[乙方_主体B]`，**保留甲乙方角色语义**！）、自然人姓名（`[人员_1]`）、证件号、银行账号、联系方式、具体地址、项目代号。
- **保留规则判定特征（默认不脱敏）**：违约金百分比（如 `20%`）、付款账期天数（如 `60日`）、质保期（如 `24个月`）、税率（如 `6%`）、管辖地省份/通用法律术语。
- **合同金额策略（可按次切换）**：
  - 模式 1（推荐）：保留金额数值或脱敏为**数量级区间**（如 `¥1,280,000` → `[金额_约100万-500万区间]`），既隐藏精确商业报价，又不影响“超 50 万需法务总监会签”等阈值合规审查。
  - 模式 2（严格保密）：完全替换为 `[金额_1]`。

#### 3. 人工预览确认放行与本地加密还原
- 解析脱敏后，任务暂停于 `AWAITING_CONFIRMATION` 状态。
- Web 端展示脱敏前后对照视图（不同实体类型用不同色块高亮），用户可：
  - 鼠标划选漏网敏感词 → 一键补充脱敏（并自动全局替换同词）；
  - 取消误脱敏词（如把某法规简称误判为人名）→ 可一键加入白名单；
  - 点击「确认无敏感泄露，开始 AI 合规审查」。
- 实体映射关系使用 **AES-256-GCM** 加密存入本地 `desensitization_vaults`，仅在本地生成报告、渲染审阅台与回写 Word 批注时即时解密还原，且带 `expires_at` 到期自动销毁机制。

---

### 3.3 模块 C：合规知识库与双引擎审查流水线

#### 1. 知识库结构与 AI 规则提炼
合规库实行**“制度原文库 + 结构化审查清单（Rule Set）”**双层管理：
- **规则集分组维度**：按 `doc_type`（采购合同 / 销售合同 / 保密协议 / 技术方案 / 招投标方案等）与 `party_stance`（我方甲方 / 我方乙方 / 中立）组织规则集，支持版本控制与启用/停用。
- **AI 辅助提炼流程**：法务上传公司《合同审查管理办法.docx》或《招投标合规红线.pdf》后，系统先在本地切片入库，随后调用轻量模型自动提炼为结构化规则草稿：
  - `rule_code`（如 `PUR-004`）、`title`（付款账期限制）、`category`（商务条款/知识产权/数据安全/违约责任）、`check_type`（`MANDATORY_PRESENCE` 必备项检查 / `THRESHOLD_CHECK` 阈值校验 / `SEMANTIC_RISK` 语义风险判断）、`compliance_standard`（合规标准描述）、`redline_condition`（不合规红线）、`default_severity`（HIGH / MEDIUM / LOW）、`source_chunk_ids`（绑定原始法条切片）。
  - 法务在界面审核微调后点击发布，即可参与审查。

#### 2. 双引擎并行审查时序

```mermaid
sequenceDiagram
    participant User as 业务/法务人员
    participant API as 本地编排服务
    participant LocalRAG as 本地混合检索 (pgvector+BM25+Rerank)
    participant MainLLM as 外部主审查模型
    participant Verifier as 外部二次复核模型
    participant Vault as 本地加密映射库

    User->>API: 确认脱敏文本并触发审查 (指定文档类型 + 我方立场)
    API->>API: 加载对应 RuleSet (N 条启用 Checklist 规则)

    par 引擎1: Checklist 逐条扫描 (防缺失/防偏离)
        loop 按规则维度分批并行处理
            API->>LocalRAG: 用规则关键词+语义检索待审文档 Top-K 段落
            alt 未召回任何相关条款且规则为必备项
                API->>MainLLM: 发送目录结构+弱相关段落，核实是否“条款缺失”
            else 召回相关段落
                API->>MainLLM: 发送脱敏段落 + 规则标准 + 历史例外案例(Few-shot)
            end
            MainLLM-->>API: 返回初审结构化 JSON (状态/风险/原文摘录/修改建议)
        end
    and 引擎2: 全文长尾风险兜底扫描
        loop 按章节语义切块遍历待审文档
            API->>LocalRAG: 用待审章节反向检索合规库原文与典型踩坑案例
            API->>MainLLM: 仅针对高相关命中的法条做非标陷阱排查
            MainLLM-->>API: 返回额外发现的潜在风险项
        end
    end

    API->>API: 结果去重聚合 + 原文锚定校验 (Ground Truth Check)
    API->>Verifier: 针对 HIGH 风险 / 不合规 / 缺失 / 低置信项发起批判性二次复核
    Verifier-->>API: 返回复核意见 (赞同 / 推翻 / 需补充条件)
    API->>API: 计算最终多维可解释置信度
    API->>Vault: 拉取映射表，在本地将报告与建议反向还原为真实主体名称
    API-->>User: SSE 推送完成，进入双栏审阅台
```

---

### 3.4 模块 D：多维可解释置信度与防幻觉模型

为了彻底解决大模型“盲目自信打高分”的问题，本系统不采用大模型单一自评分数，而是建立**四态结论 + 三级风险 + 四维加权置信度模型**。

#### 1. 判定状态与风险分级
- **四态结论**：
  - `COMPLIANT`（合规）
  - `NON_COMPLIANT`（不合规）
  - `MISSING`（必备条款缺失）
  - `UNCERTAIN`（表述模糊 / 存在前提条件 / 需人工复核）
- **三级风险**：`HIGH`（红线阻断，不可签批）、`MEDIUM`（建议修改或特批）、`LOW`（优化建议）。

#### 2. 置信度工程化计算公式

每条审查结论的最终置信度 $C_{\text{final}} \in [0, 1]$ 由四个可验证维度加权计算：

$$C_{\text{final}} = 0.35 \cdot S_{\text{grounding}} + 0.20 \cdot S_{\text{rule\_clarity}} + 0.30 \cdot S_{\text{consistency}} + 0.15 \cdot S_{\text{llm\_rubric}}$$

各维度定义与硬性熔断规则如下：

1. **证据锚定分 $S_{\text{grounding}}$（权重 35%，防幻觉核心）**：
   - 程序在本地校验模型输出的 `quoted_text`（合同原文摘录）能否在目标 `DocumentBlock` 中精确匹配或高模糊匹配（Levenshtein 相似度 ≥ 0.85），并校验引用的 `rule_id` / `source_chunk_id` 是否真实存在于知识库。
   - **幻觉熔断规则**：对于非 `MISSING` 类结论，若模型引用的合同原文在原文档中**完全定位失败**，系统直接触发熔断——强制将 $C_{\text{final}}$ 上限锁死为 `0.45`，状态降级为 `UNCERTAIN`，并标注“原文定位未命中，需人工核实”。
2. **规则客观度分 $S_{\text{rule\_clarity}}$（权重 20%）**：
   - `THRESHOLD_CHECK`（明确数值/周期/枚举规则）：基准分 `0.95`；
   - `MANDATORY_PRESENCE`（必备条款存在性检查）：基准分 `0.90`；
   - `SEMANTIC_RISK`（主观语义/商业合理性判断，如“重大不利影响”“合理努力”）：基准分上限 `0.75`，天然提醒人工对主观条款多留心。
3. **交叉复核一致性分 $S_{\text{consistency}}$（权重 30%）**：
   - 仅对 `NON_COMPLIANT`、`MISSING`、`HIGH` 风险项以及初评置信度较低项自动触发 **Verifier 二次独立复核**（使用反向批判 Prompt：“假设初审结论有误，请从上下文例外条款、补充说明中寻找反证”）。
   - 复核赞同初审结论：`0.95`；复核提出附条件保留意见：`0.65`；复核直接推翻初审结论：`0.30`（同时自动将结论转为 `UNCERTAIN`，并在审阅台并排展示正反两方推理供法务秒判）。
   - 对于已通过精确锚定校验的常规 `COMPLIANT` 项，为控制 API 成本与耗时，默认不触发二次复核，按检索匹配度赋予 `0.85` 基准分（后台支持开启“全量双检模式”）。
4. **结构化推理充分度 $S_{\text{llm\_rubric}}$（权重 15%）**：
   - 要求模型按照 4 档明确 Rubric（直接明文匹配 / 需一步逻辑推导 / 依赖跨段落上下文 / 存在歧义）输出证据清晰度等级，而非自由打分。

#### 3. 置信度分级展示策略
- **高置信（≥ 85%）**：绿色徽章，展示如 `高置信 93% · 阈值规则匹配 + 原文精准定位 + 二次复核一致`。
- **中置信（65% ~ 84%）**：琥珀色徽章，建议人工抽查确认。
- **低置信（< 65%）**：红色高亮徽章，在审阅台顶部提供“仅看高风险/低置信项”一键聚焦筛选，帮助审阅人把 80% 精力集中在真正需要人脑决策的 20% 条款上。

---

### 3.5 模块 E：双栏审阅台、Word 原生批注回写与反馈闭环

1. **Web 双栏联动审阅台**：
   - **左栏**：文档原貌渲染（PDF 采用 PDF.js 按 `page_num + bbox` 绘制高亮框；Word/PPTX 采用结构化 HTML 区块渲染并支持块级定位滚动），所有实体已本地还原为真实名称。
   - **右栏**：顶部展示合规概览仪表盘（合规项数 / 不合规项数 / 缺失条款数 / 存疑项数 / 风险分布），下方按筛选条件列出审查卡片，每张卡片展示：风险等级、结论状态、置信度及依据、关联规则/法条原文、修改建议。点击卡片，左栏平滑滚动并高亮对应原文。
   - **人工操作**：每条卡片支持「确认采纳」「修改结论/风险等级」「标记误报（可选填写原因并一键沉淀为该规则的例外案例）」。
2. **Word 原生批注回写（`.docx` Comments）**：
   - 针对上传的 `.docx` 合同，导出时直接基于原始 `.docx` 文件副本，通过 OpenXML 操作在 `word/document.xml` 对应 `xml_xpath` 段落精准插入 `<w:commentRangeStart>` 与 `<w:commentRangeEnd>`，并在 `word/comments.xml` 写入格式化批注（含风险等级、违背条款、修改建议、置信度）。
   - **优势**：100% 保留原合同字体、页眉页脚、编号和复杂表格样式，打开即见标准 Word 侧边批注，可直接发给业务或合作方流转修改。
   - 缺失条款（文档中无对应段落）则统一批注在文档标题或末尾汇总区。
3. **汇总报告导出**：支持一键导出排版美观的 **Word / PDF 合规审查报告**（含审查摘要统计表、高/中/低风险明细表、合规已核查项清单、原文对比与法条依据）。

---

## 4. 核心数据模型设计（PostgreSQL + pgvector）

采用单库方案（PostgreSQL 16 + `pgvector` + `pg_trgm`），在纯 CPU 环境下显著降低组件数量与内存占用：

```mermaid
erDiagram
    users ||--o{ audit_tasks : creates
    users ||--o{ kb_documents : uploads
    rule_sets ||--o{ compliance_rules : contains
    kb_documents ||--o{ kb_chunks : splits_into
    compliance_rules ||--o{ rule_feedback_examples : accumulates
    audit_tasks ||--o{ document_blocks : parses_into
    audit_tasks ||--|| desensitization_vaults : protects
    audit_tasks ||--o{ outbound_api_audit_logs : logs
    audit_tasks ||--o{ audit_findings : produces
    compliance_rules ||--o{ audit_findings : references

    users {
        uuid id PK
        string username
        string role "ADMIN | LEGAL | BUSINESS"
        string department
    }

    rule_sets {
        uuid id PK
        string name
        string doc_type "PURCHASE | SALES | NDA | PROPOSAL"
        string party_stance "PARTY_A | PARTY_B | NEUTRAL"
        string version
        boolean is_active
    }

    compliance_rules {
        uuid id PK
        uuid rule_set_id FK
        string rule_code
        string title
        string check_type "MANDATORY_PRESENCE | THRESHOLD_CHECK | SEMANTIC_RISK"
        string default_severity "HIGH | MEDIUM | LOW"
        text standard_desc
        text redline_desc
        jsonb source_chunk_ids
        string status "DRAFT | PUBLISHED"
    }

    kb_chunks {
        uuid id PK
        uuid kb_document_id FK
        text content
        vector embedding "1024-dim BGE ONNX"
        tsvector search_vector "BM25全文检索"
        jsonb metadata
    }

    audit_tasks {
        uuid id PK
        uuid user_id FK
        uuid rule_set_id FK
        string file_name
        string status "PARSING | AWAITING_CONFIRM | AUDITING | COMPLETED | FAILED"
        int progress_pct
        timestamp file_expires_at
    }

    desensitization_vaults {
        uuid id PK
        uuid task_id FK
        bytea encrypted_mapping "AES-256-GCM"
        timestamp confirmed_at
        uuid confirmed_by
        timestamp expires_at
    }

    outbound_api_audit_logs {
        uuid id PK
        uuid task_id FK
        string provider_model
        string stage "CHECKLIST | RAG_SCAN | VERIFIER"
        text sent_desensitized_payload
        int prompt_tokens
        int completion_tokens
        timestamp created_at
    }

    audit_findings {
        uuid id PK
        uuid task_id FK
        uuid rule_id FK
        uuid block_id FK
        string status "COMPLIANT | NON_COMPLIANT | MISSING | UNCERTAIN"
        string severity "HIGH | MEDIUM | LOW"
        float confidence_score
        jsonb confidence_breakdown
        text quoted_text
        text analysis
        text suggestion
        string human_review_status "PENDING | ACCEPTED | OVERRIDDEN | FALSE_POSITIVE"
    }
```

---

## 5. 技术栈选型与纯 CPU 服务器资源规划

### 5.1 推荐技术栈（全自研模块化、易于定制）

| 层级 | 推荐选型 | 选型理由 |
| :--- | :--- | :--- |
| **后端 API 与编排** | Python 3.11 + **FastAPI** + SQLAlchemy (Async) | Python AI/文档生态最成熟，原生支持 SSE 进度推送与异步高并发调用外部 LLM API |
| **异步任务队列** | **Celery + Redis** | 解析 OCR 与多轮大模型并发审查耗时 30s~3min，异步解耦 + 失败重试 + 并发限流 |
| **前端界面** | **React 18 + TypeScript + Vite + TailwindCSS + shadcn/ui** | 生态完善，适合打造双栏联动审阅台、PDF.js 高亮批注和脱敏词交互编辑器 |
| **数据库与向量检索** | **PostgreSQL 16 + pgvector** | 一库同时承担业务表、RBAC、出境审计日志、BM25 全文搜索和 HNSW 向量检索，省内存易备份 |
| **文档解析与 OCR** | `PyMuPDF` + `pdfplumber` + `python-docx` + `python-pptx` + **RapidOCR (ONNX)** | 全部纯 CPU 友好，表格还原能力稳健，支持 `.docx` 原生 XML 批注写入 |
| **本地脱敏与向量模型** | **Presidio / 自研正则 + ONNX 中文 NER + FastEmbed (`bge-small-zh-v1.5` 或 `bge-m3` INT8 ONNX) + `bge-reranker-base` ONNX** | 量化 ONNX 模型在纯 CPU 上单句推理毫秒级，内存占用极可控 |
| **外部 LLM 适配层** | 统一 **OpenAI SDK 兼容适配层**（支持 DeepSeek / 通义千问 Qwen 等） | 后台热配置主模型、Verifier 模型与轻量提取模型；强烈建议开通厂商企业版 Zero Data Retention（零数据留存）协议 |
| **容器部署** | **Docker Compose**（`nginx` + `backend` + `worker` + `postgres` + `redis`） | 单台 Linux/Windows 服务器一条命令启动与升级 |

### 5.2 纯 CPU 服务器资源预估（目标配置：8~16 核 / 16~32GB RAM）

- **常驻内存占用预估（约 6 ~ 9 GB）**：
  - PostgreSQL + pgvector：`~1.5 ~ 2.5 GB`
  - Redis + Nginx + FastAPI：`~0.8 GB`
  - Celery Worker（含常驻 ONNX Embedding + Reranker + NER + RapidOCR 内存池）：`~3.5 ~ 5.0 GB`
  - 剩余内存留给并发解析大文档和系统缓存，在 **16GB 内存机器上可稳定支持 2~3 个并发审查任务**，**32GB 内存可支持 5+ 并发**。
- **单份典型合同审查耗时预估（以 20 页 Word、30 条 Checklist 规则为例）**：
  - 文档解析 + 本地脱敏：`2 ~ 5 秒`（扫描件 PDF 约 `15 ~ 35 秒`）
  - Checklist + RAG 并发调用外部 API（并发度 5~8）：`20 ~ 45 秒`
  - 高风险/存疑项二次复核（Verifier）：`10 ~ 20 秒`
  - **总 AI 耗时约 40 ~ 90 秒**，前端通过 SSE 实时展示进度条（如“正在核查第 18/30 条规则：违约责任与赔偿上限...”）。

---

## 6. 分阶段 MVP 落地路线图

为避免战线拉长、尽快让公司法务与业务团队用起来并产生正向反馈，建议拆分为 **3 个清晰里程碑**：

### Phase 1：核心闭环 MVP（目标：跑通“上传 → 脱敏确认 → 双引擎审查 → 置信度报告”）
- 搭建 Docker Compose 基础架构（FastAPI + React + PostgreSQL/pgvector + Redis/Celery）。
- 实现 **Word (`.docx`) 与文本型 PDF** 本地解析、表格 Markdown 还原与 `DocumentBlock` 坐标留存。
- 实现**本地三层脱敏引擎 + Web 脱敏预览确认网关 + 加密还原**。
- 实现**知识库入库（本地 ONNX 向量化）+ 手动/Excel 导入 Checklist 规则集**。
- 实现 **Checklist + RAG 双引擎审查 + 多维置信度计算 + Verifier 二次复核**（接入统一 OpenAI 兼容 API 网关）。
- 实现 **Web 双栏联动审阅台 + 汇总报告（Word）与带原生批注的原合同（`.docx`）导出**。

### Phase 2：企业治理与全格式增强（目标：具备公司内推广与 IT 安全过审条件）
- 接入 **RapidOCR 扫描件 PDF 识别** 与 **PPTX 方案文档解析**。
- 上线 **AI 自动规则提炼工作台**（上传公司制度 PDF/Word 自动生成结构化 Checklist 草稿供法务发布）。
- 完善 **RBAC 权限隔离**（管理员/法务/业务员）、**出境脱敏文本审计日志查询** 与 **定时自动销毁原件/映射表任务**。
- 增加 PDF 汇总报告导出与多模型后台热切换配置界面。

### Phase 3：越用越准与生态集成（目标：沉淀组织合规资产）
- 上线**人工标误报 → 自动沉淀为规则例外案例（Few-shot）**的完整闭环与准确率统计看板。
- 支持**批量审查**（一次上传多份方案/合同队列处理）与**合同前后版本比对审查**（仅复审修订过的条款，极速二次审核）。
- 预留 OpenAPI / Webhook，便于后续对接公司 OA、飞书/钉钉审批流或合同管理系统。

---

## 7. 评审确认与启动编码前的最后确认点

请审阅上述架构设计方案。如果整体方向符合预期，点击确认或在回复中告诉我以下 **3 个小细节**（若无特殊要求，我也可以直接按默认值开干）：

1. **前端框架偏好**：默认使用 **React 18 + TypeScript**（如需换成 **Vue 3** 请告知）。
2. **首期内置演示数据**：我们可以在初始化仓库时内置一套**“标准采购合同 + 技术方案合规审查示例规则集与测试文档”**，方便你启动后零配置直接体验全流程——你是否需要？或者你有特定的高频业务品类（如软件外包、工程采购、招投标方案）希望优先作为默认模板？
3. **默认外部 API 厂商**：架构支持后台随时配置任何 OpenAI 兼容接口（DeepSeek / 通义千问等），开发联调时你手头目前有哪个厂商的 API Key（方便我提前写好默认配置模板）？
