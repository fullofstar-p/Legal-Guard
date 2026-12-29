import json
from pathlib import Path
from sqlalchemy.orm import Session

from app.config import settings
from app.auth import DEFAULT_ROLE_DEFS
from app.models import (
    ComplianceRule,
    CustomSensitiveTerm,
    Department,
    KBChunk,
    KBDocument,
    Role,
    RuleSet,
    User,
)
from app.security import hash_password
from app.services.docx_xml import write_simple_docx
from app.services.pptx_xml import write_simple_pptx
from app.services.retriever import compute_local_embedding


def _ensure_sample_docx_files():
    sample_dir = settings.data_path / "sample_docs"
    sample_dir.mkdir(parents=True, exist_ok=True)

    # Sample 1: Purchase Contract
    contract_path = sample_dir / "2026年度IT设备采购框架合同_样本.docx"
    if not contract_path.exists():
        write_simple_docx(
            contract_path,
            [
                ("title", "2026年度IT设备及服务器采购框架合同"),
                (
                    "p",
                    "甲方（采购方）：星辰智能科技有限公司\n"
                    "法定代表人：张明远    联系地址：北京市海淀区中关村软件园二期18号楼\n"
                    "统一社会信用代码：91110108MA01ABCD88    联系电话：13800138999",
                ),
                (
                    "p",
                    "乙方（供货方）：华云数据设备股份有限公司\n"
                    "法定代表人：李志强    联系地址：深圳市南山区科技园南区高新南七道12号\n"
                    "开户银行：招商银行深圳高新园支行    银行账号：7559123456789012345",
                ),
                ("h1", "第一条 采购标的与合同总金额"),
                (
                    "p",
                    "甲方向乙方采购天穹核心项目所需高性能计算服务器及配套网络设备，本合同含税总金额为人民币 2,680,000 元（大写：贰佰陆拾捌万元整），税率 13%。",
                ),
                (
                    "table",
                    [
                        ["设备名称", "规格型号", "数量", "含税小计（元）"],
                        ["GPU 推理服务器", "HY-G8000", "4 台", "2,200,000"],
                        ["万兆核心交换机", "HY-SW9500", "2 台", "480,000"],
                    ],
                ),
                ("h1", "第二条 付款方式与账期"),
                (
                    "p",
                    "设备到货安装调试完毕并经双方签署《最终验收合格单》，且甲方收到乙方开具的合法等额增值税专用发票后 45 个工作日内，甲方向乙方支付合同总金额的 90%；剩余 10% 作为质保金，于质保期届满无质量问题后 30 个工作日内无息支付。",
                ),
                ("h1", "第三条 验收标准与质保期"),
                (
                    "p",
                    "乙方承诺所供硬件设备均为原厂全新正品，自最终验收合格之日起提供 6 个月的免费原厂上门质保服务及 7×24 小时技术支持。",
                ),
                ("h1", "第四条 违约责任与赔偿"),
                (
                    "p",
                    "如甲方逾期支付合同款项，每逾期一日应按合同总金额的千分之三支付滞纳金，且甲方违约金最高可达合同总金额的 35%。若因甲方原因导致单方解约，甲方需承担全部直接及间接损失。",
                ),
                ("h1", "第五条 知识产权归属"),
                (
                    "p",
                    "乙方在履约过程中为甲方定制开发的运维脚本及接口适配程序，双方将视后续合作情况本着友好协商原则另行合理约定归属，在合理商业努力范围内保障甲方使用权。",
                ),
                ("h1", "第六条 转包与分包限制"),
                (
                    "p",
                    "未经甲方事先书面同意，乙方不得将本合同项下的全部或部分供货及维保义务转包或分包给任何第三方。",
                ),
                ("h1", "第七条 合同期限与续约"),
                (
                    "p",
                    "本框架合同有效期一年。若任意一方未在期满前 60 日书面通知终止，则本合同自动续约一年并沿用原定采购承诺。",
                ),
                ("h1", "第八条 争议解决"),
                (
                    "p",
                    "因履行本合同发生的一切争议，双方应友好协商解决；协商不成的，任何一方均有权向乙方所在地有管辖权的人民法院提起诉讼。",
                ),
            ],
        )

    # Sample 2: Technical Proposal
    proposal_path = sample_dir / "智慧园区数据平台技术方案_样本.docx"
    if not proposal_path.exists():
        write_simple_docx(
            proposal_path,
            [
                ("title", "星辰智慧园区数据中台建设技术方案（投标版）"),
                (
                    "p",
                    "投标单位：星辰智能科技有限公司    项目经理：陈思远    联系电话：13911223344\n"
                    "项目代号：天穹核心项目    预估建设预算：人民币 4,500,000 元",
                ),
                ("h1", "一、总体技术架构与开源组件选型"),
                (
                    "p",
                    "平台底层采用容器化微服务架构，核心数据同步引擎直接集成 AGPL-3.0 协议的开源同步组件并进行闭源二次封装后随商业安装包整体交付。",
                ),
                ("h1", "二、系统可用性与 SLA 服务承诺"),
                (
                    "p",
                    "本方案向客户郑重承诺：平台核心业务接口全年 7×24 小时不间断运行，系统可用性 SLA 达到 99.999%，若未达标按月服务费的 50% 进行违约扣减。",
                ),
                ("h1", "三、数据存储与安全合规设计"),
                (
                    "p",
                    "园区采集的人员通行与车辆轨迹数据均存储在国内合规云区域，严格满足国家网络安全等级保护三级（等保三级）及《数据安全法》要求，不涉及数据跨境传输。",
                ),
                ("h1", "四、交付里程碑与验收边界"),
                (
                    "p",
                    "项目分需求确认、系统部署、联调试运行三阶段交付，整体建设周期 4 个月，各方将在合理商业努力下共同推进终验。",
                ),
            ],
        )

    # Sample 3: PPTX Bidding Proposal Deck
    pptx_path = sample_dir / "智慧云底座招投标演示方案_样本.pptx"
    if not pptx_path.exists():
        write_simple_pptx(
            pptx_path,
            [
                (
                    "智慧云底座与政企数据中台投标演示方案",
                    [
                        "投标单位：星辰智能科技有限公司    方案负责人：赵启明    联系电话：13688889999",
                        "项目代号：天穹核心项目    方案报价总计：人民币 6,800,000 元",
                    ],
                    None,
                ),
                (
                    "核心架构与开源组件清单",
                    [
                        "数据采集网关计划直接集成 AGPL-3.0 协议组件进行闭源封装交付，大幅缩短研发工期。",
                        "全部政务敏感数据均存储于境内合规云机房，严格满足等保三级与《数据安全法》规范。",
                    ],
                    [
                        ["模块名称", "采用组件", "开源协议", "交付形态"],
                        ["实时同步网关", "SyncCore", "AGPL-3.0", "闭源商业安装包"],
                        ["分布式缓存", "Redis", "BSD-3", "标准容器镜像"],
                    ],
                ),
                (
                    "运维保障与 SLA 服务承诺",
                    [
                        "我方承诺核心业务集群全年 7×24 小时不间断运行，系统可用性 SLA 达到 99.995%，超出承诺即按月费双倍赔付。",
                        "验收方式将在合理商业努力下由双方另行友好确认。",
                    ],
                    None,
                ),
            ],
        )


def seed_initial_data(db: Session):
    """Idempotent seed for demo users, rule sets, rules, KB policy chunks, sensitive terms, and sample docs."""
    _ensure_sample_docx_files()

    # 0. System Roles & Default Enterprise Departments (idempotent)
    for rcode, rdef in DEFAULT_ROLE_DEFS.items():
        existing_role = db.query(Role).filter(Role.code == rcode).first()
        if not existing_role:
            db.add(
                Role(
                    code=rcode,
                    name=rdef["name"],
                    description=rdef["description"],
                    permissions_json=json.dumps(rdef["permissions"], ensure_ascii=False),
                    data_scope=rdef["data_scope"],
                    is_system=True,
                )
            )
    db.commit()

    default_departments = [
        ("INFOSEC", "信息安全与合规部", "周明哲", "负责系统安全治理、数据脱敏合规及大模型网关管控", 1),
        ("LEGAL", "法务合规部", "林清源", "负责企业合规规则库维护、重大合同终审及法务风控", 2),
        ("PROCUREMENT", "供应链采购部", "王嘉禾", "负责采购合同起草、供应商引入与履约管理", 3),
        ("TECH", "研发与架构部", "陈思远", "负责技术方案编写、开源合规与系统架构交付", 4),
    ]
    dept_by_name = {}
    for dcode, dname, dmgr, ddesc, dorder in default_departments:
        d = db.query(Department).filter(Department.name == dname).first()
        if not d:
            d = Department(
                code=dcode,
                name=dname,
                manager_name=dmgr,
                description=ddesc,
                sort_order=dorder,
                is_active=True,
            )
            db.add(d)
            db.flush()
        dept_by_name[dname] = d
    db.commit()

    # 1. Users (production-grade PBKDF2 password hashes + department link backfill)
    default_accounts = [
        ("admin", "周明哲（系统管理员）", "ADMIN", "信息安全与合规部", "Admin@123"),
        ("legal", "林清源（法务审核员）", "LEGAL", "法务合规部", "Legal@123"),
        ("business", "王嘉禾（采购经办人）", "BUSINESS", "供应链采购部", "Biz@123"),
    ]
    if db.query(User).count() == 0:
        for uname, dname, role, dept, raw_pwd in default_accounts:
            dept_obj = dept_by_name.get(dept)
            db.add(
                User(
                    username=uname,
                    display_name=dname,
                    role=role,
                    department=dept,
                    department_id=dept_obj.id if dept_obj else None,
                    password_hash=hash_password(raw_pwd),
                    is_active=True,
                    must_change_password=False,
                    token_version=1,
                )
            )
        db.commit()
    else:
        pwd_map = {u: p for u, _, _, _, p in default_accounts}
        changed = False
        for existing_user in db.query(User).all():
            if not existing_user.password_hash:
                fallback_pwd = pwd_map.get(existing_user.username, "LegalGuard@123")
                existing_user.password_hash = hash_password(fallback_pwd)
                existing_user.is_active = True
                existing_user.token_version = existing_user.token_version or 1
                changed = True
            if not existing_user.department_id and existing_user.department in dept_by_name:
                existing_user.department_id = dept_by_name[existing_user.department].id
                changed = True
        if changed:
            db.commit()

    # 2. Custom Sensitive Terms
    if db.query(CustomSensitiveTerm).count() == 0:
        db.add_all(
            [
                CustomSensitiveTerm(term="星辰智能科技有限公司", entity_type="ORG", is_whitelist=False),
                CustomSensitiveTerm(term="天穹核心项目", entity_type="CUSTOM", is_whitelist=False),
                CustomSensitiveTerm(term="等保三级", entity_type="CUSTOM", is_whitelist=True),
            ]
        )
        db.commit()

    # 3. Knowledge Base Policy Documents & Chunks
    policy_chunk_map = {}
    if db.query(KBDocument).count() == 0:
        kb1 = KBDocument(
            title="《公司采购合同合规审查管理办法（2026修订版）》",
            doc_type="PURCHASE",
            source_filename="公司采购合同合规审查管理办法_2026.docx",
            uploaded_by="林清源（法务审核员）",
        )
        kb2 = KBDocument(
            title="《技术方案与招投标对外承诺合规红线指引》",
            doc_type="PROPOSAL",
            source_filename="技术方案与招投标合规红线指引.pdf",
            uploaded_by="林清源（法务审核员）",
        )
        db.add_all([kb1, kb2])
        db.flush()

        kb1_sections = [
            ("第三章 第十一条 付款与账期管理", "我方作为采购甲方，付款账期原则上不低于30个工作日，且必须明确“收到乙方开具合法等额增值税专用发票且验收合格”为付款前置条件，严禁无条件预付全款。"),
            ("第三章 第十四条 违约金与赔偿上限", "合同约定我方违约金总额不得超过合同总金额的20%，且不得约定我方承担间接损失、可得利益损失或无限连带赔偿责任。"),
            ("第四章 第十八条 质量保证期标准", "IT硬件设备及软件采购项目，免费质保期原则上不得少于12个月（自最终验收合格之日起算），须明确故障响应SLA。"),
            ("第五章 第二十一条 数据安全与保密义务", "所有采购及外包合同必须包含独立的数据安全与商业秘密保密条款，明确保密期限不少于合同终止后2年及违约泄密赔偿责任。"),
            ("第五章 第二十三条 知识产权归属", "凡我方付费委托或定制开发的软件代码、文档及技术成果，知识产权应明确归我方独享，避免使用“另行协商”等模糊表述。"),
            ("第六章 第二十七条 转包分包与廉洁合规", "未经我方书面同意严禁转包分包；同时合同必须嵌入《反商业贿赂及阳光合作条款》，明确违规一票否决权。"),
            ("第六章 第三十条 争议管辖与续约红线", "争议解决优先约定我方（甲方）所在地人民法院诉讼管辖；严禁签署未经我方书面确认即“自动续约/自动顺延”的霸王条款。"),
        ]
        for idx, (sec, txt) in enumerate(kb1_sections):
            ch = KBChunk(
                kb_document_id=kb1.id,
                chunk_index=idx,
                section_title=sec,
                content=txt,
                embedding_json=json.dumps(compute_local_embedding(f"{sec} {txt}")),
            )
            db.add(ch)
            db.flush()
            policy_chunk_map[sec] = ch.id
        kb1.chunk_count = len(kb1_sections)

        kb2_sections = [
            ("第二条 开源软件许可证红线", "对外交付的商业闭源产品或客户定制技术方案中，严禁直接集成 GPL / AGPL 等强传染性开源协议组件，须采用 Apache-2.0 / MIT / BSD 等商业友好协议替代。"),
            ("第四条 SLA 系统可用性承诺上限", "非经CTO及法务双重特批，对外技术方案与标书中的系统可用性 SLA 承诺不得高于 99.95%，且须排除计划维护窗口与不可抗力。"),
            ("第六条 数据合规与等保要求", "涉及个人信息、园区轨迹或政企敏感数据的方案必须明确数据境内存储，并符合国家等保二级/三级及《数据安全法》要求。"),
            ("第八条 排他性与交付验收边界", "严禁在技术方案中承诺针对特定行业的排他性限制或无限期免费定制；交付验收标准须客观量化，避免“合理商业努力”等模糊验收措辞。"),
        ]
        for idx, (sec, txt) in enumerate(kb2_sections):
            ch = KBChunk(
                kb_document_id=kb2.id,
                chunk_index=idx,
                section_title=sec,
                content=txt,
                embedding_json=json.dumps(compute_local_embedding(f"{sec} {txt}")),
            )
            db.add(ch)
            db.flush()
            policy_chunk_map[sec] = ch.id
        kb2.chunk_count = len(kb2_sections)
        db.commit()

    # 4. Rule Sets & Structured Compliance Rules
    if db.query(RuleSet).count() == 0:
        rs_purchase = RuleSet(
            name="采购合同 · 我方甲方合规审查清单",
            description="适用于公司作为采购方（甲方）的硬件采购、软件采购及技术服务框架合同审查。",
            doc_type="PURCHASE",
            party_stance="PARTY_A",
            version="v2.1",
            is_active=True,
        )
        rs_proposal = RuleSet(
            name="技术与招投标方案 · 中立合规清单",
            description="适用于对外售前技术方案、投标文件及架构说明书的合规红线排查。",
            doc_type="PROPOSAL",
            party_stance="NEUTRAL",
            version="v1.0",
            is_active=True,
        )
        db.add_all([rs_purchase, rs_proposal])
        db.flush()

        purchase_rules = [
            (
                "PUR-001", "付款账期与发票前置条件", "商务与财务", "THRESHOLD_CHECK", "HIGH",
                "付款账期不低于30个工作日，且须以收到乙方合法等额增值税专用发票及验收合格为前置条件。",
                "账期短于30日，或缺少“先开具等额增值税发票后付款”的前置条件。",
                ["付款", "账期", "发票", "工作日", "支付"],
                {"metric": "min_days", "min_value": 30, "require_invoice": True},
                "第三章 第十一条 付款与账期管理",
            ),
            (
                "PUR-002", "免费质保期限标准", "交付与验收", "THRESHOLD_CHECK", "MEDIUM",
                "硬件设备及软件采购的免费原厂质保期不得少于12个月（自最终验收合格之日起算）。",
                "质保期低于12个月，或起算时间未明确为验收合格之日。",
                ["质保", "质保期", "维保", "验收合格"],
                {"metric": "min_months", "min_value": 12},
                "第四章 第十八条 质量保证期标准",
            ),
            (
                "PUR-004", "违约金上限红线", "违约责任", "THRESHOLD_CHECK", "HIGH",
                "我方（甲方）违约金总额上限不得超过合同总金额的20%，且应以实际违约部分为计算基数。",
                "约定甲方违约金比例超过20%，或存在显失公平的单边高额违约金。",
                ["违约金", "违约责任", "滞纳金", "逾期"],
                {"metric": "max_percent", "max_value": 20},
                "第三章 第十四条 违约金与赔偿上限",
            ),
            (
                "PUR-006", "知识产权归属清晰度", "知识产权", "SEMANTIC_RISK", "MEDIUM",
                "我方付费定制开发的成果知识产权应明确归甲方所有，或明确约定永久免费不可撤销使用权。",
                "约定定制成果归乙方独享，或采用“另行协商”“合理商业努力”等模糊权属条款。",
                ["知识产权", "定制开发", "归属", "著作权", "专利"],
                {"redline_phrases": ["归乙方所有", "归乙方独享"], "ambiguous_phrases": ["另行合理约定", "友好协商原则", "合理商业努力"]},
                "第五章 第二十三条 知识产权归属",
            ),
            (
                "PUR-008", "转包与分包禁止限制", "履约管控", "MANDATORY_PRESENCE", "MEDIUM",
                "合同必须约定未经甲方事先书面同意，乙方不得将合同义务转包或分包给第三方。",
                "未限制转包/分包，或允许乙方自由委托第三方履约。",
                ["转包", "分包", "第三方"],
                {"required_any": ["转包", "分包"], "forbidden_phrases": ["可自行分包", "无需甲方同意"]},
                "第六章 第二十七条 转包分包与廉洁合规",
            ),
            (
                "PUR-010", "争议解决管辖地立场", "法律与管辖", "THRESHOLD_CHECK", "HIGH",
                "争议解决应优先约定由甲方（我方）所在地有管辖权的人民法院诉讼管辖。",
                "约定由乙方所在地法院管辖，增加我方异地诉讼维权成本。",
                ["争议解决", "管辖", "人民法院", "仲裁"],
                {"metric": "jurisdiction", "forbidden_phrases": ["乙方所在地", "供货方所在地"]},
                "第六章 第三十条 争议管辖与续约红线",
            ),
            (
                "PUR-012", "数据安全与保密义务", "信息安全", "MANDATORY_PRESENCE", "HIGH",
                "合同必须包含独立的数据安全与商业秘密保密条款，明确保密范围、不少于2年保密期及泄密赔偿责任。",
                "全文缺失保密条款或数据安全保护义务约定。",
                ["保密", "商业秘密", "数据安全", "泄密"],
                {"required_any": ["保密", "商业秘密", "数据安全"]},
                "第五章 第二十一条 数据安全与保密义务",
            ),
            (
                "PUR-015", "反商业贿赂与阳光合作条款", "廉洁合规", "MANDATORY_PRESENCE", "HIGH",
                "采购合同必须包含反商业贿赂及廉洁合规条款，明确发现商业贿赂行为我方有权单方解约并拉黑。",
                "全文缺失反商业贿赂、廉洁承诺或阳光合作相关条款。",
                ["反商业贿赂", "廉洁", "贿赂", "阳光合作"],
                {"required_any": ["反商业贿赂", "廉洁", "商业贿赂", "阳光合作"]},
                "第六章 第二十七条 转包分包与廉洁合规",
            ),
        ]

        for code, title, cat, ctype, sev, std, red, kws, tcfg, sec_key in purchase_rules:
            cid = policy_chunk_map.get(sec_key)
            db.add(
                ComplianceRule(
                    rule_set_id=rs_purchase.id,
                    rule_code=code,
                    title=title,
                    category=cat,
                    check_type=ctype,
                    default_severity=sev,
                    standard_desc=std,
                    redline_desc=red,
                    keywords_json=json.dumps(kws, ensure_ascii=False),
                    threshold_config_json=json.dumps(tcfg, ensure_ascii=False),
                    source_chunk_ids_json=json.dumps([cid] if cid else []),
                    status="PUBLISHED",
                )
            )

        proposal_rules = [
            (
                "PRO-001", "开源组件强传染协议红线", "开源与知识产权", "SEMANTIC_RISK", "HIGH",
                "商业闭源交付方案须采用 Apache-2.0/MIT/BSD 等友好协议组件，严禁直接集成 GPL/AGPL 强传染组件。",
                "方案中引入 GPL / AGPL 开源组件并进行闭源商业交付，面临代码被迫开源及侵权诉讼风险。",
                ["开源", "GPL", "AGPL", "许可证", "协议"],
                {"redline_phrases": ["AGPL", "GPL-3.0", "GPLv3", "GPL"], "ambiguous_phrases": ["开源组件自行评估"]},
                "第二条 开源软件许可证红线",
            ),
            (
                "PRO-002", "SLA 可用性对外承诺上限", "运维与SLA", "THRESHOLD_CHECK", "HIGH",
                "技术方案中系统可用性 SLA 承诺原则上不得超过 99.95%，且需排除计划维护窗口。",
                "承诺 99.99% 或 99.999% 等超出架构承载极限的 SLA 指标并附带高额扣款。",
                ["SLA", "可用性", "99.9", "不间断"],
                {"metric": "max_sla", "max_value": 99.95},
                "第四条 SLA 系统可用性承诺上限",
            ),
            (
                "PRO-003", "数据境内存储与等保合规", "数据安全", "MANDATORY_PRESENCE", "HIGH",
                "涉及敏感业务数据的方案须明确数据境内存储，满足国家等保要求及《数据安全法》规范。",
                "未说明数据存储合规性及等级保护措施，或存在未审批跨境传输。",
                ["等保", "数据安全法", "境内存储", "跨境"],
                {"required_any": ["等保", "数据安全法", "境内存储"], "forbidden_phrases": ["境外服务器存储", "跨境传输至海外"]},
                "第六条 数据合规与等保要求",
            ),
            (
                "PRO-004", "交付验收边界清晰度", "交付管理", "SEMANTIC_RISK", "MEDIUM",
                "方案中的交付物与终验标准须客观量化，避免模糊验收承诺导致项目久拖不决。",
                "验收条件模糊（如“合理商业努力”“甲方完全满意为准”），导致回款受阻。",
                ["验收", "里程碑", "交付", "终验"],
                {"redline_phrases": ["无限期免费定制", "直至甲方完全满意"], "ambiguous_phrases": ["合理商业努力", "另行友好确认"]},
                "第八条 排他性与交付验收边界",
            ),
            (
                "PRO-005", "数据备份与灾备恢复方案", "业务连续性", "MANDATORY_PRESENCE", "MEDIUM",
                "关键生产系统技术方案应包含明确的数据备份策略及 RPO/RTO 灾备恢复指标。",
                "全文未提供数据备份或容灾恢复设计方案。",
                ["备份", "容灾", "灾备", "RPO", "RTO"],
                {"required_any": ["备份", "容灾", "灾备", "RPO", "RTO"]},
                "第六条 数据合规与等保要求",
            ),
        ]

        for code, title, cat, ctype, sev, std, red, kws, tcfg, sec_key in proposal_rules:
            cid = policy_chunk_map.get(sec_key)
            db.add(
                ComplianceRule(
                    rule_set_id=rs_proposal.id,
                    rule_code=code,
                    title=title,
                    category=cat,
                    check_type=ctype,
                    default_severity=sev,
                    standard_desc=std,
                    redline_desc=red,
                    keywords_json=json.dumps(kws, ensure_ascii=False),
                    threshold_config_json=json.dumps(tcfg, ensure_ascii=False),
                    source_chunk_ids_json=json.dumps([cid] if cid else []),
                    status="PUBLISHED",
                )
            )

        db.commit()
