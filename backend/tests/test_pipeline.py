import os
import tempfile
import zipfile
from pathlib import Path

# Isolate automated tests from the user's local dev SQLite DB and API keys
_TEST_DIR = Path(tempfile.mkdtemp(prefix="legalguard_test_"))
os.environ["DATABASE_URL"] = f"sqlite:///{(_TEST_DIR / 'test.db').as_posix()}"
os.environ["DATA_DIR"] = str(_TEST_DIR / "data")
os.environ["LLM_API_KEY"] = ""

from fastapi.testclient import TestClient

from app.main import app
from app.services.confidence import compute_confidence
from app.services.desensitizer import detect_and_mask_blocks, restore_text
from app.services.doc_legacy import write_simple_doc_ole2
from app.services.docx_xml import write_simple_docx
from app.services.parser import parse_document
from app.services.pptx_xml import write_simple_pptx
from app.services.xlsx_xml import write_simple_xlsx


def _upload_test_fixture(
    client: TestClient,
    headers: dict,
    kind: str,
    amount_strategy: str = "RANGE",
) -> str:
    """Builds an isolated test contract/proposal fixture in _TEST_DIR and uploads via /api/tasks/upload."""
    sets = client.get("/api/kb/rule-sets", headers=headers).json()
    if kind == "purchase_contract":
        rs = next((s for s in sets if s["doc_type"] == "PURCHASE"), sets[0])
        fp = _TEST_DIR / "fixture_purchase_contract.docx"
        if not fp.exists():
            write_simple_docx(
                fp,
                [
                    ("title", "2026年度IT设备及服务器采购框架合同"),
                    ("p", "甲方（采购方）：星辰智能科技有限公司\n法定代表人：张明远    统一社会信用代码：91110108MA01ABCD88    联系电话：13800138999"),
                    ("p", "乙方（供货方）：华云数据设备股份有限公司\n法定代表人：李志强    银行账号：7559123456789012345"),
                    ("h1", "第一条 采购标的与合同总金额"),
                    ("p", "甲方向乙方采购天穹核心项目所需服务器，含税总金额人民币 2,680,000 元。"),
                    ("table", [["设备名称", "规格型号", "数量", "含税小计（元）"], ["GPU 推理服务器", "HY-G8000", "4 台", "2,200,000"]]),
                    ("h1", "第二条 付款方式与账期"),
                    ("p", "设备验收合格且甲方收到乙方开具合法等额增值税专用发票后 45 个工作日内支付合同款项。"),
                    ("h1", "第三条 验收标准与质保期"),
                    ("p", "乙方自最终验收合格之日起提供 6 个月的免费原厂质保服务。"),
                    ("h1", "第四条 违约责任与赔偿"),
                    ("p", "甲方违约金最高可达合同总金额的 35%，且甲方需承担全部直接及间接损失。"),
                    ("h1", "第五条 知识产权归属"),
                    ("p", "定制开发成果由双方本着友好协商原则另行合理约定归属。"),
                    ("h1", "第六条 转包与分包限制"),
                    ("p", "未经甲方事先书面同意，乙方不得将合同义务转包或分包给任何第三方。"),
                    ("h1", "第七条 合同期限与续约"),
                    ("p", "若未提前 60 日书面通知终止，则本合同自动续约一年。"),
                    ("h1", "第八条 争议解决"),
                    ("p", "协商不成的，向乙方所在地有管辖权的人民法院提起诉讼。"),
                ],
            )
        fname = "2026年度IT设备采购框架合同_测试.docx"
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    elif kind == "tech_proposal":
        rs = next((s for s in sets if s["doc_type"] == "PROPOSAL"), sets[0])
        fp = _TEST_DIR / "fixture_tech_proposal.docx"
        if not fp.exists():
            write_simple_docx(
                fp,
                [
                    ("title", "星辰智慧园区数据中台建设技术方案"),
                    ("p", "投标单位：星辰智能科技有限公司    项目经理：陈思远    联系电话：13911223344    预算：4,500,000 元"),
                    ("h1", "一、总体技术架构与开源组件选型"),
                    ("p", "核心引擎直接集成 AGPL-3.0 协议的开源组件并进行闭源二次封装交付。"),
                    ("h1", "二、系统可用性与 SLA 服务承诺"),
                    ("p", "本方案承诺系统可用性 SLA 达到 99.999%。"),
                    ("h1", "三、数据存储与安全合规设计"),
                    ("p", "敏感数据均境内存储，严格满足等保三级及《数据安全法》要求。"),
                    ("h1", "四、交付里程碑与验收边界"),
                    ("p", "各方将在合理商业努力下共同推进终验。"),
                ],
            )
        fname = "智慧园区数据平台技术方案_测试.docx"
        mime = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    else:
        rs = next((s for s in sets if s["doc_type"] == "PROPOSAL"), sets[0])
        fp = _TEST_DIR / "fixture_bidding_pptx.pptx"
        if not fp.exists():
            write_simple_pptx(
                fp,
                [
                    ("智慧云底座投标演示方案", ["投标单位：星辰智能科技有限公司    负责人：赵启明    电话：13688889999"], None),
                    (
                        "核心架构与开源组件清单",
                        ["直接集成 AGPL-3.0 协议组件闭源交付。", "数据境内存储满足等保三级与《数据安全法》。"],
                        [["模块", "开源协议"], ["实时同步网关", "AGPL-3.0"]],
                    ),
                    ("运维保障与 SLA", ["承诺系统可用性 SLA 达到 99.995%，验收另行友好确认。"], None),
                ],
            )
        fname = "智慧云底座招投标演示方案_样本.pptx"
        mime = "application/vnd.openxmlformats-officedocument.presentationml.presentation"

    res = client.post(
        "/api/tasks/upload",
        headers=headers,
        data={"rule_set_id": rs["id"], "amount_strategy": amount_strategy},
        files={"file": (fname, fp.read_bytes(), mime)},
    )
    assert res.status_code == 200, f"Upload failed: {res.text}"
    return res.json()["task_id"]


def _auth_headers(client: TestClient, username: str = "admin", password: str = "Admin@123") -> dict:
    resp = client.post("/api/auth/login", json={"username": username, "password": password})
    assert resp.status_code == 200, f"Login failed for {username}: {resp.text}"
    token = resp.json()["access_token"]
    # Clear cookies on the shared TestClient so explicit Authorization headers dictate caller identity
    client.cookies.clear()
    return {"Authorization": f"Bearer {token}"}


def test_desensitization_preserves_thresholds_and_restores():
    texts = [
        "甲方：星辰智能科技有限公司，法定代表人：张明远，银行账号：7559123456789012345。",
        "合同总金额为人民币 2,680,000 元，违约金最高 35%，付款账期 45 个工作日。",
    ]
    masked, entities, mapping = detect_and_mask_blocks(
        texts,
        amount_strategy="RANGE",
        custom_terms=[("星辰智能科技有限公司", "ORG")],
    )
    joined = "\n".join(masked)
    assert "星辰智能科技有限公司" not in joined
    assert "张明远" not in joined
    assert "7559123456789012345" not in joined
    assert "2,680,000" not in joined
    # Thresholds must stay intact for compliance analysis!
    assert "35%" in joined
    assert "45 个工作日" in joined
    assert "约100万-500万区间" in joined

    # Exact reversible restoration
    assert restore_text(masked[0], mapping) == texts[0]
    assert restore_text(masked[1], mapping) == texts[1]


def test_confidence_anti_hallucination_breaker():
    blocks = [("b1", "乙方承诺提供6个月免费质保服务。")]
    # Fabricated quote must trigger circuit breaker (<= 0.45, UNCERTAIN, and block_id=None)
    score, level, adj_status, bad_bid, bd = compute_confidence(
        status="NON_COMPLIANT",
        check_type="THRESHOLD_CHECK",
        quoted_text="这是一句大模型完全凭空捏造的不存在的合同条款",
        candidate_blocks=blocks,
        verifier_verdict="AGREED",
        llm_rubric="EXACT_TEXT_MATCH",
    )
    assert bd["hallucination_breaker_triggered"] is True
    assert score <= 0.45
    assert level == "LOW"
    assert adj_status == "UNCERTAIN"
    assert bad_bid is None

    # Short unrelated earlier block must NOT steal the anchor via reverse substring match
    noisy_blocks = [
        ("b_short", "甲方"),
        ("b_real", "如甲方逾期支付合同款项，甲方违约金最高可达合同总金额的35%。"),
    ]
    score_n, _, _, bid_n, _ = compute_confidence(
        status="NON_COMPLIANT",
        check_type="THRESHOLD_CHECK",
        quoted_text="如甲方逾期支付合同款项，甲方违约金最高可达合同总金额的 35%。",
        candidate_blocks=noisy_blocks,
        verifier_verdict="AGREED",
        llm_rubric="EXACT_TEXT_MATCH",
    )
    assert bid_n == "b_real"
    assert score_n >= 0.90

    # Real anchored quote should get high confidence
    score2, level2, adj_status2, bid2, bd2 = compute_confidence(
        status="NON_COMPLIANT",
        check_type="THRESHOLD_CHECK",
        quoted_text="乙方承诺提供6个月免费质保服务。",
        candidate_blocks=blocks,
        verifier_verdict="AGREED",
        llm_rubric="EXACT_TEXT_MATCH",
    )
    assert bd2["hallucination_breaker_triggered"] is False
    assert score2 >= 0.90
    assert level2 == "HIGH"
    assert adj_status2 == "NON_COMPLIANT"
    assert bid2 == "b1"


def test_end_to_end_sample_contract_audit_and_native_docx_comments():
    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")

        # 1. Dashboard & Rule Sets
        dash = client.get("/api/tasks/dashboard", headers=h_legal)
        assert dash.status_code == 200
        assert dash.json()["kpi"]["published_rules"] >= 10

        # 2. Create task by uploading a real .docx contract
        task_id = _upload_test_fixture(client, h_legal, "purchase_contract", "RANGE")

        # 3. Inspect desensitization preview & export desensitized .docx / .txt BEFORE audit
        des_res = client.get(f"/api/tasks/{task_id}/desensitization", headers=h_legal)
        assert des_res.status_code == 200
        des_data = des_res.json()
        assert len(des_data["entities"]) >= 4
        assert len(des_data["blocks"]) >= 8

        des_docx_res = client.get(f"/api/tasks/{task_id}/export/desensitized-docx", headers=h_legal)
        assert des_docx_res.status_code == 200
        tmp_des = _TEST_DIR / "_test_verify_desensitized.docx"
        tmp_des.write_bytes(des_docx_res.content)
        with zipfile.ZipFile(tmp_des, "r") as zf:
            des_xml = zf.read("word/document.xml").decode("utf-8")
            # Sensitive entities must be completely masked, while thresholds stay intact!
            assert "星辰智能科技有限公司" not in des_xml
            assert "张明远" not in des_xml
            assert "7559123456789012345" not in des_xml
            assert "35%" in des_xml
            assert "45 个工作日" in des_xml
            assert "某公司" in des_xml
            assert "张某" in des_xml
            assert "138****8999" in des_xml

        des_txt_res = client.get(f"/api/tasks/{task_id}/export/desensitized-txt", headers=h_legal)
        assert des_txt_res.status_code == 200
        des_txt = des_txt_res.content.decode("utf-8")
        assert "星辰智能科技有限公司" not in des_txt
        assert "张明远" not in des_txt
        assert "35%" in des_txt

        # 4. Confirm & run dual-engine audit (TestClient executes BackgroundTasks synchronously!)
        conf_res = client.post(f"/api/tasks/{task_id}/confirm-and-audit", headers=h_legal)
        assert conf_res.status_code == 200

        # 5. Inspect Review Workspace
        rev_res = client.get(f"/api/tasks/{task_id}/review", headers=h_legal)
        assert rev_res.status_code == 200
        rev = rev_res.json()
        assert rev["task"]["status"] == "COMPLETED"
        # Should detect non-compliant (35% penalty, 6m warranty, jurisdiction, RAG trap),
        # missing (confidentiality, anti-bribery), uncertain (IP ambiguous), and compliant (payment, subcontract)
        assert rev["counts"]["non_compliant"] >= 3
        assert rev["counts"]["missing"] >= 2
        assert rev["counts"]["uncertain"] >= 1
        assert rev["counts"]["compliant"] >= 2

        # Verify local restoration of real company names
        all_block_text = "\n".join(b["text"] for b in rev["blocks"])
        assert "星辰智能科技有限公司" in all_block_text

        # 6. Mark one finding as FALSE_POSITIVE & save exception, then verify Undo (PENDING) cleanly withdraws it
        first_finding = rev["findings"][0]
        first_finding_id = first_finding["id"]
        orig_status = first_finding["status"]
        patch_res = client.patch(
            f"/api/tasks/{task_id}/findings/{first_finding_id}",
            headers=h_legal,
            json={
                "human_review_status": "FALSE_POSITIVE",
                "human_notes": "测试特批例外",
                "save_as_exception": True,
            },
        )
        assert patch_res.status_code == 200
        assert patch_res.json()["saved_exception"] is True

        undo_fp = client.patch(
            f"/api/tasks/{task_id}/findings/{first_finding_id}",
            headers=h_legal,
            json={"human_review_status": "PENDING"},
        )
        assert undo_fp.status_code == 200
        assert undo_fp.json()["removed_exception"] is True

        # Override to COMPLIANT then Undo -> restores original AI status
        ov_res = client.patch(
            f"/api/tasks/{task_id}/findings/{first_finding_id}",
            headers=h_legal,
            json={
                "human_review_status": "OVERRIDDEN",
                "human_override_status": "COMPLIANT",
                "human_notes": "人工改判测试",
            },
        )
        assert ov_res.status_code == 200
        rev_ov = client.get(f"/api/tasks/{task_id}/review", headers=h_legal).json()
        f_ov = next(x for x in rev_ov["findings"] if x["id"] == first_finding_id)
        assert f_ov["effective_status"] == "COMPLIANT"

        undo_ov = client.patch(
            f"/api/tasks/{task_id}/findings/{first_finding_id}",
            headers=h_legal,
            json={"human_review_status": "PENDING"},
        )
        assert undo_ov.status_code == 200
        rev_restored = client.get(f"/api/tasks/{task_id}/review", headers=h_legal).json()
        f_restored = next(x for x in rev_restored["findings"] if x["id"] == first_finding_id)
        assert f_restored["human_review_status"] == "PENDING"
        assert f_restored["effective_status"] == orig_status

        # 7. Export native annotated .docx and verify OpenXML comments exist!
        ann_res = client.get(f"/api/tasks/{task_id}/export/annotated-docx", headers=h_legal)
        assert ann_res.status_code == 200
        tmp_docx = Path("data/exports/_test_verify_annotated.docx")
        tmp_docx.parent.mkdir(parents=True, exist_ok=True)
        tmp_docx.write_bytes(ann_res.content)
        with zipfile.ZipFile(tmp_docx, "r") as zf:
            names = zf.namelist()
            assert "word/comments.xml" in names
            doc_xml = zf.read("word/document.xml").decode("utf-8")
            assert "commentRangeStart" in doc_xml
            comments_xml = zf.read("word/comments.xml").decode("utf-8")
            assert "法智合规 AI" in comments_xml
        tmp_docx.unlink(missing_ok=True)

        # 8. Export summary report .docx and verify XML contents
        rep_res = client.get(f"/api/tasks/{task_id}/export/report-docx", headers=h_legal)
        assert rep_res.status_code == 200
        tmp_rep = Path("data/exports/_test_verify_report.docx")
        tmp_rep.write_bytes(rep_res.content)
        with zipfile.ZipFile(tmp_rep, "r") as zf:
            rep_xml = zf.read("word/document.xml").decode("utf-8")
            assert "合规审查报告" in rep_xml
            assert "审查结论概览" in rep_xml
        tmp_rep.unlink(missing_ok=True)

        # 9. Verify outbound audit log recorded (paginated)
        logs_res = client.get("/api/governance/outbound-logs?page=1&page_size=5", headers=h_legal)
        assert logs_res.status_code == 200
        logs_body = logs_res.json()
        assert logs_body["total"] >= 1
        assert len(logs_body["items"]) >= 1


def test_tech_proposal_sample_audit():
    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        task_id = _upload_test_fixture(client, h_legal, "tech_proposal", "RANGE")

        conf_res = client.post(f"/api/tasks/{task_id}/confirm-and-audit", headers=h_legal)
        assert conf_res.status_code == 200

        rev_res = client.get(f"/api/tasks/{task_id}/review", headers=h_legal)
        assert rev_res.status_code == 200
        rev = rev_res.json()
        assert rev["task"]["status"] == "COMPLETED"
        # AGPL-3.0 + 99.999% SLA -> non-compliant; missing backup/DR -> missing; ambiguous acceptance -> uncertain; MLPS3 -> compliant
        assert rev["counts"]["non_compliant"] >= 2
        assert rev["counts"]["missing"] >= 1
        assert rev["counts"]["uncertain"] >= 1
        assert rev["counts"]["compliant"] >= 1


def test_kb_chunk_detail_and_revectorize():
    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        docs_res = client.get("/api/kb/documents?page=1&page_size=5", headers=h_legal)
        assert docs_res.status_code == 200
        docs_body = docs_res.json()
        assert docs_body["total"] >= 1
        docs = docs_body["items"]
        first_chunk_id = docs[0]["chunks"][0]["id"]

        detail_res = client.get(f"/api/kb/chunks/{first_chunk_id}", headers=h_legal)
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["embedding_dim"] == 128
        assert detail["char_count"] > 10
        assert len(detail["top_tokens"]) >= 1
        assert detail["total_chunks"] >= 1

        # Verify task list pagination
        tasks_res = client.get("/api/tasks?page=1&page_size=5", headers=h_legal)
        assert tasks_res.status_code == 200
        tasks_body = tasks_res.json()
        assert "items" in tasks_body and "total" in tasks_body and "total_pages" in tasks_body


def test_p0_policy_rule_extraction_batch_publish_and_re_audit():
    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        # 1. Create a fresh rule set and extract rules from seeded policy doc
        rs_res = client.post(
            "/api/kb/rule-sets",
            headers=h_legal,
            json={
                "name": "AI提炼测试规则集",
                "description": "验证从制度文档自动提炼草稿与批量发布",
                "doc_type": "PURCHASE",
                "party_stance": "PARTY_A",
                "version": "v1.0",
            },
        )
        assert rs_res.status_code == 200
        new_rs_id = rs_res.json()["id"]

        docs = client.get("/api/kb/documents?page=1&page_size=5", headers=h_legal).json()["items"]
        assert len(docs) >= 1
        doc_id = docs[0]["id"]

        ext_res = client.post(
            f"/api/kb/documents/{doc_id}/extract-rules",
            headers=h_legal,
            json={"rule_set_id": new_rs_id, "max_rules": 10},
        )
        assert ext_res.status_code == 200
        ext_data = ext_res.json()
        assert ext_data["extracted_count"] >= 3
        assert all(r["status"] == "DRAFT" for r in ext_data["rules"])

        # 2. Batch publish all extracted drafts
        pub_res = client.post(
            f"/api/kb/rule-sets/{new_rs_id}/rules/batch-publish",
            headers=h_legal,
            json={},
        )
        assert pub_res.status_code == 200
        assert pub_res.json()["published_count"] == ext_data["extracted_count"]

        # 2b. Verify RuleSet update & delete APIs
        upd_rs = client.put(
            f"/api/kb/rule-sets/{new_rs_id}",
            headers=h_legal,
            json={"name": "AI提炼测试规则集（已改名）", "version": "v1.1", "is_active": False},
        )
        assert upd_rs.status_code == 200
        assert upd_rs.json()["name"] == "AI提炼测试规则集（已改名）"
        assert upd_rs.json()["is_active"] is False

        del_rs_tmp = client.post(
            "/api/kb/rule-sets",
            headers=h_legal,
            json={"name": "待删除临时清单", "doc_type": "PURCHASE", "party_stance": "PARTY_A"},
        ).json()["id"]
        assert client.delete(f"/api/kb/rule-sets/{del_rs_tmp}", headers=h_legal).status_code == 200

        # 2c. Verify DocumentType CRUD (create, list, update with code sync, delete guard & clean delete)
        dt_list = client.get("/api/kb/doc-types", headers=h_legal)
        assert dt_list.status_code == 200
        assert len(dt_list.json()) >= 5

        dt_created = client.post(
            "/api/kb/doc-types",
            headers=h_legal,
            json={"code": "LEASE", "name": "房屋租赁合同", "description": "办公场地租赁", "sort_order": 9},
        )
        assert dt_created.status_code == 200
        dt_id = dt_created.json()["id"]

        lease_rs_id = client.post(
            "/api/kb/rule-sets",
            headers=h_legal,
            json={"name": "租赁合规清单", "doc_type": "LEASE", "party_stance": "PARTY_A"},
        ).json()["id"]

        # Update doc type code -> cascades to linked RuleSet
        dt_upd = client.put(
            f"/api/kb/doc-types/{dt_id}",
            headers=h_legal,
            json={"code": "OFFICE_LEASE", "name": "办公租赁合同"},
        )
        assert dt_upd.status_code == 200
        assert dt_upd.json()["code"] == "OFFICE_LEASE"
        sets_after = client.get("/api/kb/rule-sets", headers=h_legal).json()
        assert any(s["id"] == lease_rs_id and s["doc_type"] == "OFFICE_LEASE" for s in sets_after)

        # Delete blocked while referenced by RuleSet -> succeeds after RuleSet deleted
        assert client.delete(f"/api/kb/doc-types/{dt_id}", headers=h_legal).status_code == 400
        assert client.delete(f"/api/kb/rule-sets/{lease_rs_id}", headers=h_legal).status_code == 200
        assert client.delete(f"/api/kb/doc-types/{dt_id}", headers=h_legal).status_code == 200

        # 3. Verify re-audit endpoint works cleanly on an existing approved task
        tasks = client.get("/api/tasks?page=1&page_size=5", headers=h_legal).json()["items"]
        completed_task = next((t for t in tasks if t["status"] == "COMPLETED"), None)
        assert completed_task is not None
        re_res = client.post(f"/api/tasks/{completed_task['id']}/re-audit", headers=h_legal)
        assert re_res.status_code == 200
        rev_after = client.get(f"/api/tasks/{completed_task['id']}/review", headers=h_legal)
        assert rev_after.status_code == 200
        assert rev_after.json()["task"]["status"] == "COMPLETED"

        # 4. Verify batch delete endpoints (rules, sensitive terms, tasks)
        rule_ids = [r["id"] for r in ext_data["rules"][:2]]
        bd_rules = client.post("/api/kb/rules/batch-delete", headers=h_legal, json={"ids": rule_ids})
        assert bd_rules.status_code == 200
        assert bd_rules.json()["deleted_count"] == len(rule_ids)

        t1 = client.post(
            "/api/governance/sensitive-terms",
            headers=h_legal,
            json={"term": "批量测试词A", "entity_type": "CUSTOM", "is_whitelist": False},
        ).json()["id"]
        t2 = client.post(
            "/api/governance/sensitive-terms",
            headers=h_legal,
            json={"term": "批量测试词B", "entity_type": "CUSTOM", "is_whitelist": False},
        ).json()["id"]
        bd_terms = client.post(
            "/api/governance/sensitive-terms/batch-delete",
            headers=h_legal,
            json={"ids": [t1, t2]},
        )
        assert bd_terms.status_code == 200
        assert bd_terms.json()["deleted_count"] == 2

        bd_tasks = client.post(
            "/api/tasks/batch-delete",
            headers=h_legal,
            json={"ids": [completed_task["id"]]},
        )
        assert bd_tasks.status_code == 200
        assert bd_tasks.json()["deleted_count"] == 1


def test_phase2_pptx_exports_csv_import_and_rbac_governance():
    with TestClient(app) as client:
        h_admin = _auth_headers(client, "admin", "Admin@123")
        h_legal = _auth_headers(client, "legal", "Legal@123")

        # 1. End-to-end PPTX slide deck audit
        task_id = _upload_test_fixture(client, h_legal, "bidding_pptx", "RANGE")

        des = client.get(f"/api/tasks/{task_id}/desensitization", headers=h_legal).json()
        assert any(b["block_type"] == "table" for b in des["blocks"])
        assert any("AGPL-3.0" in b["raw_text"] for b in des["blocks"])

        assert client.post(f"/api/tasks/{task_id}/confirm-and-audit", headers=h_legal).status_code == 200
        rev = client.get(f"/api/tasks/{task_id}/review", headers=h_legal).json()
        assert rev["task"]["status"] == "COMPLETED"
        assert rev["counts"]["non_compliant"] >= 2

        # 2. One-click accept high-confidence + HTML-to-PDF report + Excel CSV ledger
        acc = client.post(f"/api/tasks/{task_id}/findings/accept-high-confidence", headers=h_legal)
        assert acc.status_code == 200
        assert acc.json()["accepted_count"] >= 1

        html_rep = client.get(f"/api/tasks/{task_id}/export/report-html", headers=h_legal)
        assert html_rep.status_code == 200
        assert "打印 / 另存为 PDF" in html_rep.text
        assert "AGPL-3.0" in html_rep.text
        assert "智慧云底座招投标演示方案_样本.pptx" in html_rep.text

        csv_rep = client.get(f"/api/tasks/{task_id}/export/findings-csv", headers=h_legal)
        assert csv_rep.status_code == 200
        assert csv_rep.content.startswith(b"\xef\xbb\xbf")
        assert "规则编号" in csv_rep.content.decode("utf-8-sig")

        # 3. RuleSet CSV export -> import round-trip into a fresh RuleSet
        sets = client.get("/api/kb/rule-sets", headers=h_legal).json()
        src_rs_id = sets[0]["id"]
        exp_csv = client.get(f"/api/kb/rule-sets/{src_rs_id}/export-csv", headers=h_legal)
        assert exp_csv.status_code == 200

        dst_rs_id = client.post(
            "/api/kb/rule-sets",
            headers=h_legal,
            json={
                "name": "CSV导入测试清单",
                "description": "",
                "doc_type": "PURCHASE",
                "party_stance": "PARTY_A",
                "version": "v1.0",
            },
        ).json()["id"]
        imp_res = client.post(
            f"/api/kb/rule-sets/{dst_rs_id}/import-csv",
            headers=h_legal,
            files={"file": ("rules.csv", exp_csv.content, "text/csv")},
        )
        assert imp_res.status_code == 200
        assert imp_res.json()["imported_count"] >= 5

        # 4. LLM connection test & Auto-purge status & RBAC user admin (ADMIN only)
        ping = client.post("/api/governance/settings/test-connection", headers=h_admin, json={})
        assert ping.status_code == 200
        assert ping.json()["ok"] is False

        # Non-admin forbidden from creating users
        forbid = client.post(
            "/api/governance/users",
            headers=h_legal,
            json={
                "username": "u_test",
                "display_name": "测试员",
                "role": "BUSINESS",
                "department": "研发部",
                "password": "User@2026",
            },
        )
        assert forbid.status_code == 403

        # Admin can create, update role, and delete user
        created_u = client.post(
            "/api/governance/users",
            headers=h_admin,
            json={
                "username": "u_test",
                "display_name": "测试员",
                "role": "BUSINESS",
                "department": "研发部",
                "password": "User@2026",
            },
        )
        assert created_u.status_code == 200
        uid = created_u.json()["id"]
        assert (
            client.patch(
                f"/api/governance/users/{uid}",
                headers=h_admin,
                json={"role": "LEGAL"},
            ).status_code
            == 200
        )
        assert client.delete(f"/api/governance/users/{uid}", headers=h_admin).status_code == 200

        # Purge updates last_purge_at metadata
        assert client.post("/api/governance/purge-expired", headers=h_admin).status_code == 200
        st = client.get("/api/governance/settings", headers=h_admin).json()
        assert st["last_purge_at"] is not None
        assert "ocr_capabilities" in st


def test_multisheet_xlsx_import_embedding_config_and_multi_ruleset_audit():
    # Build a realistic 2-sheet enterprise compliance .xlsx matching the exact 10-column schema
    xlsx_path = _TEST_DIR / "enterprise_compliance_lib.xlsx"
    headers = [
        "序号",
        "风险编号",
        "业务领域",
        "业务类别",
        "合规义务",
        "合规风险",
        "风险等级",
        "义务溯源",
        "溯源类型",
        "归口部门",
    ]
    write_simple_xlsx(
        xlsx_path,
        [
            (
                "数据安全合规",
                [
                    headers,
                    [
                        "1",
                        "DS-001",
                        "数据安全",
                        "数据跨境",
                        "所有政企敏感数据必须明确境内存储并满足等保三级要求。",
                        "未经审批向境外传输敏感数据，面临监管罚款与停业整顿风险。",
                        "高风险",
                        "《中华人民共和国数据安全法》第31条",
                        "法律法规",
                        "信息安全部",
                    ],
                    [
                        "2",
                        "DS-002",
                        "数据安全",
                        "数据分类分级",
                        "合作项目须建立数据分类分级保护清单并落实最小权限访问。",
                        "核心数据未分级管控导致越权访问与数据泄露。",
                        "中",
                        "《企业数据安全管理办法》第12条",
                        "内部制度",
                        "信息安全部",
                    ],
                ],
            ),
            (
                "采购招投标合规",
                [
                    headers,
                    [
                        "1",
                        "PROC-001",
                        "采购管理",
                        "反商业贿赂",
                        "采购合同必须签署反商业贿赂及阳光合作承诺条款。",
                        "缺失廉洁约束条款导致供应商围标串标或商业贿赂。",
                        "高",
                        "《反不正当竞争法》第7条",
                        "法律法规",
                        "法务合规部",
                    ],
                ],
            ),
        ],
    )

    with TestClient(app) as client:
        h_admin = _auth_headers(client, "admin", "Admin@123")

        # 1. Preview multi-sheet .xlsx
        with xlsx_path.open("rb") as fp:
            prev_res = client.post(
                "/api/kb/import-xlsx/preview",
                headers=h_admin,
                files={
                    "file": (
                        "企业合规义务库_14Sheet样本.xlsx",
                        fp.read(),
                        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    )
                },
            )
        assert prev_res.status_code == 200
        prev = prev_res.json()
        assert prev["sheet_count"] == 2
        assert prev["total_rows"] == 3
        assert prev["suggested_mapping"]["rule_code"] == 1
        assert prev["suggested_mapping"]["standard_desc"] == 4
        assert prev["suggested_mapping"]["redline_desc"] == 5
        assert prev["suggested_mapping"]["legal_source"] == 7
        assert prev["suggested_mapping"]["owner_department"] == 9

        # 2. Commit PER_SHEET import (creating 2 domain RuleSets + RAG mirror chunks)
        commit_res = client.post(
            "/api/kb/import-xlsx/commit",
            headers=h_admin,
            json={
                "temp_file_id": prev["temp_file_id"],
                "mode": "PER_SHEET",
                "selected_sheets": ["数据安全合规", "采购招投标合规"],
                "doc_type": "PURCHASE",
                "party_stance": "PARTY_A",
                "column_mapping": prev["suggested_mapping"],
                "also_index_to_rag": True,
            },
        )
        assert commit_res.status_code == 200
        cdata = commit_res.json()
        assert cdata["imported_rules"] == 3
        assert len(cdata["created_rule_sets"]) == 2
        assert cdata["created_kb_chunks"] == 3

        rs_ids = [rs["id"] for rs in cdata["created_rule_sets"]]

        # Verify legal_source & owner_department persisted on rules
        rules_res = client.get(
            f"/api/kb/rule-sets/{rs_ids[0]}/rules?page=1&page_size=10",
            headers=h_admin,
        )
        assert rules_res.status_code == 200
        ds_rules = rules_res.json()["items"]
        assert any(
            r["rule_code"] == "DS-001"
            and r["owner_department"] == "信息安全部"
            and "数据安全法" in r["legal_source"]
            for r in ds_rules
        )

        # 3. Verify embedding test & full KB reindex endpoints
        emb_ping = client.post(
            "/api/governance/settings/test-embedding",
            headers=h_admin,
            json={"embedding_provider": "LOCAL_HASH"},
        )
        assert emb_ping.status_code == 200
        assert emb_ping.json()["ok"] is True
        assert emb_ping.json()["dim"] == 128

        reindex_res = client.post("/api/kb/reindex-embeddings", headers=h_admin)
        assert reindex_res.status_code == 200
        assert reindex_res.json()["reindexed_rules"] >= 3
        assert reindex_res.json()["reindexed_chunks"] >= 3

        # 4. Run a multi-ruleset audit across BOTH newly imported Excel RuleSets
        sample_contract = "甲方委托乙方开展软件研发，付款周期30个工作日，不含数据存储说明与廉洁条款。".encode("utf-8")
        up_res = client.post(
            "/api/tasks/upload",
            headers=h_admin,
            data={
                "rule_set_id": rs_ids[0],
                "rule_set_ids": f'["{rs_ids[0]}", "{rs_ids[1]}"]',
                "amount_strategy": "RANGE",
            },
            files={"file": ("多领域测试合同.txt", sample_contract, "text/plain")},
        )
        assert up_res.status_code == 200
        tid = up_res.json()["task_id"]

        assert client.post(f"/api/tasks/{tid}/confirm-and-audit", headers=h_admin).status_code == 200
        rev = client.get(f"/api/tasks/{tid}/review", headers=h_admin).json()
        assert rev["task"]["status"] == "COMPLETED"
        assert len(rev["task"]["rule_set_ids"]) == 2

        codes = {f["rule_code"] for f in rev["findings"]}
        assert {"DS-001", "DS-002", "PROC-001"}.issubset(codes)

        # Verify owner_department & legal_source propagated to findings & exports!
        ds1 = next(f for f in rev["findings"] if f["rule_code"] == "DS-001")
        assert ds1["owner_department"] == "信息安全部"
        assert "数据安全法" in ds1["source_citation"]
        # Honest Demo Mode: custom SEMANTIC_RISK rule without deterministic config must NOT falsely say COMPLIANT
        ds2 = next(f for f in rev["findings"] if f["rule_code"] == "DS-002")
        assert ds2["effective_status"] == "UNCERTAIN"

        csv_text = client.get(
            f"/api/tasks/{tid}/export/findings-csv", headers=h_admin
        ).content.decode("utf-8-sig")
        assert "归口部门" in csv_text
        assert "信息安全部" in csv_text
        assert "数据安全法" in csv_text

        html_text = client.get(f"/api/tasks/{tid}/export/report-html", headers=h_admin).text
        assert "归口：信息安全部" in html_text
        assert "义务溯源" in html_text


def test_production_rbac_auth_isolation_and_security_controls():
    with TestClient(app) as client:
        # 1. Unauthenticated & spoofed X-User header MUST be rejected (401)
        client.cookies.clear()
        assert client.get("/api/tasks").status_code == 401
        assert client.get("/api/tasks", headers={"X-User": "admin"}).status_code == 401
        assert client.get("/api/kb/rule-sets", headers={"X-User": "admin"}).status_code == 401
        assert client.get("/api/governance/settings", headers={"X-User": "admin"}).status_code == 401
        assert client.get("/api/governance/users", headers={"X-User": "admin"}).status_code == 401

        h_admin = _auth_headers(client, "admin", "Admin@123")
        h_legal = _auth_headers(client, "legal", "Legal@123")
        h_biz = _auth_headers(client, "business", "Biz@123")

        # 2. Verify /api/auth/me returns role & exact permission set
        me_biz = client.get("/api/auth/me", headers=h_biz)
        assert me_biz.status_code == 200
        assert me_biz.json()["role"] == "BUSINESS"
        assert "users:write" not in me_biz.json()["permissions"]

        # 3. Role matrix enforcement: BUSINESS vs LEGAL vs ADMIN
        assert client.post(
            "/api/kb/rule-sets",
            headers=h_biz,
            json={"name": "越权规则集", "doc_type": "PURCHASE", "party_stance": "PARTY_A"},
        ).status_code == 403
        assert client.get("/api/governance/outbound-logs", headers=h_biz).status_code == 403
        assert client.get("/api/governance/sensitive-terms", headers=h_biz).status_code == 403
        assert client.get("/api/governance/settings", headers=h_biz).status_code == 403
        assert client.get("/api/governance/users", headers=h_biz).status_code == 403
        assert client.get("/api/governance/security-logs", headers=h_biz).status_code == 403

        # LEGAL can read outbound logs & sensitive terms, but NOT admin settings/users/purge/security-logs
        assert client.get("/api/governance/outbound-logs", headers=h_legal).status_code == 200
        assert client.get("/api/governance/sensitive-terms", headers=h_legal).status_code == 200
        assert client.get("/api/governance/settings", headers=h_legal).status_code == 403
        assert client.get("/api/governance/users", headers=h_legal).status_code == 403
        assert client.post("/api/governance/purge-expired", headers=h_legal).status_code == 403
        assert client.get("/api/governance/security-logs", headers=h_legal).status_code == 403

        # 4. Strict IDOR protection: BUSINESS cannot access/review/export/delete LEGAL's task
        legal_task_id = _upload_test_fixture(client, h_legal, "purchase_contract")
        assert client.post(f"/api/tasks/{legal_task_id}/confirm-and-audit", headers=h_legal).status_code == 200

        assert client.get(f"/api/tasks/{legal_task_id}/desensitization", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/status", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/review", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/report-html", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/findings-csv", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/report-docx", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/annotated-docx", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/desensitized-docx", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/desensitized-txt", headers=h_biz).status_code == 403
        assert client.delete(f"/api/tasks/{legal_task_id}", headers=h_biz).status_code == 403

        # BUSINESS CAN create, review, and export their own task
        biz_task_id = _upload_test_fixture(client, h_biz, "purchase_contract")
        assert client.post(f"/api/tasks/{biz_task_id}/confirm-and-audit", headers=h_biz).status_code == 200
        assert client.get(f"/api/tasks/{biz_task_id}/review", headers=h_biz).status_code == 200
        assert client.get(f"/api/tasks/{biz_task_id}/export/findings-csv", headers=h_biz).status_code == 200

        # 5. Brute-force lockout, Admin password reset, & Instant JWT revocation
        u_res = client.post(
            "/api/governance/users",
            headers=h_admin,
            json={
                "username": "sec_probe",
                "display_name": "安全测试员",
                "role": "BUSINESS",
                "department": "安全部",
                "password": "InitPass123",
                "must_change_password": True,
            },
        )
        assert u_res.status_code == 200
        probe_id = u_res.json()["id"]

        # Trigger 5 consecutive failed logins -> 423 Locked
        for idx in range(5):
            r = client.post("/api/auth/login", json={"username": "sec_probe", "password": "WrongPassword9"})
            if idx < 4:
                assert r.status_code == 401
            else:
                assert r.status_code == 423

        # Even correct password is blocked while locked
        assert (
            client.post("/api/auth/login", json={"username": "sec_probe", "password": "InitPass123"}).status_code
            == 423
        )

        # Admin password reset unlocks account & allows login
        assert (
            client.post(
                f"/api/governance/users/{probe_id}/reset-password",
                headers=h_admin,
                json={"new_password": "ResetPass456", "must_change_password": False},
            ).status_code
            == 200
        )
        h_probe_old = _auth_headers(client, "sec_probe", "ResetPass456")
        assert client.get("/api/auth/me", headers=h_probe_old).status_code == 200

        # Self password change immediately revokes old JWT!
        chg = client.post(
            "/api/auth/change-password",
            headers=h_probe_old,
            json={"current_password": "ResetPass456", "new_password": "NewStrong789"},
        )
        assert chg.status_code == 200
        client.cookies.clear()
        h_probe_new = {"Authorization": f"Bearer {chg.json()['access_token']}"}
        assert client.get("/api/auth/me", headers=h_probe_old).status_code == 401
        assert client.get("/api/auth/me", headers=h_probe_new).status_code == 200

        # Admin disabling user immediately blocks active JWT!
        assert (
            client.patch(
                f"/api/governance/users/{probe_id}",
                headers=h_admin,
                json={"is_active": False},
            ).status_code
            == 200
        )
        assert client.get("/api/auth/me", headers=h_probe_new).status_code == 403

        # Clean up probe user and verify Security Audit Log recorded events
        assert client.delete(f"/api/governance/users/{probe_id}", headers=h_admin).status_code == 200
        sec_logs = client.get("/api/governance/security-logs?page=1&page_size=50", headers=h_admin)
        assert sec_logs.status_code == 200
        actions = {item["action"] for item in sec_logs.json()["items"]}
        assert {"LOGIN_SUCCESS", "LOGIN_FAILED", "USER_CREATED", "PASSWORD_RESET_BY_ADMIN", "PASSWORD_CHANGED"}.issubset(
            actions
        )


def test_rbac_role_and_department_crud_and_department_data_scope():
    with TestClient(app) as client:
        h_admin = _auth_headers(client, "admin", "Admin@123")
        h_legal = _auth_headers(client, "legal", "Legal@123")

        # 1. Permission catalog & seeded roles / departments
        cat = client.get("/api/governance/permissions", headers=h_admin)
        assert cat.status_code == 200
        assert len(cat.json()) >= 5
        assert client.get("/api/governance/roles", headers=h_legal).status_code == 403
        assert client.get("/api/governance/departments", headers=h_legal).status_code == 403

        # 2. Department CRUD + hierarchy + safe rename sync + delete guard
        parent_dept = client.post(
            "/api/governance/departments",
            headers=h_admin,
            json={
                "code": "FIN_GROUP",
                "name": "财务中心",
                "manager_name": "赵总监",
                "description": "财务合规与资金结算",
                "sort_order": 10,
            },
        )
        assert parent_dept.status_code == 200
        parent_id = parent_dept.json()["id"]

        child_dept = client.post(
            "/api/governance/departments",
            headers=h_admin,
            json={
                "code": "FIN_AUDIT",
                "name": "财务内审组",
                "parent_id": parent_id,
                "manager_name": "钱经理",
                "sort_order": 11,
            },
        )
        assert child_dept.status_code == 200
        child_id = child_dept.json()["id"]
        assert child_dept.json()["parent_name"] == "财务中心"

        # Cannot delete parent department while child exists
        assert client.delete(f"/api/governance/departments/{parent_id}", headers=h_admin).status_code == 400
        # Prevent self-parent cycle
        assert (
            client.put(
                f"/api/governance/departments/{parent_id}",
                headers=h_admin,
                json={"parent_id": child_id},
            ).status_code
            == 400
        )

        # 3. Role CRUD + dynamic permission & DEPARTMENT data_scope enforcement!
        custom_role = client.post(
            "/api/governance/roles",
            headers=h_admin,
            json={
                "code": "DEPT_LEAD",
                "name": "部门合规负责人",
                "description": "可查看本部门所有人的合同审查与出境日志",
                "data_scope": "DEPARTMENT",
                "permissions": [
                    "tasks:read_own",
                    "tasks:read_dept",
                    "tasks:write_own",
                    "kb:read",
                    "audit_logs:read",
                ],
            },
        )
        assert custom_role.status_code == 200
        custom_role_id = custom_role.json()["id"]

        # Create 2 users in the SAME department (child_id): one DEPT_LEAD and one BUSINESS
        lead_u = client.post(
            "/api/governance/users",
            headers=h_admin,
            json={
                "username": "fin_lead",
                "display_name": "财务负责人",
                "role": "DEPT_LEAD",
                "department_id": child_id,
                "password": "LeadPass123",
                "must_change_password": False,
            },
        )
        assert lead_u.status_code == 200
        lead_uid = lead_u.json()["id"]

        member_u = client.post(
            "/api/governance/users",
            headers=h_admin,
            json={
                "username": "fin_staff",
                "display_name": "财务经办人",
                "role": "BUSINESS",
                "department_id": child_id,
                "password": "StaffPass123",
                "must_change_password": False,
            },
        )
        assert member_u.status_code == 200
        member_uid = member_u.json()["id"]

        # Renaming department automatically syncs user.department!
        upd_dept = client.put(
            f"/api/governance/departments/{child_id}",
            headers=h_admin,
            json={"name": "财务审计合规组"},
        )
        assert upd_dept.status_code == 200

        h_lead = _auth_headers(client, "fin_lead", "LeadPass123")
        h_staff = _auth_headers(client, "fin_staff", "StaffPass123")

        me_lead = client.get("/api/auth/me", headers=h_lead).json()
        assert me_lead["department"] == "财务审计合规组"
        assert me_lead["data_scope"] == "DEPARTMENT"

        # Custom role granted `audit_logs:read` CAN access outbound logs, but NOT settings
        assert client.get("/api/governance/outbound-logs", headers=h_lead).status_code == 200
        assert client.get("/api/governance/settings", headers=h_lead).status_code == 403

        # Staff creates a task in child_id department; Legal creates a task in another department
        staff_task_id = _upload_test_fixture(client, h_staff, "purchase_contract")
        other_dept_task_id = _upload_test_fixture(client, h_legal, "purchase_contract")

        # DEPT_LEAD (DEPARTMENT scope) CAN view same-department staff's task, but CANNOT view other department's task!
        assert client.get(f"/api/tasks/{staff_task_id}/desensitization", headers=h_lead).status_code == 200
        assert client.get(f"/api/tasks/{other_dept_task_id}/desensitization", headers=h_lead).status_code == 403

        # Cannot delete role or department while users are still assigned
        assert client.delete(f"/api/governance/roles/{custom_role_id}", headers=h_admin).status_code == 400
        assert client.delete(f"/api/governance/departments/{child_id}", headers=h_admin).status_code == 400

        # Cannot delete built-in system role
        roles_all = client.get("/api/governance/roles", headers=h_admin).json()
        admin_role_id = next(r["id"] for r in roles_all if r["code"] == "ADMIN")
        assert client.delete(f"/api/governance/roles/{admin_role_id}", headers=h_admin).status_code == 400

        # Clean up users -> then custom role & departments delete cleanly
        assert client.delete(f"/api/governance/users/{lead_uid}", headers=h_admin).status_code == 200
        assert client.delete(f"/api/governance/users/{member_uid}", headers=h_admin).status_code == 200
        assert client.delete(f"/api/governance/roles/{custom_role_id}", headers=h_admin).status_code == 200
        assert client.delete(f"/api/governance/departments/{child_id}", headers=h_admin).status_code == 200
        assert client.delete(f"/api/governance/departments/{parent_id}", headers=h_admin).status_code == 200


def test_legacy_doc_binary_and_disguised_formats_upload_and_audit():
    # 1. Authentic OLE2 Word 97-2003 binary .doc contract fixture
    doc_contract = _TEST_DIR / "legacy_contract.doc"
    write_simple_doc_ole2(
        doc_contract,
        [
            ("title", "2026年度服务器采购协议（老版Word格式）"),
            ("p", "甲方：星辰智能科技有限公司    法定代表人：张明远    总金额：人民币 2,680,000 元"),
            ("h1", "第一条 采购清单"),
            ("table", [["设备名称", "含税小计"], ["GPU 推理服务器", "2,200,000 元"]]),
            ("h1", "第二条 违约责任与质保期"),
            ("p", "乙方提供 6 个月免费质保。如甲方逾期付款，甲方违约金最高可达合同总金额的 35%。"),
            ("h1", "第三条 争议解决"),
            ("p", "因本合同引起的争议，向乙方所在地人民法院提起诉讼。"),
        ],
    )

    # 2. Authentic OLE2 binary .doc policy fixture for KB upload
    doc_policy = _TEST_DIR / "legacy_policy.doc"
    write_simple_doc_ole2(
        doc_policy,
        [
            ("h1", "第一章 总则"),
            ("p", "所有采购合同违约金上限不得超过合同总金额的20%，质保期不得少于12个月。"),
            ("h1", "第二章 数据安全"),
            ("p", "涉及敏感业务数据的外包服务必须签署独立保密协议并满足等保三级要求。"),
        ],
    )

    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        sets = client.get("/api/kb/rule-sets", headers=h_legal).json()
        purchase_rs = next(s for s in sets if s["doc_type"] == "PURCHASE")

        # Upload legacy .doc contract to /api/tasks/upload
        up_res = client.post(
            "/api/tasks/upload",
            headers=h_legal,
            data={"rule_set_id": purchase_rs["id"], "amount_strategy": "RANGE"},
            files={"file": ("老版采购合同.doc", doc_contract.read_bytes(), "application/msword")},
        )
        assert up_res.status_code == 200, up_res.text
        task_id = up_res.json()["task_id"]

        des = client.get(f"/api/tasks/{task_id}/desensitization", headers=h_legal).json()
        assert any(b["block_type"] == "heading" for b in des["blocks"])
        assert any(b["block_type"] == "table" and "GPU 推理服务器" in b["raw_text"] for b in des["blocks"])
        assert any("星辰智能科技有限公司" in b["raw_text"] for b in des["blocks"])

        assert client.post(f"/api/tasks/{task_id}/confirm-and-audit", headers=h_legal).status_code == 200
        rev = client.get(f"/api/tasks/{task_id}/review", headers=h_legal).json()
        assert rev["task"]["status"] == "COMPLETED"
        assert rev["task"]["can_export_annotated_docx"] is True
        assert rev["counts"]["non_compliant"] >= 2

        # Summary .docx, desensitized .docx/.txt, and CSV exports succeed for .doc tasks
        assert client.get(f"/api/tasks/{task_id}/export/report-docx", headers=h_legal).status_code == 200
        doc_des_docx = client.get(f"/api/tasks/{task_id}/export/desensitized-docx", headers=h_legal)
        assert doc_des_docx.status_code == 200
        tmp_doc_des = _TEST_DIR / "_test_doc_desensitized.docx"
        tmp_doc_des.write_bytes(doc_des_docx.content)
        with zipfile.ZipFile(tmp_doc_des, "r") as zf:
            xml_str = zf.read("word/document.xml").decode("utf-8")
            assert "星辰智能科技有限公司" not in xml_str
            assert "GPU 推理服务器" in xml_str
            assert "35%" in xml_str
        csv_res = client.get(f"/api/tasks/{task_id}/export/findings-csv", headers=h_legal)
        assert csv_res.status_code == 200
        assert "35%" in csv_res.content.decode("utf-8-sig")

        # Upload legacy .doc policy to /api/kb/documents/upload
        kb_up = client.post(
            "/api/kb/documents/upload",
            headers=h_legal,
            data={"title": "老版采购制度规范", "doc_type": "PURCHASE"},
            files={"file": ("老版采购制度.doc", doc_policy.read_bytes(), "application/msword")},
        )
        assert kb_up.status_code == 200, kb_up.text
        assert kb_up.json()["chunk_count"] >= 2

    # 3. Disguised HTML-as-.doc (common Chinese OA export)
    html_doc = _TEST_DIR / "oa_export.doc"
    html_doc.write_text(
        "<html><body><h1>第一条 付款条件</h1><p>甲方验收合格后45个工作日内付款。</p>"
        "<table><tr><th>项目</th><th>金额</th></tr><tr><td>研发服务</td><td>500000元</td></tr></table>"
        "</body></html>",
        encoding="utf-8",
    )
    parsed_html = parse_document(html_doc)
    assert any(b.block_type == "heading" and "第一条 付款条件" in b.raw_text for b in parsed_html.blocks)
    assert any(b.block_type == "table" and "研发服务 | 500000元" in b.raw_text for b in parsed_html.blocks)

    # 4. Disguised GBK RTF-as-.doc (consecutive \'xx hex bytes for Chinese + \uN Unicode)
    rtf_doc = _TEST_DIR / "legacy_rtf.doc"
    gbk_hex = "".join(f"\\'{b:02x}" for b in "违约金不得超过合同总额的20%".encode("gb18030"))
    rtf_doc.write_bytes(
        (
            "{\\rtf1\\ansi\\ansicpg936{\\fonttbl{\\f0 SimSun;}}\\uc1 "
            "\\u31532?\\u19968?\\u26465? " + gbk_hex + "\\par}"
        ).encode("ascii")
    )
    parsed_rtf = parse_document(rtf_doc)
    joined_rtf = "\n".join(b.raw_text for b in parsed_rtf.blocks)
    assert "第一条" in joined_rtf
    assert "违约金不得超过合同总额的20%" in joined_rtf


def test_desensitized_export_preserves_fonts_namespaces_and_native_formats():
    from app.services.docx_xml import create_desensitized_docx

    # 1. Realistic WPS/Word .docx with 10+ XML namespaces, mc:Ignorable, custom fonts (FangSong/SimSun),
    # split <w:r><w:t> runs, header, nested textbox (<w:txbxContent>), and self-referencing placeholder!
    styled_docx = _TEST_DIR / "styled_wps_contract.docx"
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:wpc="http://schemas.microsoft.com/office/word/2010/wordprocessingCanvas" '
        'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
        'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
        'xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape" '
        'xmlns:wpsCustomData="http://www.wps.cn/officeDocument/2013/wpsCustomData" '
        'mc:Ignorable="w14">\n'
        '  <w:body>\n'
        '    <w:p w14:paraId="1234ABCD">\n'
        '      <w:pPr><w:ind w:firstLine="480"/><w:spacing w:line="560" w:lineRule="exact"/></w:pPr>\n'
        '      <w:r><w:rPr><w:rFonts w:eastAsia="仿宋_GB2312"/><w:b/><w:sz w:val="32"/></w:rPr><w:t>甲方：</w:t></w:r>\n'
        '      <w:r><w:rPr><w:rFonts w:eastAsia="仿宋_GB2312"/><w:color w:val="1D4ED8"/><w:sz w:val="32"/></w:rPr><w:t>星辰智能</w:t></w:r>\n'
        '      <w:r><w:rPr><w:rFonts w:eastAsia="仿宋_GB2312"/><w:color w:val="1D4ED8"/><w:sz w:val="32"/></w:rPr><w:t>科技有限公司</w:t></w:r>\n'
        '      <w:r><w:rPr><w:rFonts w:eastAsia="仿宋_GB2312"/><w:sz w:val="32"/></w:rPr><w:t>（含税金额 &amp; 违约金上限 20%）</w:t></w:r>\n'
        '    </w:p>\n'
        '    <w:p>\n'
        '      <w:r><w:t>正文外层</w:t></w:r>\n'
        '      <w:txbxContent><w:p><w:r><w:rPr><w:rFonts w:eastAsia="楷体"/></w:rPr><w:t>文本框：星辰智能科技有限公司</w:t></w:r></w:p></w:txbxContent>\n'
        '    </w:p>\n'
        '  </w:body>\n'
        '</w:document>'
    ).encode("utf-8")
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:r><w:rPr><w:rFonts w:eastAsia="宋体"/><w:sz w:val="18"/></w:rPr>'
        '<w:t>页眉机密：星辰智能科技有限公司内部合同</w:t></w:r></w:p></w:hdr>'
    ).encode("utf-8")
    font_table_xml = b'<?xml version="1.0" encoding="UTF-8"?><w:fonts xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:font w:name="SimSun"/></w:fonts>'
    styles_xml = b'<?xml version="1.0" encoding="UTF-8"?><w:styles xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"/>'

    with zipfile.ZipFile(styled_docx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/fontTable.xml", font_table_xml)
        zf.writestr("word/styles.xml", styles_xml)

    out_docx = _TEST_DIR / "styled_wps_contract_desensitized.docx"
    # Note: include a self-referencing replacement ("公司" -> "[自定义公司_1]") to prove zero infinite loops!
    create_desensitized_docx(
        styled_docx,
        out_docx,
        [
            ("星辰智能科技有限公司", "[主合同方_A]"),
            ("公司", "[自定义公司_1]"),
        ],
    )

    with zipfile.ZipFile(out_docx, "r") as zf:
        out_doc_str = zf.read("word/document.xml").decode("utf-8")
        out_hdr_str = zf.read("word/header1.xml").decode("utf-8")
        # 100% preserved XML namespaces, mc:Ignorable, WPS custom data, fonts, colors, spacing, and XML entities
        assert 'xmlns:wpsCustomData="http://www.wps.cn/officeDocument/2013/wpsCustomData"' in out_doc_str
        assert 'mc:Ignorable="w14"' in out_doc_str
        assert "ns0:" not in out_doc_str
        assert 'w:eastAsia="仿宋_GB2312"' in out_doc_str
        assert 'w:color w:val="1D4ED8"' in out_doc_str
        assert '<w:ind w:firstLine="480"/><w:spacing w:line="560" w:lineRule="exact"/>' in out_doc_str
        assert 'w:eastAsia="楷体"' in out_doc_str
        assert "&amp;" in out_doc_str
        assert zf.read("word/fontTable.xml") == font_table_xml
        assert zf.read("word/styles.xml") == styles_xml
        # Sensitive org completely replaced across split runs, nested textbox, AND header
        assert "星辰智能" not in out_doc_str
        assert "科技有限公司" not in out_doc_str
        assert "[主合同方_A]" in out_doc_str
        assert "文本框：[主合同方_A]" in out_doc_str
        assert "星辰智能科技有限公司" not in out_hdr_str
        assert "页眉机密：[主合同方_A]内部合同" in out_hdr_str

    # 2. End-to-end native-format desensitized export for .pptx and .xlsx via /export/desensitized
    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        sets = client.get("/api/kb/rule-sets", headers=h_legal).json()
        rs_id = sets[0]["id"]

        # 2a. PPTX native desensitized export keeps .pptx format & slide XML
        pptx_task_id = _upload_test_fixture(client, h_legal, "bidding_pptx", "RANGE")
        pptx_res = client.get(f"/api/tasks/{pptx_task_id}/export/desensitized", headers=h_legal)
        assert pptx_res.status_code == 200
        assert pptx_res.headers.get("x-format-preserved") == "true"
        assert ".pptx" in pptx_res.headers.get("content-disposition", "")
        tmp_pptx = _TEST_DIR / "_test_desensitized.pptx"
        tmp_pptx.write_bytes(pptx_res.content)
        with zipfile.ZipFile(tmp_pptx, "r") as zf:
            slide_xml = "\n".join(
                zf.read(n).decode("utf-8") for n in zf.namelist() if n.startswith("ppt/slides/slide")
            )
            assert "星辰智能科技有限公司" not in slide_xml
            assert "AGPL-3.0" in slide_xml

        # 2b. XLSX native desensitized export keeps .xlsx format & sheet XML
        xlsx_src = _TEST_DIR / "native_export_sample.xlsx"
        write_simple_xlsx(
            xlsx_src,
            [
                (
                    "合作清单",
                    [
                        ["合作主体", "联系人", "备注"],
                        ["星辰智能科技有限公司", "张明远", "违约金上限20%"],
                    ],
                )
            ],
        )
        up_x = client.post(
            "/api/tasks/upload",
            headers=h_legal,
            data={"rule_set_id": rs_id, "amount_strategy": "RANGE"},
            files={
                "file": (
                    "合作主体清单.xlsx",
                    xlsx_src.read_bytes(),
                    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                )
            },
        )
        assert up_x.status_code == 200
        x_tid = up_x.json()["task_id"]
        x_res = client.get(f"/api/tasks/{x_tid}/export/desensitized", headers=h_legal)
        assert x_res.status_code == 200
        assert x_res.headers.get("x-format-preserved") == "true"
        assert ".xlsx" in x_res.headers.get("content-disposition", "")
        tmp_xlsx = _TEST_DIR / "_test_desensitized.xlsx"
        tmp_xlsx.write_bytes(x_res.content)
        with zipfile.ZipFile(tmp_xlsx, "r") as zf:
            all_x_xml = "\n".join(
                zf.read(n).decode("utf-8")
                for n in zf.namelist()
                if n == "xl/sharedStrings.xml" or n.startswith("xl/worksheets/sheet")
            )
            assert "星辰智能科技有限公司" not in all_x_xml
            assert "违约金上限20%" in all_x_xml


def test_smart_org_detection_natural_placeholders_and_header_desensitization():
    # 1. Smart multi-strategy company recognition + natural replacements + lossless restoration
    texts = [
        "本协议由甲方北京星辰物业服务有限公司（以下简称“星辰物业”）与乙方深圳云帆信息技术股份有限公司签订。",
        "项目服务方：万科物业；建设单位：中建三局一公司；外方顾问：Microsoft Corporation。",
        "开户银行：中国工商银行股份有限公司北京海淀支行，法律顾问：北京金杜律师事务所（特殊普通合伙）。",
        "联系人：张明远，手机：13800138999，座机：010-88886666，邮箱：zhang@startech.cn，银行账号：7559123456789012345。",
        "星辰物业承诺本公司不得将业务转包给第三方公司或保险公司，争议由人民法院管辖。",
    ]
    masked, entities, mapping = detect_and_mask_blocks(texts, amount_strategy="RANGE")
    joined = "\n".join(masked)
    orig_set = {e.original for e in entities}

    # All real companies, branches, aliases, and English orgs MUST be detected cleanly (without leading verbs/roles!)
    assert "北京星辰物业服务有限公司" in orig_set
    assert "深圳云帆信息技术股份有限公司" in orig_set
    assert "星辰物业" in orig_set
    assert "万科物业" in orig_set
    assert "中建三局一公司" in orig_set
    assert "Microsoft Corporation" in orig_set
    assert "中国工商银行股份有限公司北京海淀支行" in orig_set
    assert "北京金杜律师事务所（特殊普通合伙）" in orig_set

    # Generic terms MUST NOT be falsely masked
    assert "本公司" in joined
    assert "第三方公司" in joined
    assert "保险公司" in joined
    assert "人民法院" in joined

    # Natural replacements (exact suffix-aligned: 某公司 / 某集团 / 某园区 / 某银行 / 某事务所)
    assert "[甲方_" not in joined
    assert "[人员_" not in joined
    assert "[联系方式_" not in joined
    assert "张某" in joined
    assert "138****8999" in joined
    assert "010-****6666" in joined
    assert "7559***********2345" in joined
    assert "某公司" in joined
    assert "某银行" in joined
    assert "某事务所" in joined

    # Alias "星辰物业" reuses the exact same placeholder as its full name for reading coherence
    ent_by_orig = {e.original: e for e in entities}
    assert ent_by_orig["星辰物业"].placeholder == ent_by_orig["北京星辰物业服务有限公司"].placeholder

    # Non-alias sentences restore 100% identically; aliased sentences restore cleanly to canonical full org name
    assert restore_text(masked[1], mapping) == texts[1]
    assert restore_text(masked[2], mapping) == texts[2]
    assert restore_text(masked[3], mapping) == texts[3]
    assert "北京星辰物业服务有限公司" in restore_text(masked[0], mapping)

    # 1b. Configured BRAND core word ("星辰" via Sensitive Dictionary), exact 某公司/某集团/某园区 reuse,
    # and zero over-masking of corporate subsidiaries & internal departments (zero hardcoded brands in code!)
    brand_blocks = [
        ("header", "北京星辰资产经营有限责任公司   财务管理制度"),
        ("paragraph", "一、本制度适用于星辰集团及其所属全资子公司、控股子公司、参股子公司和二级子公司。"),
        ("paragraph", "二、财务部、法务部、审计部、人力资源部、招标采购部应当严格履行审批职责。"),
        ("paragraph", "三、北京星辰资产经营有限责任公司（以下简称“星辰资产”）委托北京云帆物业管理有限公司负责星辰物流园区的日常运维。"),
        ("paragraph", "四、星辰资产经营有限责任公司应定期向北京星辰集团财务部汇报星辰物流园区及星辰物流的经营数据。"),
        ("paragraph", "五、星辰所属企业及星辰财务部不得擅自对外披露星辰OA系统数据。"),
    ]
    xl_masked, xl_ents, _ = detect_and_mask_blocks(
        [t for _, t in brand_blocks],
        custom_terms=[("星辰", "BRAND")],
        block_types=[bt for bt, _ in brand_blocks],
    )
    xl_joined = "\n".join(xl_masked)
    xl_map = {e.original: e.placeholder for e in xl_ents}

    # Zero leakage of configured BRAND word anywhere (header + body)
    assert "星辰" not in xl_joined
    # Exact suffix-aligned labels & reuse across variants/aliases (no unnecessary A/B on single group/park!)
    assert xl_map["星辰集团"] == "某集团"
    assert xl_map["北京星辰集团"] == "某集团"
    assert xl_map["星辰物流园区"] == "某园区"
    assert xl_map["北京星辰资产经营有限责任公司"] == xl_map["星辰资产经营有限责任公司"]
    assert xl_map["北京星辰资产经营有限责任公司"] == xl_map["星辰资产"]
    assert xl_map["北京星辰资产经营有限责任公司"].startswith("某公司")
    # Corporate subsidiaries & internal departments MUST stay unmasked!
    for keep in ("全资子公司", "控股子公司", "参股子公司", "二级子公司", "财务部", "法务部", "审计部", "人力资源部", "招标采购部"):
        assert keep in xl_joined
    # Header uses same placeholder as body & keeps generic policy title intact
    assert xl_masked[0].startswith(xl_map["北京星辰资产经营有限责任公司"])
    assert "财务管理制度" in xl_masked[0]

    # 1c. Non-noun / verb / conjunction phrases before 园区 / 集团 / 公司 MUST NEVER be masked!
    prose_traps = [
        "同时园区度过招商期与过渡期，相关收益纳入集团统一核算管理。",
        "依托集团优势资源，推动智慧园区、老旧园区、重点园区和示范园区转型升级。",
        "财务部负责监督管理园区和上报集团的各项经营指标，严禁平台公司、项目公司违规担保。",
    ]
    trap_masked, trap_ents, _ = detect_and_mask_blocks(prose_traps)
    assert trap_ents == [], f"Unexpected false-positive entities: {[e.original for e in trap_ents]}"
    assert trap_masked == prose_traps

    # 2. End-to-end .docx header parsing, auto-detection, inline placeholder edit, and lossless export
    hdr_docx = _TEST_DIR / "contract_with_header.docx"
    doc_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:body>'
        '<w:p><w:r><w:t>甲方：北京星辰物业服务有限公司，付款周期45个工作日。</w:t></w:r></w:p>'
        '</w:body></w:document>'
    ).encode("utf-8")
    header_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:hdr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:r><w:rPr><w:rFonts w:eastAsia="宋体"/></w:rPr>'
        '<w:t>星辰集团招标采购部专用文件</w:t></w:r>'
        '<w:r><w:tab/></w:r>'
        '<w:r><w:t>北京星辰物业服务有限公司</w:t></w:r></w:p></w:hdr>'
    ).encode("utf-8")
    footer_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n'
        '<w:ftr xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        '<w:p><w:r><w:t>第 1 页 共 5 页</w:t></w:r></w:p></w:ftr>'
    ).encode("utf-8")

    with zipfile.ZipFile(hdr_docx, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", b'<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"/>')
        zf.writestr("word/document.xml", doc_xml)
        zf.writestr("word/header1.xml", header_xml)
        zf.writestr("word/footer1.xml", footer_xml)

    with TestClient(app) as client:
        h_legal = _auth_headers(client, "legal", "Legal@123")
        sets = client.get("/api/kb/rule-sets", headers=h_legal).json()
        rs_id = sets[0]["id"]

        up = client.post(
            "/api/tasks/upload",
            headers=h_legal,
            data={"rule_set_id": rs_id, "amount_strategy": "RANGE"},
            files={
                "file": (
                    "带页眉采购合同.docx",
                    hdr_docx.read_bytes(),
                    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                )
            },
        )
        assert up.status_code == 200, up.text
        tid = up.json()["task_id"]

        des = client.get(f"/api/tasks/{tid}/desensitization", headers=h_legal).json()
        hdr_blocks = [b for b in des["blocks"] if b["block_type"] == "header"]
        assert len(hdr_blocks) >= 1
        assert "星辰集团招标采购部专用文件" not in hdr_blocks[0]["desensitized_text"]
        assert "北京星辰物业服务有限公司" not in hdr_blocks[0]["desensitized_text"]
        # Pure page number in footer should NOT be treated as sensitive entity
        assert not any("第 1 页" in e["original"] for e in des["entities"])

        # Export native desensitized docx and verify header1.xml is completely desensitized with font preserved
        exp = client.get(f"/api/tasks/{tid}/export/desensitized", headers=h_legal)
        assert exp.status_code == 200
        assert exp.headers.get("x-format-preserved") == "true"
        out_p = _TEST_DIR / "_test_header_desensitized.docx"
        out_p.write_bytes(exp.content)
        with zipfile.ZipFile(out_p, "r") as zf:
            out_hdr = zf.read("word/header1.xml").decode("utf-8")
            assert "星辰集团招标采购部专用文件" not in out_hdr
            assert "北京星辰物业服务有限公司" not in out_hdr
            assert 'w:eastAsia="宋体"' in out_hdr


def test_clean_internal_block_tags_replaces_with_sections_or_strips():
    from app.services.report_exporter import clean_internal_block_tags

    tag_map = {
        "B001": "",
        "B003": "第三条 付款方式",
        "B004": "第三条 付款方式",
        "B007": "第六条 违约责任",
    }

    # 1. Maps B00x to real section titles and deduplicates repeated sections
    s1 = clean_internal_block_tags("在 [B003] 段中约定账期过长（见 B003、B004），且 B007 未设违约上限。", tag_map)
    assert "B003" not in s1 and "B004" not in s1 and "B007" not in s1
    assert "「第三条 付款方式」" in s1
    assert "「第六条 违约责任」" in s1

    # 2. Cleanly removes parenthetical citations when no meaningful section title exists
    s2 = clean_internal_block_tags("合同正文未明确保密期限（详见 B001 段）。", tag_map)
    assert "B001" not in s2
    assert s2 == "合同正文未明确保密期限。"

    # 3. Strips anchor prefix from quoted text without altering original wording
    q = clean_internal_block_tags("[B003] (章节: 第三条 付款方式) 验收合格后45个工作日内付款。", tag_map, is_quote=True)
    assert q == "验收合格后45个工作日内付款。"

    # 4. Handles adjacent bracket tags, table connectors, range typos ([B059]-[062]), and stray [List]/[Table] markers
    s4 = clean_internal_block_tags(
        "预算指标汇总（见[B007][B054]及表[B009][B013]），其中[B059]-[062]列示投资安排，并与[List]固定资产清单对应。",
        {"B007": "一、预算指标", "B054": "", "B009": "", "B013": "", "B059": "三、固定资产投资", "B062": "三、固定资产投资"},
    )
    assert "[B" not in s4 and "[062]" not in s4 and "[List]" not in s4
    assert "「一、预算指标」" in s4
    assert "「三、固定资产投资」" in s4
    assert "并与固定资产清单对应" in s4


def test_template_contract_has_no_false_positive_desensitization():
    texts = [
        "项目名称：",
        "建设工程施工合同",
        "发包人（全称）：[甲方]",
        "承包人（全称）：",
        "发包人：",
        "1.1.2.6",
        "发包人名称见合同条款专用部分",
        "合同协议书（或称合同）",
        "工程现场（或称工地）",
        "质量保证金（或称保留金）",
        "进度计划（或称合同进度计划）",
        "基准单价（简称“造价信息价格”）",
        "造价信息价格按北京市工程造价信息执行。",
        "职 称：开工前确定",
        "承包人：   （盖单位章）",
        "发包人：   （盖章）",
        "法定代表人或其委托代理人：（签字）",
        "地址：",
        "法定代表人或其",
        "注册地址：",
        "发包人为建设本工程已办理前期审批手续。",
        "承包人：",
        "为加强建设工程廉政建设，规范双方履约行为。",
        "乙方：",
        "为加强生产经营安全管理，双方签订本协议。",
        "1.1.2.2 发包人：指合同协议书中约定，具有工程发包主体资格的当事人。",
        "1.1.2.3 承包人：指与发包人直接订立工程承包合同的当事人。",
        "1.1.2.9 供应商：指根据合同条款第15.8.1项的约定提供材料的单位。",
        "本工程涉及施工工艺、联合体履约与公共交通保障，国家有关规定及国家机关依据京人社监发〔2021〕36号执行。",
        "本条款适用于法人所属公司及[甲方]物流配送分公司。",
        "法 定 代 表 人：",
        "法定注册地址：",
        "姓    名：          开工前确定",
        "法定代表人（或委托代理人）：    法定代表人（或委托代理人）：",
        "法人代表/负责人：",
        "1.1.2.8  发包人代表：指由发包人指定的派驻施工场地（现场）的全权代表。",
        "| 合作主体 | 联系人 | 备注 |",
    ]
    masked, entities, _ = detect_and_mask_blocks(
        texts,
        amount_strategy="RANGE",
        block_types=["paragraph"] * len(texts),
    )
    assert entities == [], f"Unexpected false positives: {[(e.original, e.entity_type, e.source) for e in entities]}"
    assert masked == texts

    # Positive spaced-label, qualifier, 2-char spaced name, and table-cell person/address detection
    pos_texts = [
        "法 定 代 表 人：   杨林飞",
        "姓    名：  李  四",
        "法定代表人（或委托代理人）：王嘉禾",
        "法人代表/负责人：欧阳修",
        "| 项目经理 | 陈思远 | 联系电话 | 13800138999 |",
        "法 定 注 册 地 址：北京市朝阳区建国路88号院3号楼",
    ]
    pos_masked, pos_entities, _ = detect_and_mask_blocks(
        pos_texts,
        amount_strategy="RANGE",
        block_types=["paragraph", "paragraph", "paragraph", "paragraph", "table", "paragraph"],
    )
    pos_map = {e.original: (e.placeholder, e.entity_type) for e in pos_entities}
    assert pos_map.get("杨林飞") == ("杨某", "PERSON")
    assert pos_map.get("李  四") == ("李某", "PERSON")
    assert pos_map.get("王嘉禾") == ("王某", "PERSON")
    assert pos_map.get("欧阳修") == ("欧阳某", "PERSON")
    assert pos_map.get("陈思远") == ("陈某", "PERSON")
    assert "13800138999" in pos_map
    assert pos_map.get("北京市朝阳区建国路88号院3号楼") == ("某地址", "ADDRESS")
    assert "杨林飞" not in "\n".join(pos_masked)
    assert "杨某" in pos_masked[0]


def test_p0_p1_inline_suggestion_accepted_exports_reaudit_cancel_xlsx_norm_and_dual_conn():
    from app.services.xlsx_xml import normalize_multi_value_cell

    # 1. Excel multi-line / multi-space cell normalization
    assert normalize_multi_value_cell("经营管理部\n资产管理部\n运输管理部") == "经营管理部、资产管理部、运输管理部"
    assert normalize_multi_value_cell("资产管理部         \n经营管理部        \n运输管理部") == "资产管理部、经营管理部、运输管理部"
    assert normalize_multi_value_cell("资产管理部               运输管理部") == "资产管理部、运输管理部"
    assert normalize_multi_value_cell("安全环保部\n\n安全环保部\n财务部") == "安全环保部、财务部"

    with TestClient(app) as client:
        h_admin = _auth_headers(client, "admin", "Admin@123")
        h_legal = _auth_headers(client, "legal", "Legal@123")

        # 2. Dual-model LLM connection test returns both main_result and verifier_result
        ping = client.post(
            "/api/governance/settings/test-connection",
            headers=h_admin,
            json={"llm_main_model": "deepseek-flash", "llm_verifier_model": "deepseek-v4-pro"},
        )
        assert ping.status_code == 200
        pdata = ping.json()
        assert "main_result" in pdata and "verifier_result" in pdata
        assert pdata["main_result"]["model"] == "deepseek-flash"
        assert pdata["verifier_result"]["model"] == "deepseek-v4-pro"

        # 3. Upload & audit contract -> edit suggestion inline -> accept 1 item -> verify ALL exports respect scope=accepted
        tid = _upload_test_fixture(client, h_legal, "purchase_contract", "RANGE")
        assert client.post(f"/api/tasks/{tid}/confirm-and-audit", headers=h_legal).status_code == 200

        st = client.get(f"/api/tasks/{tid}/status", headers=h_legal).json()
        assert "elapsed_seconds" in st and "audit_speed_mode" in st

        rev = client.get(f"/api/tasks/{tid}/review", headers=h_legal).json()
        risk_f = next(f for f in rev["findings"] if f["effective_status"] == "NON_COMPLIANT")

        # Before accepting any item, scope=accepted returns HTTP 400
        assert client.get(f"/api/tasks/{tid}/export/report-docx?scope=accepted", headers=h_legal).status_code == 400
        assert client.get(f"/api/tasks/{tid}/export/findings-csv?scope=accepted", headers=h_legal).status_code == 400
        assert client.get(f"/api/tasks/{tid}/export/report-html?scope=accepted", headers=h_legal).status_code == 400

        # Inline edit suggestion without changing status, then accept
        custom_sugg = "法务终稿修改建议：甲方违约金总额封顶为合同总金额的15%，且不承担任何间接损失。"
        ed = client.patch(
            f"/api/tasks/{tid}/findings/{risk_f['id']}",
            headers=h_legal,
            json={"suggestion": custom_sugg},
        )
        assert ed.status_code == 200
        assert ed.json()["suggestion"] == custom_sugg

        acc = client.patch(
            f"/api/tasks/{tid}/findings/{risk_f['id']}",
            headers=h_legal,
            json={"human_review_status": "ACCEPTED"},
        )
        assert acc.status_code == 200

        # Verify custom suggestion propagates into accepted-only HTML, CSV, summary DOCX, and annotated DOCX
        html_acc = client.get(f"/api/tasks/{tid}/export/report-html?scope=accepted", headers=h_legal)
        assert html_acc.status_code == 200
        assert custom_sugg in html_acc.text
        assert "仅已采纳" in html_acc.text

        csv_acc = client.get(f"/api/tasks/{tid}/export/findings-csv?scope=accepted", headers=h_legal)
        assert csv_acc.status_code == 200
        csv_lines = [ln for ln in csv_acc.content.decode("utf-8-sig").splitlines() if ln.strip()]
        assert len(csv_lines) == 2  # Header + 1 accepted finding
        assert custom_sugg in csv_lines[1]

        rep_acc = client.get(f"/api/tasks/{tid}/export/report-docx?scope=accepted", headers=h_legal)
        assert rep_acc.status_code == 200
        tmp_rep = _TEST_DIR / "_test_accepted_report.docx"
        tmp_rep.write_bytes(rep_acc.content)
        with zipfile.ZipFile(tmp_rep, "r") as zf:
            assert custom_sugg in zf.read("word/document.xml").decode("utf-8")

        ann_acc = client.get(f"/api/tasks/{tid}/export/annotated-docx?scope=accepted", headers=h_legal)
        assert ann_acc.status_code == 200
        tmp_ann = _TEST_DIR / "_test_accepted_ann.docx"
        tmp_ann.write_bytes(ann_acc.content)
        with zipfile.ZipFile(tmp_ann, "r") as zf:
            assert custom_sugg in zf.read("word/comments.xml").decode("utf-8")

        # 4. Re-audit with swapped rule_set_ids updates task's rule_sets cleanly
        all_sets = client.get("/api/kb/rule-sets", headers=h_legal).json()
        if len(all_sets) >= 2:
            target_rs = [all_sets[1]["id"]]
            ra = client.post(f"/api/tasks/{tid}/re-audit", headers=h_legal, json={"rule_set_ids": target_rs})
            assert ra.status_code == 200
            rev2 = client.get(f"/api/tasks/{tid}/review", headers=h_legal).json()
            assert rev2["task"]["rule_set_ids"] == target_rs

        # 5. Cancel endpoint is safe on non-auditing task
        c_res = client.post(f"/api/tasks/{tid}/cancel", headers=h_legal)
        assert c_res.status_code == 200
        assert c_res.json()["cancelled"] is False


def test_p2_production_security_baseline_ip_ratelimit_upload_limit_and_audit_csv():
    from app.config import Settings, settings, validate_production_security_baseline
    from app.routers.auth import reset_ip_rate_limiter

    # 1. Production secret-key baseline enforcement
    for bad_key in ("legalguard-dev-secret-key-please-change-in-production", "change-me-123456789012345678901234", "too-short"):
        try:
            validate_production_security_baseline(Settings(app_env="production", app_secret_key=bad_key))
            raise AssertionError(f"Expected weak secret {bad_key!r} to be rejected in production")
        except RuntimeError as exc:
            assert "APP_SECRET_KEY" in str(exc)

    # Strong 32+ char secret passes cleanly
    validate_production_security_baseline(
        Settings(app_env="production", app_secret_key="9f8e7d6c5b4a39281716151413121110aabbccdd")
    )

    with TestClient(app) as client:
        h_admin = _auth_headers(client, "admin", "Admin@123")

        # 2. IP-based login rate limiting (prevents credential stuffing across distinct usernames)
        orig_ip_max = settings.auth_ip_rate_limit_max
        reset_ip_rate_limiter()
        try:
            settings.auth_ip_rate_limit_max = 3
            for i in range(3):
                r = client.post("/api/auth/login", json={"username": f"probe_user_{i}", "password": "Wrong@123"})
                assert r.status_code == 401
            blocked = client.post("/api/auth/login", json={"username": "probe_user_99", "password": "Wrong@123"})
            assert blocked.status_code == 429
            assert "频繁" in blocked.json()["detail"]
        finally:
            settings.auth_ip_rate_limit_max = orig_ip_max
            reset_ip_rate_limiter()

        # 3. Upload file size limit (HTTP 413)
        orig_max_mb = settings.max_upload_mb
        try:
            settings.max_upload_mb = 1
            sets = client.get("/api/kb/rule-sets", headers=h_admin).json()
            oversized = b"A" * (1024 * 1024 + 4096)
            up = client.post(
                "/api/tasks/upload",
                headers=h_admin,
                data={"rule_set_id": sets[0]["id"], "amount_strategy": "RANGE"},
                files={"file": ("oversized_doc.txt", oversized, "text/plain")},
            )
            assert up.status_code == 413
            assert "上限" in up.json()["detail"]
        finally:
            settings.max_upload_mb = orig_max_mb

        # 4. Security & Outbound audit logs date-range filtering + CSV export
        sec_csv = client.get("/api/governance/security-logs/export-csv", headers=h_admin)
        assert sec_csv.status_code == 200
        assert sec_csv.content.startswith(b"\xef\xbb\xbf")
        assert "动作类型" in sec_csv.content.decode("utf-8-sig")

        sec_future = client.get("/api/governance/security-logs?start_date=2099-01-01", headers=h_admin)
        assert sec_future.status_code == 200
        assert sec_future.json()["total"] == 0

        out_csv = client.get("/api/governance/outbound-logs/export-csv", headers=h_admin)
        assert out_csv.status_code == 200
        assert out_csv.content.startswith(b"\xef\xbb\xbf")
        assert "模型名称" in out_csv.content.decode("utf-8-sig")

        out_future = client.get("/api/governance/outbound-logs?start_date=2099-01-01", headers=h_admin)
        assert out_future.status_code == 200
        assert out_future.json()["total"] == 0
