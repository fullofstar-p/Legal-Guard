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
        # 1. Dashboard & Rule Sets
        dash = client.get("/api/tasks/dashboard")
        assert dash.status_code == 200
        assert dash.json()["kpi"]["published_rules"] >= 10

        # 2. Create task from real sample .docx
        create_res = client.post(
            "/api/tasks/from-sample",
            json={"sample_key": "purchase_contract", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

        # 3. Inspect desensitization preview
        des_res = client.get(f"/api/tasks/{task_id}/desensitization")
        assert des_res.status_code == 200
        des_data = des_res.json()
        assert len(des_data["entities"]) >= 4
        assert len(des_data["blocks"]) >= 8

        # 4. Confirm & run dual-engine audit (TestClient executes BackgroundTasks synchronously!)
        conf_res = client.post(f"/api/tasks/{task_id}/confirm-and-audit")
        assert conf_res.status_code == 200

        # 5. Inspect Review Workspace
        rev_res = client.get(f"/api/tasks/{task_id}/review")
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

        # 6. Mark one finding as FALSE_POSITIVE & save exception
        first_finding_id = rev["findings"][0]["id"]
        patch_res = client.patch(
            f"/api/tasks/{task_id}/findings/{first_finding_id}",
            json={
                "human_review_status": "FALSE_POSITIVE",
                "human_notes": "测试特批例外",
                "save_as_exception": True,
            },
        )
        assert patch_res.status_code == 200

        # 7. Export native annotated .docx and verify OpenXML comments exist!
        ann_res = client.get(f"/api/tasks/{task_id}/export/annotated-docx")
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
        rep_res = client.get(f"/api/tasks/{task_id}/export/report-docx")
        assert rep_res.status_code == 200
        tmp_rep = Path("data/exports/_test_verify_report.docx")
        tmp_rep.write_bytes(rep_res.content)
        with zipfile.ZipFile(tmp_rep, "r") as zf:
            rep_xml = zf.read("word/document.xml").decode("utf-8")
            assert "合规审查报告" in rep_xml
            assert "审查结论概览" in rep_xml
        tmp_rep.unlink(missing_ok=True)

        # 9. Verify outbound audit log recorded (paginated)
        logs_res = client.get("/api/governance/outbound-logs?page=1&page_size=5")
        assert logs_res.status_code == 200
        logs_body = logs_res.json()
        assert logs_body["total"] >= 1
        assert len(logs_body["items"]) >= 1


def test_tech_proposal_sample_audit():
    with TestClient(app) as client:
        create_res = client.post(
            "/api/tasks/from-sample",
            json={"sample_key": "tech_proposal", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

        conf_res = client.post(f"/api/tasks/{task_id}/confirm-and-audit")
        assert conf_res.status_code == 200

        rev_res = client.get(f"/api/tasks/{task_id}/review")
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
        docs_res = client.get("/api/kb/documents?page=1&page_size=5")
        assert docs_res.status_code == 200
        docs_body = docs_res.json()
        assert docs_body["total"] >= 1
        docs = docs_body["items"]
        first_chunk_id = docs[0]["chunks"][0]["id"]

        detail_res = client.get(f"/api/kb/chunks/{first_chunk_id}")
        assert detail_res.status_code == 200
        detail = detail_res.json()
        assert detail["embedding_dim"] == 128
        assert detail["char_count"] > 10
        assert len(detail["top_tokens"]) >= 1
        assert detail["total_chunks"] >= 1

        # Verify task list pagination
        tasks_res = client.get("/api/tasks?page=1&page_size=5")
        assert tasks_res.status_code == 200
        tasks_body = tasks_res.json()
        assert "items" in tasks_body and "total" in tasks_body and "total_pages" in tasks_body


def test_p0_policy_rule_extraction_batch_publish_and_re_audit():
    with TestClient(app) as client:
        # 1. Create a fresh rule set and extract rules from seeded policy doc
        rs_res = client.post(
            "/api/kb/rule-sets",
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

        docs = client.get("/api/kb/documents?page=1&page_size=5").json()["items"]
        assert len(docs) >= 1
        doc_id = docs[0]["id"]

        ext_res = client.post(
            f"/api/kb/documents/{doc_id}/extract-rules",
            json={"rule_set_id": new_rs_id, "max_rules": 10},
        )
        assert ext_res.status_code == 200
        ext_data = ext_res.json()
        assert ext_data["extracted_count"] >= 3
        assert all(r["status"] == "DRAFT" for r in ext_data["rules"])

        # 2. Batch publish all extracted drafts
        pub_res = client.post(
            f"/api/kb/rule-sets/{new_rs_id}/rules/batch-publish",
            json={},
        )
        assert pub_res.status_code == 200
        assert pub_res.json()["published_count"] == ext_data["extracted_count"]

        # 3. Verify re-audit endpoint works cleanly on an existing approved task
        tasks = client.get("/api/tasks?page=1&page_size=5").json()["items"]
        completed_task = next((t for t in tasks if t["status"] == "COMPLETED"), None)
        assert completed_task is not None
        re_res = client.post(f"/api/tasks/{completed_task['id']}/re-audit")
        assert re_res.status_code == 200
        rev_after = client.get(f"/api/tasks/{completed_task['id']}/review")
        assert rev_after.status_code == 200
        assert rev_after.json()["task"]["status"] == "COMPLETED"

        # 4. Verify batch delete endpoints (rules, sensitive terms, tasks)
        rule_ids = [r["id"] for r in ext_data["rules"][:2]]
        bd_rules = client.post("/api/kb/rules/batch-delete", json={"ids": rule_ids})
        assert bd_rules.status_code == 200
        assert bd_rules.json()["deleted_count"] == len(rule_ids)

        t1 = client.post("/api/governance/sensitive-terms", json={"term": "批量测试词A", "entity_type": "CUSTOM", "is_whitelist": False}).json()["id"]
        t2 = client.post("/api/governance/sensitive-terms", json={"term": "批量测试词B", "entity_type": "CUSTOM", "is_whitelist": False}).json()["id"]
        bd_terms = client.post("/api/governance/sensitive-terms/batch-delete", json={"ids": [t1, t2]})
        assert bd_terms.status_code == 200
        assert bd_terms.json()["deleted_count"] == 2

        bd_tasks = client.post("/api/tasks/batch-delete", json={"ids": [completed_task["id"]]})
        assert bd_tasks.status_code == 200
        assert bd_tasks.json()["deleted_count"] == 1


def test_phase2_pptx_exports_csv_import_and_rbac_governance():
    with TestClient(app) as client:
        # 1. End-to-end PPTX slide deck sample audit
        create_res = client.post(
            "/api/tasks/from-sample",
            json={"sample_key": "bidding_pptx", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

        des = client.get(f"/api/tasks/{task_id}/desensitization").json()
        assert any(b["block_type"] == "table" for b in des["blocks"])
        assert any("AGPL-3.0" in b["raw_text"] for b in des["blocks"])

        assert client.post(f"/api/tasks/{task_id}/confirm-and-audit").status_code == 200
        rev = client.get(f"/api/tasks/{task_id}/review").json()
        assert rev["task"]["status"] == "COMPLETED"
        assert rev["counts"]["non_compliant"] >= 2

        # 2. One-click accept high-confidence + HTML-to-PDF report + Excel CSV ledger
        acc = client.post(f"/api/tasks/{task_id}/findings/accept-high-confidence")
        assert acc.status_code == 200
        assert acc.json()["accepted_count"] >= 1

        html_rep = client.get(f"/api/tasks/{task_id}/export/report-html")
        assert html_rep.status_code == 200
        assert "打印 / 另存为 PDF" in html_rep.text
        assert "AGPL-3.0" in html_rep.text
        assert "智慧云底座招投标演示方案_样本.pptx" in html_rep.text

        csv_rep = client.get(f"/api/tasks/{task_id}/export/findings-csv")
        assert csv_rep.status_code == 200
        assert csv_rep.content.startswith(b"\xef\xbb\xbf")
        assert "规则编号" in csv_rep.content.decode("utf-8-sig")

        # 3. RuleSet CSV export -> import round-trip into a fresh RuleSet
        sets = client.get("/api/kb/rule-sets").json()
        src_rs_id = sets[0]["id"]
        exp_csv = client.get(f"/api/kb/rule-sets/{src_rs_id}/export-csv")
        assert exp_csv.status_code == 200

        dst_rs_id = client.post(
            "/api/kb/rule-sets",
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
            files={"file": ("rules.csv", exp_csv.content, "text/csv")},
        )
        assert imp_res.status_code == 200
        assert imp_res.json()["imported_count"] >= 5

        # 4. LLM connection test & Auto-purge status & RBAC user admin
        ping = client.post("/api/governance/settings/test-connection", json={})
        assert ping.status_code == 200
        assert ping.json()["ok"] is False

        # Non-admin forbidden from creating users
        forbid = client.post(
            "/api/governance/users",
            headers={"X-User": "legal"},
            json={"username": "u_test", "display_name": "测试员", "role": "BUSINESS", "department": "研发部"},
        )
        assert forbid.status_code == 403

        # Admin can create, update role, and delete user
        created_u = client.post(
            "/api/governance/users",
            headers={"X-User": "admin"},
            json={"username": "u_test", "display_name": "测试员", "role": "BUSINESS", "department": "研发部"},
        )
        assert created_u.status_code == 200
        uid = created_u.json()["id"]
        assert client.patch(
            f"/api/governance/users/{uid}",
            headers={"X-User": "admin"},
            json={"role": "LEGAL"},
        ).status_code == 200
        assert client.delete(
            f"/api/governance/users/{uid}",
            headers={"X-User": "admin"},
        ).status_code == 200

        # Purge updates last_purge_at metadata
        assert client.post("/api/governance/purge-expired").status_code == 200
        st = client.get("/api/governance/settings").json()
        assert st["last_purge_at"] is not None
        assert "ocr_capabilities" in st
