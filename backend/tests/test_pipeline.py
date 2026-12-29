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
from app.services.xlsx_xml import write_simple_xlsx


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

        # 2. Create task from real sample .docx
        create_res = client.post(
            "/api/tasks/from-sample",
            headers=h_legal,
            json={"sample_key": "purchase_contract", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

        # 3. Inspect desensitization preview
        des_res = client.get(f"/api/tasks/{task_id}/desensitization", headers=h_legal)
        assert des_res.status_code == 200
        des_data = des_res.json()
        assert len(des_data["entities"]) >= 4
        assert len(des_data["blocks"]) >= 8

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

        # 6. Mark one finding as FALSE_POSITIVE & save exception
        first_finding_id = rev["findings"][0]["id"]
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
        create_res = client.post(
            "/api/tasks/from-sample",
            headers=h_legal,
            json={"sample_key": "tech_proposal", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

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

        # 1. End-to-end PPTX slide deck sample audit
        create_res = client.post(
            "/api/tasks/from-sample",
            headers=h_legal,
            json={"sample_key": "bidding_pptx", "amount_strategy": "RANGE"},
        )
        assert create_res.status_code == 200
        task_id = create_res.json()["task_id"]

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
        legal_task_id = client.post(
            "/api/tasks/from-sample",
            headers=h_legal,
            json={"sample_key": "purchase_contract"},
        ).json()["task_id"]
        assert client.post(f"/api/tasks/{legal_task_id}/confirm-and-audit", headers=h_legal).status_code == 200

        assert client.get(f"/api/tasks/{legal_task_id}/desensitization", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/status", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/review", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/report-html", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/findings-csv", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/report-docx", headers=h_biz).status_code == 403
        assert client.get(f"/api/tasks/{legal_task_id}/export/annotated-docx", headers=h_biz).status_code == 403
        assert client.delete(f"/api/tasks/{legal_task_id}", headers=h_biz).status_code == 403

        # BUSINESS CAN create, review, and export their own task
        biz_task_id = client.post(
            "/api/tasks/from-sample",
            headers=h_biz,
            json={"sample_key": "purchase_contract"},
        ).json()["task_id"]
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
        staff_task_id = client.post(
            "/api/tasks/from-sample",
            headers=h_staff,
            json={"sample_key": "purchase_contract"},
        ).json()["task_id"]
        other_dept_task_id = client.post(
            "/api/tasks/from-sample",
            headers=h_legal,
            json={"sample_key": "purchase_contract"},
        ).json()["task_id"]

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
