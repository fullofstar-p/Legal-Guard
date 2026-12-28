import zipfile
from pathlib import Path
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
    # Fabricated quote must trigger circuit breaker (<= 0.45 and downgraded to UNCERTAIN)
    score, level, adj_status, _, bd = compute_confidence(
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

        # 9. Verify outbound audit log recorded
        logs_res = client.get("/api/governance/outbound-logs")
        assert logs_res.status_code == 200
        assert len(logs_res.json()) >= 1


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
