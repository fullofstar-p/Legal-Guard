import { useCallback, useEffect, useState } from 'react';
import {
  BookOpen,
  Check,
  CheckCheck,
  ChevronLeft,
  ChevronRight,
  Copy,
  Cpu,
  Download,
  Edit3,
  Eye,
  FileSpreadsheet,
  FileUp,
  FolderPlus,
  Layers,
  Link2,
  Loader2,
  Plus,
  RefreshCw,
  Save,
  Search,
  Sparkles,
  Tags,
  Trash2,
  Wand2,
  X,
} from 'lucide-react';
import { api, downloadAuthedFile } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { Pagination } from '../components/Pagination';
import type {
  ComplianceRule,
  DocTypeItem,
  KBChunkDetail,
  KBDocumentItem,
  RuleSet,
  UserInfo,
  XlsxPreviewResponse,
} from '../types';

interface KnowledgeBasePageProps {
  ruleSets: RuleSet[];
  docTypes: DocTypeItem[];
  currentUser: UserInfo | null;
  onRuleSetsChanged: () => void;
}

const CHECK_TYPE_LABEL: Record<string, string> = {
  THRESHOLD_CHECK: '阈值校验',
  MANDATORY_PRESENCE: '必备项检查',
  SEMANTIC_RISK: '语义风险',
};

const SEV_BADGE: Record<string, string> = {
  HIGH: 'bg-rose-50 text-rose-700 border-rose-200',
  MEDIUM: 'bg-amber-50 text-amber-700 border-amber-200',
  LOW: 'bg-slate-100 text-slate-700 border-slate-200',
};

export function KnowledgeBasePage({
  ruleSets,
  docTypes,
  currentUser,
  onRuleSetsChanged,
}: KnowledgeBasePageProps) {
  const docTypeLabel = (code: string) =>
    docTypes.find((d) => d.code === code)?.name || code;
  const { notify, confirm } = useFeedback();
  const [tab, setTab] = useState<'checklist' | 'rag' | 'exceptions'>('checklist');
  const [selectedSetId, setSelectedSetId] = useState<string>('');

  // Tab 1: Paginated Rules
  const [rules, setRules] = useState<ComplianceRule[]>([]);
  const [rulePage, setRulePage] = useState(1);
  const [rulePageSize, setRulePageSize] = useState(10);
  const [ruleTotal, setRuleTotal] = useState(0);
  const [ruleTotalPages, setRuleTotalPages] = useState(1);
  const [ruleKeyword, setRuleKeyword] = useState('');
  const [selectedRuleIds, setSelectedRuleIds] = useState<string[]>([]);

  // Tab 2: Master-Detail Policy Documents + Active Document Chunks Pagination
  const [kbDocs, setKbDocs] = useState<KBDocumentItem[]>([]);
  const [selectedDocId, setSelectedDocId] = useState<string>('');
  const [docPage, setDocPage] = useState(1);
  const [docPageSize] = useState(6);
  const [docTotal, setDocTotal] = useState(0);
  const [docTotalPages, setDocTotalPages] = useState(1);
  const [docKeyword, setDocKeyword] = useState('');
  const [chunkFilter, setChunkFilter] = useState('');
  const [chunkPage, setChunkPage] = useState(1);
  const [chunkPageSize, setChunkPageSize] = useState(10);
  const [selectedDocIds, setSelectedDocIds] = useState<string[]>([]);
  const [selectedChunkIds, setSelectedChunkIds] = useState<string[]>([]);

  // Tab 3: Paginated Exceptions
  const [exceptions, setExceptions] = useState<
    Array<{
      id: string;
      rule_code: string;
      rule_title: string;
      quoted_text: string;
      reason: string;
      created_by: string;
      created_at: string | null;
    }>
  >([]);
  const [excPage, setExcPage] = useState(1);
  const [excPageSize, setExcPageSize] = useState(10);
  const [excTotal, setExcTotal] = useState(0);
  const [excTotalPages, setExcTotalPages] = useState(1);
  const [excKeyword, setExcKeyword] = useState('');
  const [selectedExcIds, setSelectedExcIds] = useState<string[]>([]);

  // Chunk Detail Slide-over Drawer state
  const [activeChunkId, setActiveChunkId] = useState<string | null>(null);
  const [chunkDetail, setChunkDetail] = useState<KBChunkDetail | null>(null);
  const [chunkLoading, setChunkLoading] = useState(false);
  const [editingChunk, setEditingChunk] = useState(false);
  const [editSection, setEditSection] = useState('');
  const [editContent, setEditContent] = useState('');
  const [savingChunk, setSavingChunk] = useState(false);
  const [showVectorRaw, setShowVectorRaw] = useState(false);
  const [copiedChunk, setCopiedChunk] = useState(false);

  // Hybrid Search Tester
  const [searchQuery, setSearchQuery] = useState('');
  const [searchResults, setSearchResults] = useState<
    Array<{
      chunk_id: string;
      document_title: string;
      section_title: string;
      content: string;
      score: number;
    }>
  >([]);
  const [uploadingKB, setUploadingKB] = useState(false);

  // Create / Edit Rule Modal
  const [showRuleModal, setShowRuleModal] = useState(false);
  const [editingRuleId, setEditingRuleId] = useState<string | null>(null);
  const [ruleForm, setRuleForm] = useState({
    rule_code: 'CUS-001',
    title: '',
    category: '通用条款',
    check_type: 'SEMANTIC_RISK',
    default_severity: 'HIGH',
    standard_desc: '',
    redline_desc: '',
    legal_source: '',
    source_type: '',
    owner_department: '',
    keywords: '',
  });

  // Multi-Sheet Excel (.xlsx) Compliance Library Import Wizard state
  const [xlsxLoading, setXlsxLoading] = useState(false);
  const [xlsxPreview, setXlsxPreview] = useState<XlsxPreviewResponse | null>(null);
  const [xlsxSelectedSheets, setXlsxSelectedSheets] = useState<string[]>([]);
  const [xlsxActiveSheet, setXlsxActiveSheet] = useState<string>('');
  const [xlsxMode, setXlsxMode] = useState<'PER_SHEET' | 'MERGE'>('PER_SHEET');
  const [xlsxTargetSetId, setXlsxTargetSetId] = useState<string>('');
  const [xlsxDocType, setXlsxDocType] = useState<string>('PURCHASE');
  const [xlsxPartyStance, setXlsxPartyStance] = useState<string>('NEUTRAL');
  const [xlsxMapping, setXlsxMapping] = useState<Record<string, number | null>>({});
  const [xlsxAlsoRag, setXlsxAlsoRag] = useState<boolean>(true);
  const [xlsxCommitting, setXlsxCommitting] = useState<boolean>(false);
  const [reindexingKB, setReindexingKB] = useState<boolean>(false);

  // Create / Edit Rule Set Modal
  const [showRuleSetModal, setShowRuleSetModal] = useState(false);
  const [editingRuleSetId, setEditingRuleSetId] = useState<string | null>(null);
  const [ruleSetForm, setRuleSetForm] = useState({
    name: '',
    description: '',
    doc_type: 'PURCHASE',
    party_stance: 'PARTY_A',
    version: 'v1.0',
    is_active: true,
  });

  // Document Types CRUD Modal state
  const [showDocTypeModal, setShowDocTypeModal] = useState(false);
  const [editingDocTypeId, setEditingDocTypeId] = useState<string | null>(null);
  const [docTypeKeyword, setDocTypeKeyword] = useState('');
  const [docTypeForm, setDocTypeForm] = useState({
    code: '',
    name: '',
    description: '',
    sort_order: 0,
  });

  // Extract Rules from Policy Doc Modal
  const [extractDoc, setExtractDoc] = useState<KBDocumentItem | null>(null);
  const [extractTargetSetId, setExtractTargetSetId] = useState<string>('');
  const [extractMaxRules, setExtractMaxRules] = useState<number>(12);
  const [extracting, setExtracting] = useState(false);

  const canEdit =
    currentUser?.role === 'ADMIN' ||
    Boolean(currentUser?.permissions?.includes('kb:write'));

  useEffect(() => {
    if (ruleSets.length > 0 && !selectedSetId) {
      setSelectedSetId(ruleSets[0].id);
    }
  }, [ruleSets, selectedSetId]);

  const loadRules = useCallback(async () => {
    if (!selectedSetId) return;
    try {
      const res = await api.listRules(selectedSetId, {
        page: rulePage,
        page_size: rulePageSize,
        keyword: ruleKeyword.trim() || undefined,
      });
      setRules(res.items);
      setRuleTotal(res.total);
      setRuleTotalPages(res.total_pages);
      if (res.page !== rulePage) setRulePage(res.page);
    } catch (err) {
      notify('error', '加载规则清单失败', err instanceof Error ? err.message : undefined);
    }
  }, [selectedSetId, rulePage, rulePageSize, ruleKeyword, notify]);

  const loadKBDocs = useCallback(async () => {
    try {
      const res = await api.listKBDocuments({
        page: docPage,
        page_size: docPageSize,
        keyword: docKeyword.trim() || undefined,
      });
      setKbDocs(res.items);
      setDocTotal(res.total);
      setDocTotalPages(res.total_pages);
      if (res.page !== docPage) setDocPage(res.page);
      setSelectedDocId((prev) => {
        if (prev && res.items.some((d) => d.id === prev)) return prev;
        return res.items[0]?.id || '';
      });
    } catch (err) {
      notify('error', '加载制度向量库失败', err instanceof Error ? err.message : undefined);
    }
  }, [docPage, docPageSize, docKeyword, notify]);

  const loadExceptions = useCallback(async () => {
    try {
      const res = await api.listExceptions({
        page: excPage,
        page_size: excPageSize,
        keyword: excKeyword.trim() || undefined,
      });
      setExceptions(res.items);
      setExcTotal(res.total);
      setExcTotalPages(res.total_pages);
      if (res.page !== excPage) setExcPage(res.page);
    } catch (err) {
      notify('error', '加载例外案例失败', err instanceof Error ? err.message : undefined);
    }
  }, [excPage, excPageSize, excKeyword, notify]);

  useEffect(() => {
    if (tab === 'checklist') loadRules();
  }, [tab, loadRules]);

  useEffect(() => {
    if (tab === 'rag') loadKBDocs();
  }, [tab, loadKBDocs]);

  useEffect(() => {
    if (tab === 'exceptions') loadExceptions();
  }, [tab, loadExceptions]);

  const openChunkDetail = async (chunkId: string) => {
    setActiveChunkId(chunkId);
    setChunkLoading(true);
    setEditingChunk(false);
    setShowVectorRaw(false);
    setCopiedChunk(false);
    try {
      const detail = await api.getKBChunkDetail(chunkId);
      setChunkDetail(detail);
      setEditSection(detail.section_title);
      setEditContent(detail.content);
    } catch (err) {
      notify('error', '加载切片详情失败', err instanceof Error ? err.message : undefined);
      setActiveChunkId(null);
    } finally {
      setChunkLoading(false);
    }
  };

  const closeChunkDrawer = () => {
    setActiveChunkId(null);
    setChunkDetail(null);
    setEditingChunk(false);
  };

  const handleSaveChunkEdit = async () => {
    if (!chunkDetail || !editContent.trim()) {
      notify('warning', '切片正文不能为空');
      return;
    }
    setSavingChunk(true);
    try {
      const updated = await api.updateKBChunk(chunkDetail.id, {
        section_title: editSection,
        content: editContent,
      });
      setChunkDetail(updated);
      setEditingChunk(false);
      await loadKBDocs();
      if (searchQuery.trim()) {
        const refreshed = await api.searchKB(searchQuery, 5);
        setSearchResults(refreshed);
      }
      notify('success', '切片更新成功', '已在本地自动重新计算向量索引');
    } catch (err) {
      notify('error', '保存切片失败', err instanceof Error ? err.message : undefined);
    } finally {
      setSavingChunk(false);
    }
  };

  const handleDeleteChunk = async (chunkId: string) => {
    const ok = await confirm({
      title: '确认删除此向量切片？',
      description: '删除后该切片将从本地向量检索库中移除，不再参与 RAG 兜底审查召回。',
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;

    const nextId = chunkDetail?.next_chunk?.id || chunkDetail?.prev_chunk?.id || null;
    try {
      await api.deleteKBChunk(chunkId);
      await loadKBDocs();
      if (searchQuery.trim()) {
        const refreshed = await api.searchKB(searchQuery, 5);
        setSearchResults(refreshed);
      }
      notify('success', '切片已删除');
      if (nextId) {
        openChunkDetail(nextId);
      } else {
        closeChunkDrawer();
      }
    } catch (err) {
      notify('error', '删除切片失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteKBDocument = async (doc: KBDocumentItem) => {
    const ok = await confirm({
      title: '确认删除整份制度文档？',
      description: `将永久删除《${doc.title}》及其全部 ${doc.chunk_count} 个本地向量切片，此操作不可恢复。`,
      confirmText: '确认删除文档',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteKBDocument(doc.id);
      if (chunkDetail?.kb_document_id === doc.id) {
        closeChunkDrawer();
      }
      await loadKBDocs();
      notify('success', '制度文档已删除', `已移除《${doc.title}》及全部切片`);
    } catch (err) {
      notify('error', '删除制度文档失败', err instanceof Error ? err.message : undefined);
    }
  };

  const openCreateRuleModal = () => {
    setEditingRuleId(null);
    setRuleForm({
      rule_code: `CUS-${String(ruleTotal + 1).padStart(3, '0')}`,
      title: '',
      category: '通用条款',
      check_type: 'SEMANTIC_RISK',
      default_severity: 'HIGH',
      standard_desc: '',
      redline_desc: '',
      legal_source: '',
      source_type: '',
      owner_department: '',
      keywords: '',
    });
    setShowRuleModal(true);
  };

  const openEditRuleModal = (r: ComplianceRule) => {
    setEditingRuleId(r.id);
    setRuleForm({
      rule_code: r.rule_code,
      title: r.title,
      category: r.category,
      check_type: r.check_type,
      default_severity: r.default_severity,
      standard_desc: r.standard_desc,
      redline_desc: r.redline_desc,
      legal_source: r.legal_source || '',
      source_type: r.source_type || '',
      owner_department: r.owner_department || '',
      keywords: (r.keywords || []).join(', '),
    });
    setShowRuleModal(true);
  };

  const handleSubmitRule = async () => {
    if (!selectedSetId || !ruleForm.title.trim() || !ruleForm.standard_desc.trim()) {
      notify('warning', '请补全必填项', '规则标题与合规标准描述不能为空');
      return;
    }
    const kwList = ruleForm.keywords
      .split(/[,，\s]+/)
      .map((s) => s.trim())
      .filter(Boolean);

    try {
      if (editingRuleId) {
        await api.updateRule(editingRuleId, {
          ...ruleForm,
          keywords: kwList,
        });
        notify('success', '审查规则已更新', `${ruleForm.rule_code} ${ruleForm.title}`);
      } else {
        await api.createRule(selectedSetId, {
          ...ruleForm,
          keywords: kwList,
          status: 'PUBLISHED',
        });
        notify('success', '新审查规则已发布生效', `${ruleForm.rule_code} ${ruleForm.title}`);
      }
      setShowRuleModal(false);
      await loadRules();
      onRuleSetsChanged();
    } catch (err) {
      notify('error', editingRuleId ? '更新规则失败' : '创建规则失败', err instanceof Error ? err.message : undefined);
    }
  };

  const openCreateRuleSetModal = () => {
    setEditingRuleSetId(null);
    setRuleSetForm({
      name: '',
      description: '',
      doc_type: docTypes[0]?.code || 'PURCHASE',
      party_stance: 'PARTY_A',
      version: 'v1.0',
      is_active: true,
    });
    setShowRuleSetModal(true);
  };

  const resetDocTypeForm = () => {
    setEditingDocTypeId(null);
    setDocTypeForm({
      code: '',
      name: '',
      description: '',
      sort_order: docTypes.length + 1,
    });
  };

  const handleSubmitDocType = async () => {
    if (!docTypeForm.code.trim() || !docTypeForm.name.trim()) {
      notify('warning', '请填写文档类型编码与显示名称');
      return;
    }
    try {
      if (editingDocTypeId) {
        await api.updateDocType(editingDocTypeId, {
          code: docTypeForm.code.trim(),
          name: docTypeForm.name.trim(),
          description: docTypeForm.description.trim(),
          sort_order: Number(docTypeForm.sort_order) || 0,
        });
        notify('success', `文档类型「${docTypeForm.name.trim()}」已更新`);
      } else {
        await api.createDocType({
          code: docTypeForm.code.trim(),
          name: docTypeForm.name.trim(),
          description: docTypeForm.description.trim(),
          sort_order: Number(docTypeForm.sort_order) || 0,
        });
        notify('success', `文档类型「${docTypeForm.name.trim()}」已新增`);
      }
      resetDocTypeForm();
      onRuleSetsChanged();
    } catch (err) {
      notify(
        'error',
        editingDocTypeId ? '更新文档类型失败' : '新增文档类型失败',
        err instanceof Error ? err.message : undefined
      );
    }
  };

  const handleDeleteDocType = async (dt: DocTypeItem) => {
    const ok = await confirm({
      title: `确认删除文档类型「${dt.name} (${dt.code})」？`,
      description: '仅未关联审查清单与历史审查任务的文档类型可直接删除，此操作不可恢复。',
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteDocType(dt.id);
      if (editingDocTypeId === dt.id) resetDocTypeForm();
      onRuleSetsChanged();
      notify('success', `已删除文档类型「${dt.name}」`);
    } catch (err) {
      notify('error', '删除文档类型失败', err instanceof Error ? err.message : undefined);
    }
  };

  const openEditRuleSetModal = (rs: RuleSet) => {
    setEditingRuleSetId(rs.id);
    setRuleSetForm({
      name: rs.name,
      description: rs.description || '',
      doc_type: rs.doc_type,
      party_stance: rs.party_stance,
      version: rs.version || 'v1.0',
      is_active: rs.is_active,
    });
    setShowRuleSetModal(true);
  };

  const handleSubmitRuleSet = async () => {
    if (!ruleSetForm.name.trim()) {
      notify('warning', '请填写审查清单名称');
      return;
    }
    try {
      if (editingRuleSetId) {
        const updated = await api.updateRuleSet(editingRuleSetId, ruleSetForm);
        setShowRuleSetModal(false);
        setEditingRuleSetId(null);
        onRuleSetsChanged();
        notify('success', '审查清单已更新', `「${updated.name}」修改已保存`);
      } else {
        const created = await api.createRuleSet(ruleSetForm);
        setShowRuleSetModal(false);
        onRuleSetsChanged();
        setSelectedSetId(created.id);
        setRulePage(1);
        notify('success', '新审查清单创建成功', `已切换到「${created.name}」`);
      }
    } catch (err) {
      notify(
        'error',
        editingRuleSetId ? '更新审查清单失败' : '创建审查清单失败',
        err instanceof Error ? err.message : undefined
      );
    }
  };

  const handleToggleRuleSetActive = async (rs: RuleSet) => {
    const nextActive = !rs.is_active;
    const ok = await confirm({
      title: nextActive ? `确认启用审查清单「${rs.name}」？` : `确认停用审查清单「${rs.name}」？`,
      description: nextActive
        ? '启用后，该审查清单将在审查工作台恢复可选。'
        : '停用后，新建审查任务时将不再默认展示此清单（已有历史审查记录不受影响）。',
      confirmText: nextActive ? '确认启用' : '确认停用',
      variant: nextActive ? 'primary' : 'danger',
    });
    if (!ok) return;
    try {
      await api.updateRuleSet(rs.id, { is_active: nextActive });
      onRuleSetsChanged();
      notify('success', nextActive ? `清单「${rs.name}」已启用` : `清单「${rs.name}」已停用`);
    } catch (err) {
      notify('error', '切换清单状态失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteRuleSet = async (rs: RuleSet) => {
    const ok = await confirm({
      title: `确认删除审查清单「${rs.name}」？`,
      description: `将永久删除该审查清单及其包含的全部 ${rs.rule_count} 条结构化规则与例外案例，此操作不可恢复。`,
      confirmText: '确认删除清单',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteRuleSet(rs.id);
      if (selectedSetId === rs.id) {
        const nextSet = ruleSets.find((item) => item.id !== rs.id);
        setSelectedSetId(nextSet?.id || '');
        setRulePage(1);
        setSelectedRuleIds([]);
      }
      onRuleSetsChanged();
      notify('success', '审查清单已删除', rs.name);
    } catch (err) {
      notify('error', '删除审查清单失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleToggleRuleStatus = async (r: ComplianceRule) => {
    const next = r.status === 'PUBLISHED' ? 'DRAFT' : 'PUBLISHED';
    const ok = await confirm({
      title:
        next === 'PUBLISHED'
          ? `确认发布启用规则「${r.rule_code} ${r.title}」？`
          : `确认停用规则「${r.rule_code} ${r.title}」并转为草稿？`,
      description:
        next === 'PUBLISHED'
          ? '发布后，该规则将立即纳入后续合同与方案的合规审查核查范围。'
          : '转为草稿/停用后，后续合规审查将暂时跳过此条规则，可随时重新发布启用。',
      confirmText: next === 'PUBLISHED' ? '确认发布启用' : '确认停用',
      variant: next === 'PUBLISHED' ? 'primary' : 'danger',
    });
    if (!ok) return;
    try {
      await api.updateRule(r.id, { status: next });
      await loadRules();
      onRuleSetsChanged();
      notify(
        'info',
        next === 'PUBLISHED' ? `规则 ${r.rule_code} 已发布启用` : `规则 ${r.rule_code} 已停用转为草稿`
      );
    } catch (err) {
      notify('error', '切换规则状态失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchPublishDrafts = async () => {
    const activeSet = ruleSets.find((r) => r.id === selectedSetId);
    const draftCnt = activeSet?.draft_count ?? 0;
    if (!activeSet || draftCnt <= 0) return;

    const ok = await confirm({
      title: `一键发布全部 ${draftCnt} 条规则草稿？`,
      description: `发布后，这些规则将立即在「${activeSet.name}」的后续合规审查中生效。你也可以先逐条编辑或删除不需要的草稿。`,
      confirmText: '确认批量发布',
      variant: 'primary',
    });
    if (!ok) return;

    try {
      const res = await api.batchPublishRules(activeSet.id);
      await loadRules();
      onRuleSetsChanged();
      notify('success', `已批量发布 ${res.published_count} 条审查规则`, `已归属至「${activeSet.name}」`);
    } catch (err) {
      notify('error', '批量发布失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleOpenExtractModal = (doc: KBDocumentItem) => {
    setExtractDoc(doc);
    setExtractTargetSetId(selectedSetId || ruleSets[0]?.id || '');
    setExtractMaxRules(12);
  };

  const handleRunExtractRules = async () => {
    if (!extractDoc || !extractTargetSetId) {
      notify('warning', '请选择目标规则集');
      return;
    }
    setExtracting(true);
    try {
      const res = await api.extractRulesFromDocument(
        extractDoc.id,
        extractTargetSetId,
        extractMaxRules
      );
      setExtractDoc(null);
      onRuleSetsChanged();
      setSelectedSetId(extractTargetSetId);
      setRulePage(1);
      setTab('checklist');
      if (res.extracted_count > 0) {
        notify(
          'success',
          `成功提炼 ${res.extracted_count} 条规则草稿`,
          `已写入「${res.rule_set_name}」（${res.mode === 'LIVE_LLM' ? '外部大模型提炼' : '本地规则解析提炼'}），请审核后一键发布`
        );
      } else {
        notify('info', '未发现新增可提炼规则', '该制度的核心约束条文可能已在目标规则集中存在');
      }
    } catch (err) {
      notify('error', 'AI 提炼规则失败', err instanceof Error ? err.message : undefined);
    } finally {
      setExtracting(false);
    }
  };

  const handleDeleteRule = async (r: ComplianceRule) => {
    const ok = await confirm({
      title: '确认删除合规规则？',
      description: `将删除规则「${r.rule_code} ${r.title}」及其关联的例外案例，后续审查不再核查该条规则。`,
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteRule(r.id);
      setSelectedRuleIds((prev) => prev.filter((id) => id !== r.id));
      await loadRules();
      onRuleSetsChanged();
      notify('success', '规则已删除', `${r.rule_code} ${r.title}`);
    } catch (err) {
      notify('error', '删除规则失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchDeleteRules = async () => {
    if (selectedRuleIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量删除选中的 ${selectedRuleIds.length} 条规则？`,
      description: '删除后这些规则及其关联的例外案例将永久移除，不再参与合规审查。',
      confirmText: `确认删除 (${selectedRuleIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteRules(selectedRuleIds);
      setSelectedRuleIds([]);
      await loadRules();
      onRuleSetsChanged();
      notify('success', `已批量删除 ${res.deleted_count} 条审查规则`);
    } catch (err) {
      notify('error', '批量删除规则失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchDeleteDocs = async () => {
    if (selectedDocIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量删除选中的 ${selectedDocIds.length} 份制度文档？`,
      description: '将永久删除所选制度文档及其全部本地向量切片，此操作不可恢复。',
      confirmText: `确认删除 (${selectedDocIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteKBDocuments(selectedDocIds);
      if (chunkDetail && selectedDocIds.includes(chunkDetail.kb_document_id)) {
        closeChunkDrawer();
      }
      setSelectedDocIds([]);
      await loadKBDocs();
      notify('success', `已批量删除 ${res.deleted_count} 份制度文档及对应切片`);
    } catch (err) {
      notify('error', '批量删除制度文档失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchDeleteSelectedChunks = async () => {
    if (selectedChunkIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量删除选中的 ${selectedChunkIds.length} 个向量切片？`,
      description: '删除后这些切片将从本地向量检索库中永久移除，不再参与 RAG 兜底召回。',
      confirmText: `确认删除 (${selectedChunkIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteKBChunks(selectedChunkIds);
      if (chunkDetail && selectedChunkIds.includes(chunkDetail.id)) {
        closeChunkDrawer();
      }
      setSelectedChunkIds([]);
      await loadKBDocs();
      notify('success', `已批量删除 ${res.deleted_count} 个本地切片`);
    } catch (err) {
      notify('error', '批量删除切片失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchDeleteExceptions = async () => {
    if (selectedExcIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量移除选中的 ${selectedExcIds.length} 条例外案例？`,
      description: '移除后，对应规则在后续审查中将不再注入这些例外提示。',
      confirmText: `确认移除 (${selectedExcIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteExceptions(selectedExcIds);
      setSelectedExcIds([]);
      await loadExceptions();
      notify('success', `已批量移除 ${res.deleted_count} 条例外案例`);
    } catch (err) {
      notify('error', '批量移除例外案例失败', err instanceof Error ? err.message : undefined);
    }
  };

  const allRulesOnPageSelected =
    rules.length > 0 && rules.every((r) => selectedRuleIds.includes(r.id));
  const toggleAllRulesOnPage = () => {
    if (allRulesOnPageSelected) {
      const pageSet = new Set(rules.map((r) => r.id));
      setSelectedRuleIds((prev) => prev.filter((id) => !pageSet.has(id)));
    } else {
      setSelectedRuleIds((prev) => Array.from(new Set([...prev, ...rules.map((r) => r.id)])));
    }
  };

  const allExcsOnPageSelected =
    exceptions.length > 0 && exceptions.every((e) => selectedExcIds.includes(e.id));
  const toggleAllExcsOnPage = () => {
    if (allExcsOnPageSelected) {
      const pageSet = new Set(exceptions.map((e) => e.id));
      setSelectedExcIds((prev) => prev.filter((id) => !pageSet.has(id)));
    } else {
      setSelectedExcIds((prev) => Array.from(new Set([...prev, ...exceptions.map((e) => e.id)])));
    }
  };

  const handleImportRulesCSV = async (file: File) => {
    if (!selectedSetId) return;
    try {
      const res = await api.importRuleSetCSV(selectedSetId, file);
      setRulePage(1);
      await loadRules();
      onRuleSetsChanged();
      notify(
        'success',
        `CSV 批量导入完成：新增 ${res.imported_count} 条规则`,
        res.skipped_count > 0 ? `已跳过 ${res.skipped_count} 条重复或格式不完整的行` : undefined
      );
    } catch (err) {
      notify('error', 'CSV 导入失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleSelectXlsxFile = async (file: File) => {
    setXlsxLoading(true);
    try {
      const prev = await api.previewXlsxImport(file);
      setXlsxPreview(prev);
      setXlsxSelectedSheets(prev.sheets.map((s) => s.name));
      setXlsxActiveSheet(prev.sheets[0]?.name || '');
      setXlsxMapping(prev.suggested_mapping || {});
      setXlsxMode(prev.sheet_count > 1 ? 'PER_SHEET' : 'PER_SHEET');
      setXlsxTargetSetId(selectedSetId || ruleSets[0]?.id || '');
      setXlsxAlsoRag(true);
      notify(
        'info',
        `已解析 Excel 工作簿（${prev.sheet_count} 个 Sheet · 共 ${prev.total_rows} 行）`,
        '请核对自动识别的字段映射并确认导入'
      );
    } catch (err) {
      notify('error', 'Excel 合规库解析失败', err instanceof Error ? err.message : undefined);
    } finally {
      setXlsxLoading(false);
    }
  };

  const handleCommitXlsxImport = async () => {
    if (!xlsxPreview) return;
    if (xlsxSelectedSheets.length === 0) {
      notify('warning', '请至少勾选一个要导入的 Sheet');
      return;
    }
    setXlsxCommitting(true);
    try {
      const res = await api.commitXlsxImport({
        temp_file_id: xlsxPreview.temp_file_id,
        mode: xlsxMode,
        selected_sheets: xlsxSelectedSheets,
        target_rule_set_id: xlsxMode === 'MERGE' ? xlsxTargetSetId : null,
        doc_type: xlsxDocType,
        party_stance: xlsxPartyStance,
        column_mapping: xlsxMapping,
        also_index_to_rag: xlsxAlsoRag,
      });
      setXlsxPreview(null);
      onRuleSetsChanged();
      if (res.created_rule_sets.length > 0) {
        setSelectedSetId(res.created_rule_sets[0].id);
        setRulePage(1);
      }
      await loadRules();
      if (xlsxAlsoRag) {
        await loadKBDocs();
      }
      notify(
        'success',
        `Excel 合规库导入完成：新增 ${res.imported_rules} 条合规义务`,
        `创建 ${res.created_rule_sets.length} 个业务领域规则集，写入 ${res.created_kb_chunks} 个向量切片（引擎：${res.embedding_provider}）`
      );
    } catch (err) {
      notify('error', 'Excel 合规库导入失败', err instanceof Error ? err.message : undefined);
    } finally {
      setXlsxCommitting(false);
    }
  };

  const handleReindexKB = async () => {
    setReindexingKB(true);
    try {
      const res = await api.reindexEmbeddings();
      await loadKBDocs();
      notify(
        'success',
        `全库向量索引重建完成（${res.dim} 维）`,
        `已使用 ${res.model} 重算 ${res.reindexed_chunks} 个切片和 ${res.reindexed_rules} 条规则`
      );
    } catch (err) {
      notify('error', '重建全库向量失败', err instanceof Error ? err.message : undefined);
    } finally {
      setReindexingKB(false);
    }
  };

  const handleUploadPolicy = async (file: File) => {
    setUploadingKB(true);
    try {
      const res = await api.uploadKBDocument(file, '', 'GENERAL');
      setDocPage(1);
      setSelectedDocId(res.id);
      setChunkPage(1);
      setChunkFilter('');
      setSelectedChunkIds([]);
      await loadKBDocs();
      notify('success', '制度文档入库成功', `《${res.title}》已在本地切分为 ${res.chunk_count} 个向量切片`);
    } catch (err) {
      notify('error', '制度文档上传失败', err instanceof Error ? err.message : undefined);
    } finally {
      setUploadingKB(false);
    }
  };

  const handleSearchKB = async () => {
    if (!searchQuery.trim()) {
      notify('warning', '请输入检索关键词');
      return;
    }
    try {
      const res = await api.searchKB(searchQuery, 5);
      setSearchResults(res);
      if (res.length === 0) {
        notify('info', '未检索到匹配条文', '请尝试更换关键词');
      }
    } catch (err) {
      notify('error', '检索失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteException = async (ex: { id: string; rule_code: string; rule_title: string }) => {
    const ok = await confirm({
      title: '确认移除此例外案例？',
      description: `移除后，规则「${ex.rule_code} ${ex.rule_title}」在后续审查中将不再注入此例外提示。`,
      confirmText: '确认移除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteException(ex.id);
      await loadExceptions();
      notify('success', '例外案例已移除');
    } catch (err) {
      notify('error', '移除失败', err instanceof Error ? err.message : undefined);
    }
  };

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">合规知识库与结构化规则清单</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            采用「Checklist 结构化规则集 + 制度原文混合检索向量库」双层治理，所有切片与向量均保存在本地。
          </p>
        </div>

        {/* Sub-tabs */}
        <div className="flex bg-slate-200/70 p-1 rounded-lg text-xs font-medium">
          {(
            [
              ['checklist', '结构化审查清单 (Checklist)'],
              ['rag', '制度原文向量库 (RAG)'],
              ['exceptions', '已沉淀例外案例'],
            ] as const
          ).map(([k, label]) => (
            <button
              key={k}
              onClick={() => setTab(k)}
              className={`px-3.5 py-1.5 rounded-md transition-colors ${
                tab === k ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              {label}
            </button>
          ))}
        </div>
      </div>

      {!canEdit && (
        <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs">
          当前账号角色为「业务经办人」（只读权限），仅可浏览合规规则集与制度库。如需维护规则或上传制度文档，请联系法务审核员或系统管理员。
        </div>
      )}

      {/* TAB 1: STRUCTURED CHECKLIST */}
      {tab === 'checklist' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Rule Set Sidebar */}
          <div className="lg:col-span-3 space-y-2.5">
            <div className="flex items-center justify-between px-1 gap-1">
              <span className="text-xs font-semibold text-slate-500">审查清单分组</span>
              {canEdit && (
                <div className="flex items-center gap-2">
                  <button
                    onClick={() => {
                      resetDocTypeForm();
                      setDocTypeKeyword('');
                      setShowDocTypeModal(true);
                    }}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-slate-600 hover:text-blue-700"
                    title="增删改查审查清单的文档类型"
                  >
                    <Tags className="w-3.5 h-3.5" />
                    文档类型
                  </button>
                  <button
                    onClick={openCreateRuleSetModal}
                    className="inline-flex items-center gap-1 text-[11px] font-medium text-blue-600 hover:text-blue-800"
                  >
                    <FolderPlus className="w-3.5 h-3.5" />
                    新建清单
                  </button>
                </div>
              )}
            </div>
            {ruleSets.map((rs) => (
              <div
                key={rs.id}
                onClick={() => {
                  setSelectedSetId(rs.id);
                  setRulePage(1);
                  setSelectedRuleIds([]);
                }}
                className={`w-full text-left p-3.5 rounded-xl border transition-all cursor-pointer ${
                  selectedSetId === rs.id
                    ? 'bg-blue-50 border-blue-400 shadow-sm'
                    : 'bg-white border-slate-200 hover:border-slate-300'
                } ${!rs.is_active ? 'opacity-65' : ''}`}
              >
                <div className="flex items-start justify-between gap-2">
                  <div className="font-semibold text-sm text-slate-900 leading-snug">{rs.name}</div>
                  {canEdit && (
                    <div
                      className="flex items-center gap-0.5 shrink-0"
                      onClick={(e) => e.stopPropagation()}
                    >
                      <button
                        type="button"
                        onClick={() => openEditRuleSetModal(rs)}
                        className="p-1 rounded text-slate-400 hover:text-blue-600 hover:bg-white/80"
                        title="修改清单"
                      >
                        <Edit3 className="w-3.5 h-3.5" />
                      </button>
                      <button
                        type="button"
                        onClick={() => handleDeleteRuleSet(rs)}
                        className="p-1 rounded text-slate-400 hover:text-rose-600 hover:bg-white/80"
                        title="删除清单"
                      >
                        <Trash2 className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                </div>
                <div className="flex flex-wrap items-center gap-1.5 mt-1.5 text-[11px] text-slate-500">
                  <span className="px-1.5 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                    {docTypeLabel(rs.doc_type)}
                  </span>
                  <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono">
                    {rs.version}
                  </span>
                  <span>
                    已发布 {rs.published_count} / {rs.rule_count} 条
                  </span>
                  {(rs.draft_count ?? 0) > 0 && (
                    <span className="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 font-medium">
                      草稿 {rs.draft_count}
                    </span>
                  )}
                  <button
                    type="button"
                    disabled={!canEdit}
                    onClick={(e) => {
                      e.stopPropagation();
                      handleToggleRuleSetActive(rs);
                    }}
                    className={`px-1.5 py-0.5 rounded-full text-[10px] font-medium border transition-colors ${
                      rs.is_active
                        ? 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-emerald-100'
                        : 'bg-slate-100 text-slate-500 border-slate-200 hover:bg-slate-200'
                    }`}
                    title={canEdit ? '点击切换清单启用/停用状态' : undefined}
                  >
                    {rs.is_active ? '启用' : '已停用'}
                  </button>
                </div>
              </div>
            ))}
          </div>

          {/* Rules Table */}
          <div className="lg:col-span-9 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-blue-600" />
                <h2 className="text-sm font-bold text-slate-900">
                  {ruleSets.find((r) => r.id === selectedSetId)?.name || '审查规则列表'}
                </h2>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {canEdit && selectedRuleIds.length > 0 && (
                  <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-xs">
                    <span className="text-rose-800 font-medium">已选 {selectedRuleIds.length} 条</span>
                    <button
                      onClick={handleBatchDeleteRules}
                      className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-700 text-white font-medium"
                    >
                      <Trash2 className="w-3 h-3" />
                      批量删除
                    </button>
                    <button
                      onClick={() => setSelectedRuleIds([])}
                      className="text-rose-700 hover:underline"
                    >
                      取消
                    </button>
                  </div>
                )}
                <div className="relative">
                  <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                  <input
                    value={ruleKeyword}
                    onChange={(e) => {
                      setRuleKeyword(e.target.value);
                      setRulePage(1);
                    }}
                    placeholder="搜索规则编号/标题/标准..."
                    className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-48 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                {selectedSetId && (
                  <button
                    type="button"
                    onClick={async () => {
                      notify('info', '正在导出当前规则集 CSV（可直接用 Excel 编辑后回导）');
                      try {
                        await downloadAuthedFile(
                          `/api/kb/rule-sets/${selectedSetId}/export-csv`,
                          '合规规则清单.csv'
                        );
                      } catch (err) {
                        notify('error', '导出 CSV 失败', err instanceof Error ? err.message : undefined);
                      }
                    }}
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
                  >
                    <Download className="w-3.5 h-3.5" />
                    导出 CSV
                  </button>
                )}
                {canEdit && (
                  <label className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold cursor-pointer">
                    {xlsxLoading ? (
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <FileSpreadsheet className="w-3.5 h-3.5" />
                    )}
                    {xlsxLoading ? '解析 Excel...' : '导入 Excel 合规库 (.xlsx)'}
                    <input
                      type="file"
                      accept=".xlsx"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleSelectXlsxFile(f);
                        e.target.value = '';
                      }}
                    />
                  </label>
                )}
                {canEdit && selectedSetId && (
                  <button
                    onClick={async () => {
                      const ok = await confirm({
                        title: '重新分词并刷新当前清单关键词？',
                        description:
                          '将使用最新中文法律词典对当前规则集的检索关键词重新分词提取（不改动规则原文与内容）。',
                        confirmText: '确认刷新关键词',
                        variant: 'primary',
                      });
                      if (!ok) return;
                      try {
                        const res = await api.refreshRuleKeywords(selectedSetId);
                        await loadRules();
                        notify('success', `已刷新 ${res.updated_count} 条规则的检索关键词`);
                      } catch (err) {
                        notify(
                          'error',
                          '刷新关键词失败',
                          err instanceof Error ? err.message : undefined
                        );
                      }
                    }}
                    title="使用最新法律词典重新提取当前清单的检索关键词"
                    className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    刷新关键词
                  </button>
                )}
                {canEdit && selectedSetId && (
                  <label className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium cursor-pointer">
                    <FileUp className="w-3.5 h-3.5" />
                    导入 CSV
                    <input
                      type="file"
                      accept=".csv"
                      className="hidden"
                      onChange={(e) => {
                        const f = e.target.files?.[0];
                        if (f) handleImportRulesCSV(f);
                        e.target.value = '';
                      }}
                    />
                  </label>
                )}
                {canEdit && (ruleSets.find((r) => r.id === selectedSetId)?.draft_count ?? 0) > 0 && (
                  <button
                    onClick={handleBatchPublishDrafts}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-medium"
                  >
                    <CheckCheck className="w-3.5 h-3.5" />
                    一键发布草稿 ({ruleSets.find((r) => r.id === selectedSetId)?.draft_count})
                  </button>
                )}
                {canEdit && (
                  <button
                    onClick={openCreateRuleModal}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
                  >
                    <Plus className="w-3.5 h-3.5" />
                    新增审查规则
                  </button>
                )}
              </div>
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-xs text-slate-500">
                    {canEdit && (
                      <th className="py-3 pl-4 pr-1 w-9">
                        <input
                          type="checkbox"
                          checked={allRulesOnPageSelected}
                          onChange={toggleAllRulesOnPage}
                          className="rounded border-slate-300 text-blue-600 cursor-pointer"
                        />
                      </th>
                    )}
                    <th className="py-3 px-4 font-medium">编号</th>
                    <th className="py-3 px-4 font-medium">审查维度与规则标题</th>
                    <th className="py-3 px-3 font-medium">检查类型</th>
                    <th className="py-3 px-3 font-medium">风险等级</th>
                    <th className="py-3 px-4 font-medium">合规标准与红线</th>
                    <th className="py-3 px-3 font-medium">状态</th>
                    {canEdit && <th className="py-3 px-4 font-medium text-right">操作</th>}
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100 text-xs">
                  {rules.length === 0 ? (
                    <tr>
                      <td colSpan={canEdit ? 8 : 6} className="py-10 text-center text-slate-400">
                        暂无匹配的审查规则
                      </td>
                    </tr>
                  ) : (
                    rules.map((r) => (
                      <tr
                        key={r.id}
                        className={`hover:bg-slate-50/70 ${
                          selectedRuleIds.includes(r.id) ? 'bg-blue-50/40' : ''
                        }`}
                      >
                        {canEdit && (
                          <td className="py-3 pl-4 pr-1">
                            <input
                              type="checkbox"
                              checked={selectedRuleIds.includes(r.id)}
                              onChange={() =>
                                setSelectedRuleIds((prev) =>
                                  prev.includes(r.id)
                                    ? prev.filter((id) => id !== r.id)
                                    : [...prev, r.id]
                                )
                              }
                              className="rounded border-slate-300 text-blue-600 cursor-pointer"
                            />
                          </td>
                        )}
                        <td className="py-3 px-4 font-mono font-semibold text-slate-700 whitespace-nowrap">
                          {r.rule_code}
                        </td>
                        <td className="py-3 px-4">
                          <div className="font-semibold text-slate-900">{r.title}</div>
                          <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-slate-400 mt-0.5">
                            <span>{r.category}</span>
                            {r.owner_department && (
                              <span className="px-1.5 py-0.2 rounded bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                                归口：{r.owner_department}
                              </span>
                            )}
                            <span>· 绑定法条 {r.source_chunk_count} · 例外 {r.exception_count}</span>
                          </div>
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                            {CHECK_TYPE_LABEL[r.check_type] || r.check_type}
                          </span>
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <span
                            className={`px-2 py-0.5 rounded border font-medium ${
                              SEV_BADGE[r.default_severity] || SEV_BADGE.MEDIUM
                            }`}
                          >
                            {r.default_severity === 'HIGH'
                              ? '高风险'
                              : r.default_severity === 'MEDIUM'
                              ? '中风险'
                              : '低风险'}
                          </span>
                        </td>
                        <td className="py-3 px-4 max-w-xs">
                          <div className="text-slate-700 line-clamp-2">{r.standard_desc}</div>
                          <div className="text-rose-600/90 text-[11px] mt-0.5 line-clamp-1">
                            红线：{r.redline_desc}
                          </div>
                          {r.legal_source && (
                            <div className="text-slate-400 text-[10px] mt-0.5 line-clamp-1" title={r.legal_source}>
                              溯源：{r.source_type ? `[${r.source_type}] ` : ''}
                              {r.legal_source}
                            </div>
                          )}
                        </td>
                        <td className="py-3 px-3 whitespace-nowrap">
                          <button
                            disabled={!canEdit}
                            onClick={() => handleToggleRuleStatus(r)}
                            className={`px-2 py-0.5 rounded-full text-[11px] font-medium border ${
                              r.status === 'PUBLISHED'
                                ? 'bg-emerald-50 text-emerald-700 border-emerald-200'
                                : 'bg-slate-100 text-slate-500 border-slate-200'
                            }`}
                          >
                            {r.status === 'PUBLISHED' ? '已发布' : '草稿/停用'}
                          </button>
                        </td>
                        {canEdit && (
                          <td className="py-3 px-4 text-right whitespace-nowrap">
                            <div className="inline-flex items-center gap-1">
                              <button
                                onClick={() => openEditRuleModal(r)}
                                className="p-1 text-slate-400 hover:text-blue-600"
                                title="编辑规则"
                              >
                                <Edit3 className="w-3.5 h-3.5" />
                              </button>
                              <button
                                onClick={() => handleDeleteRule(r)}
                                className="p-1 text-slate-400 hover:text-rose-600"
                                title="删除规则"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            </div>
                          </td>
                        )}
                      </tr>
                    ))
                  )}
                </tbody>
              </table>
            </div>

            <Pagination
              page={rulePage}
              pageSize={rulePageSize}
              total={ruleTotal}
              totalPages={ruleTotalPages}
              pageSizeOptions={[5, 10, 20, 50]}
              onPageChange={setRulePage}
              onPageSizeChange={(sz) => {
                setRulePageSize(sz);
                setRulePage(1);
              }}
            />
          </div>
        </div>
      )}

      {/* TAB 2: LOCAL VECTOR KB (RAG) — Clean Master-Detail Layout (Zero Nested Pagination) */}
      {tab === 'rag' && (() => {
        const activeDoc = kbDocs.find((d) => d.id === selectedDocId) || kbDocs[0] || null;
        const kw = chunkFilter.trim().toLowerCase();
        const filteredChunks = activeDoc
          ? kw
            ? activeDoc.chunks.filter(
                (c) =>
                  c.section_title.toLowerCase().includes(kw) ||
                  c.content.toLowerCase().includes(kw)
              )
            : activeDoc.chunks
          : [];
        const cTotalPages = Math.max(1, Math.ceil(filteredChunks.length / chunkPageSize));
        const safeChunkPage = Math.min(chunkPage, cTotalPages);
        const visibleChunks = filteredChunks.slice(
          (safeChunkPage - 1) * chunkPageSize,
          safeChunkPage * chunkPageSize
        );
        const allVisibleChunksSelected =
          visibleChunks.length > 0 && visibleChunks.every((c) => selectedChunkIds.includes(c.id));

        return (
          <div className="space-y-5">
            {/* TOP MASTER BAR: Compact Policy Document Directory */}
            <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-4 space-y-3.5">
              <div className="flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2">
                  <BookOpen className="w-4 h-4 text-blue-600" />
                  <h2 className="text-sm font-bold text-slate-900">已入库制度文档目录</h2>
                  <span className="text-xs text-slate-500">
                    （共 {docTotal} 份 · 点击文档切换下方切片明细）
                  </span>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {canEdit && selectedDocIds.length > 0 && (
                    <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-xs">
                      <span className="text-rose-800 font-medium">已选 {selectedDocIds.length} 份</span>
                      <button
                        onClick={handleBatchDeleteDocs}
                        className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-700 text-white font-medium"
                      >
                        <Trash2 className="w-3 h-3" />
                        批量删文档
                      </button>
                      <button
                        onClick={() => setSelectedDocIds([])}
                        className="text-rose-700 hover:underline"
                      >
                        取消
                      </button>
                    </div>
                  )}

                  <div className="relative">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                    <input
                      value={docKeyword}
                      onChange={(e) => {
                        setDocKeyword(e.target.value);
                        setDocPage(1);
                      }}
                      placeholder="按文档名称筛选..."
                      className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-44 focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>

                  {/* Compact document page switcher ONLY when there are multiple pages of docs */}
                  {docTotalPages > 1 && (
                    <div className="inline-flex items-center gap-1 text-xs text-slate-600 border border-slate-200 rounded-lg px-1.5 py-1 bg-slate-50">
                      <button
                        disabled={docPage <= 1}
                        onClick={() => setDocPage((p) => Math.max(1, p - 1))}
                        className="p-0.5 rounded hover:bg-slate-200 disabled:opacity-35"
                        title="上一页文档"
                      >
                        <ChevronLeft className="w-3.5 h-3.5" />
                      </button>
                      <span className="px-1 font-mono text-[11px]">
                        {docPage}/{docTotalPages}
                      </span>
                      <button
                        disabled={docPage >= docTotalPages}
                        onClick={() => setDocPage((p) => Math.min(docTotalPages, p + 1))}
                        className="p-0.5 rounded hover:bg-slate-200 disabled:opacity-35"
                        title="下一页文档"
                      >
                        <ChevronRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}

                  {canEdit && (
                    <button
                      disabled={reindexingKB}
                      onClick={handleReindexKB}
                      className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 disabled:opacity-50 text-emerald-800 text-xs font-medium shrink-0"
                      title="使用当前配置的语义向量引擎（如 Ollama bge-m3）重新计算全部切片与规则向量"
                    >
                      {reindexingKB ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <RefreshCw className="w-3.5 h-3.5" />
                      )}
                      {reindexingKB ? '重建向量中...' : '重建全库向量'}
                    </button>
                  )}

                  {canEdit && (
                    <label className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium cursor-pointer shrink-0">
                      {uploadingKB ? (
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      ) : (
                        <FileUp className="w-3.5 h-3.5" />
                      )}
                      {uploadingKB ? '向量化中...' : '上传制度文档'}
                      <input
                        type="file"
                        accept=".doc,.docx,.pptx,.xlsx,.pdf,.txt,.md"
                        className="hidden"
                        onChange={(e) => {
                          const f = e.target.files?.[0];
                          if (f) handleUploadPolicy(f);
                          e.target.value = '';
                        }}
                      />
                    </label>
                  )}
                </div>
              </div>

              {kbDocs.length === 0 ? (
                <div className="py-6 text-center text-xs text-slate-400">暂无匹配的制度文档</div>
              ) : (
                <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
                  {kbDocs.map((doc) => {
                    const isSelectedDoc = activeDoc?.id === doc.id;
                    const isCheckedDoc = selectedDocIds.includes(doc.id);
                    return (
                      <div
                        key={doc.id}
                        onClick={() => {
                          setSelectedDocId(doc.id);
                          setChunkPage(1);
                          setChunkFilter('');
                          setSelectedChunkIds([]);
                        }}
                        className={`rounded-xl border p-3.5 cursor-pointer transition-all flex flex-col justify-between gap-2.5 ${
                          isSelectedDoc
                            ? 'bg-blue-50/70 border-blue-500 ring-2 ring-blue-100 shadow-sm'
                            : 'bg-slate-50/60 border-slate-200 hover:border-slate-300 hover:bg-white'
                        }`}
                      >
                        <div className="flex items-start gap-2">
                          {canEdit && (
                            <input
                              type="checkbox"
                              checked={isCheckedDoc}
                              onClick={(e) => e.stopPropagation()}
                              onChange={() =>
                                setSelectedDocIds((prev) =>
                                  prev.includes(doc.id)
                                    ? prev.filter((id) => id !== doc.id)
                                    : [...prev, doc.id]
                                )
                              }
                              className="mt-0.5 rounded border-slate-300 text-blue-600 cursor-pointer shrink-0"
                            />
                          )}
                          <div className="min-w-0 flex-1">
                            <div className="font-semibold text-xs text-slate-900 line-clamp-1" title={doc.title}>
                              {doc.title}
                            </div>
                            <div className="text-[11px] text-slate-400 truncate mt-0.5">
                              {doc.source_filename}
                            </div>
                          </div>
                        </div>

                        <div
                          className="flex items-center justify-between gap-2 pt-1.5 border-t border-slate-200/70"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <span className="text-[11px] px-2 py-0.5 rounded-full bg-white text-blue-700 border border-blue-200 font-medium">
                            {doc.chunk_count} 个切片
                          </span>
                          <div className="flex items-center gap-1.5">
                            {canEdit && (
                              <button
                                onClick={() => handleOpenExtractModal(doc)}
                                className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-indigo-50 hover:bg-indigo-100 text-indigo-700 border border-indigo-200 text-[11px] font-medium"
                              >
                                <Wand2 className="w-3 h-3" />
                                AI 提炼规则
                              </button>
                            )}
                            {canEdit && (
                              <button
                                onClick={() => handleDeleteKBDocument(doc)}
                                className="p-1 text-slate-400 hover:text-rose-600 rounded"
                                title="删除此文档"
                              >
                                <Trash2 className="w-3.5 h-3.5" />
                              </button>
                            )}
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </div>

            {/* BOTTOM SPLIT: Left 7 cols = Selected Document Chunks (SINGLE CLEAN PAGINATION) | Right 5 cols = Hybrid Search */}
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
              {/* Left: Active Document Chunks */}
              <div className="lg:col-span-7 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden flex flex-col">
                {activeDoc ? (
                  <>
                    <div className="px-5 py-4 border-b border-slate-200 space-y-3">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="min-w-0">
                          <h3 className="text-sm font-bold text-slate-900 truncate">
                            {activeDoc.title} · 切片明细
                          </h3>
                          <div className="text-[11px] text-slate-400 mt-0.5">
                            源文件：{activeDoc.source_filename} · 上传人：{activeDoc.uploaded_by}
                          </div>
                        </div>

                        {canEdit && visibleChunks.length > 0 && (
                          <div className="flex items-center gap-2">
                            <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer">
                              <input
                                type="checkbox"
                                checked={allVisibleChunksSelected}
                                onChange={() => {
                                  const pageIds = visibleChunks.map((c) => c.id);
                                  if (allVisibleChunksSelected) {
                                    const s = new Set(pageIds);
                                    setSelectedChunkIds((prev) => prev.filter((id) => !s.has(id)));
                                  } else {
                                    setSelectedChunkIds((prev) => Array.from(new Set([...prev, ...pageIds])));
                                  }
                                }}
                                className="rounded border-slate-300 text-blue-600"
                              />
                              全选本页
                            </label>
                            {selectedChunkIds.length > 0 && (
                              <button
                                onClick={handleBatchDeleteSelectedChunks}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-rose-600 hover:bg-rose-700 text-white text-xs font-medium"
                              >
                                <Trash2 className="w-3 h-3" />
                                批量删除 ({selectedChunkIds.length})
                              </button>
                            )}
                          </div>
                        )}
                      </div>

                      <div className="relative">
                        <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                        <input
                          type="text"
                          value={chunkFilter}
                          onChange={(e) => {
                            setChunkFilter(e.target.value);
                            setChunkPage(1);
                          }}
                          placeholder={`在当前文档的 ${activeDoc.chunks.length} 个切片中快速筛选...`}
                          className="w-full pl-8 pr-3 py-1.5 rounded-lg border border-slate-200 bg-slate-50/70 text-xs focus:bg-white focus:outline-none focus:ring-2 focus:ring-blue-500"
                        />
                      </div>
                    </div>

                    <div className="p-4 space-y-2.5 flex-1">
                      {visibleChunks.length === 0 ? (
                        <div className="py-10 text-center text-xs text-slate-400">无匹配的切片内容</div>
                      ) : (
                        visibleChunks.map((c) => {
                          const isActive = activeChunkId === c.id;
                          const isChecked = selectedChunkIds.includes(c.id);
                          return (
                            <div
                              key={c.id}
                              className={`flex items-start gap-2.5 p-3 rounded-lg border transition-all group ${
                                isActive
                                  ? 'bg-blue-50 border-blue-500 ring-2 ring-blue-100 shadow-sm'
                                  : isChecked
                                  ? 'bg-rose-50/40 border-rose-300'
                                  : 'bg-slate-50/80 border-slate-200/80 hover:bg-blue-50/40 hover:border-blue-300'
                              }`}
                            >
                              {canEdit && (
                                <input
                                  type="checkbox"
                                  checked={isChecked}
                                  onChange={() =>
                                    setSelectedChunkIds((prev) =>
                                      prev.includes(c.id)
                                        ? prev.filter((id) => id !== c.id)
                                        : [...prev, c.id]
                                    )
                                  }
                                  className="mt-1 rounded border-slate-300 text-blue-600 cursor-pointer shrink-0"
                                  title="勾选以批量删除切片"
                                />
                              )}
                              <button
                                type="button"
                                onClick={() => openChunkDetail(c.id)}
                                className="flex-1 min-w-0 text-left"
                              >
                                <div className="flex items-center justify-between gap-2">
                                  <div className="flex items-center gap-2 min-w-0">
                                    <span className="text-[10px] font-mono font-semibold px-1.5 py-0.5 rounded bg-slate-200/80 text-slate-700 shrink-0">
                                      #{c.chunk_index + 1}
                                    </span>
                                    <span className="font-semibold text-xs text-slate-900 truncate">
                                      {c.section_title || '未命名章节'}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-2 shrink-0 text-[11px] text-slate-400">
                                    <span>{c.char_count ?? c.content.length} 字</span>
                                    <span className="inline-flex items-center gap-0.5 text-blue-600 font-medium opacity-80 group-hover:opacity-100">
                                      <Eye className="w-3 h-3" />
                                      详情
                                    </span>
                                  </div>
                                </div>
                                <p className="text-xs text-slate-600 mt-1.5 leading-relaxed line-clamp-3">
                                  {c.content}
                                </p>
                              </button>
                            </div>
                          );
                        })
                      )}
                    </div>

                    {/* Single, unmistakable Chunk Pagination bar */}
                    <Pagination
                      page={safeChunkPage}
                      pageSize={chunkPageSize}
                      total={filteredChunks.length}
                      totalPages={cTotalPages}
                      unitLabel="个切片"
                      pageSizeOptions={[5, 10, 20, 50]}
                      onPageChange={setChunkPage}
                      onPageSizeChange={(sz) => {
                        setChunkPageSize(sz);
                        setChunkPage(1);
                      }}
                    />
                  </>
                ) : (
                  <div className="p-12 text-center text-xs text-slate-400">
                    请先在上方上传或选择一份制度文档查看切片明细。
                  </div>
                )}
              </div>

              {/* Right: Live Hybrid Search Tester */}
              <div className="lg:col-span-5 bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit space-y-4 sticky top-6">
                <div className="flex items-center gap-2">
                  <Search className="w-4 h-4 text-blue-600" />
                  <h3 className="text-sm font-bold text-slate-900">本地混合检索召回测试（BM25 + 向量）</h3>
                </div>
                <div className="flex gap-2">
                  <input
                    type="text"
                    value={searchQuery}
                    onChange={(e) => setSearchQuery(e.target.value)}
                    onKeyDown={(e) => e.key === 'Enter' && handleSearchKB()}
                    placeholder="例如：违约金上限、开源组件、自动续约..."
                    className="flex-1 rounded-lg border border-slate-300 px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                  <button
                    onClick={handleSearchKB}
                    className="px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white text-xs font-medium"
                  >
                    检索
                  </button>
                </div>
                <div className="space-y-2.5">
                  {searchResults.length === 0 ? (
                    <div className="p-6 text-center text-xs text-slate-400 border border-dashed border-slate-200 rounded-lg">
                      输入关键词测试本地混合检索召回效果，点击任意召回结果可打开完整切片详情与上下文。
                    </div>
                  ) : (
                    searchResults.map((hit) => {
                      const isActive = activeChunkId === hit.chunk_id;
                      return (
                        <button
                          key={hit.chunk_id}
                          type="button"
                          onClick={() => openChunkDetail(hit.chunk_id)}
                          className={`w-full text-left p-3.5 rounded-lg border transition-all group ${
                            isActive
                              ? 'bg-blue-50 border-blue-500 ring-2 ring-blue-100'
                              : 'bg-blue-50/40 border-blue-100 hover:bg-blue-50 hover:border-blue-300'
                          }`}
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-xs text-blue-900 truncate">
                              {hit.section_title}
                            </span>
                            <span className="font-mono text-[11px] text-blue-700 bg-blue-100 px-1.5 py-0.5 rounded shrink-0">
                              相关度 {Math.round(hit.score * 100)}%
                            </span>
                          </div>
                          <div className="flex items-center justify-between text-[11px] text-slate-400 mt-0.5">
                            <span className="truncate">{hit.document_title}</span>
                            <span className="text-blue-600 font-medium shrink-0 ml-2 inline-flex items-center gap-0.5">
                              查看详情 <ChevronRight className="w-3 h-3" />
                            </span>
                          </div>
                          <p className="text-xs text-slate-700 mt-1.5 leading-relaxed line-clamp-4">
                            {hit.content}
                          </p>
                        </button>
                      );
                    })
                  )}
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {/* TAB 3: LEARNED EXCEPTIONS (Paginated) */}
      {tab === 'exceptions' && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-blue-600" />
              <h2 className="text-sm font-bold text-slate-900">人工标误报沉淀的例外案例（Few-shot 持续进化）</h2>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              {canEdit && exceptions.length > 0 && (
                <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer mr-1">
                  <input
                    type="checkbox"
                    checked={allExcsOnPageSelected}
                    onChange={toggleAllExcsOnPage}
                    className="rounded border-slate-300 text-blue-600"
                  />
                  全选本页
                </label>
              )}
              {canEdit && selectedExcIds.length > 0 && (
                <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-xs">
                  <span className="text-rose-800 font-medium">已选 {selectedExcIds.length} 条</span>
                  <button
                    onClick={handleBatchDeleteExceptions}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-700 text-white font-medium"
                  >
                    <Trash2 className="w-3 h-3" />
                    批量移除
                  </button>
                  <button
                    onClick={() => setSelectedExcIds([])}
                    className="text-rose-700 hover:underline"
                  >
                    取消
                  </button>
                </div>
              )}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={excKeyword}
                  onChange={(e) => {
                    setExcKeyword(e.target.value);
                    setExcPage(1);
                  }}
                  placeholder="搜索例外原句或原因..."
                  className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-52 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>
          </div>

          <div className="p-5">
            {exceptions.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400">
                暂无例外案例。当法务在双栏审阅台点击「标误报」并勾选沉淀后，案例会自动出现在这里并在下次审查同类规则时作为反向提示注入模型。
              </div>
            ) : (
              <div className="space-y-2.5">
                {exceptions.map((ex) => (
                  <div
                    key={ex.id}
                    className={`p-3.5 rounded-lg border flex items-start justify-between gap-4 text-xs ${
                      selectedExcIds.includes(ex.id)
                        ? 'border-blue-300 bg-blue-50/40'
                        : 'border-slate-200 bg-slate-50/70'
                    }`}
                  >
                    <div className="flex items-start gap-2.5 min-w-0">
                      {canEdit && (
                        <input
                          type="checkbox"
                          checked={selectedExcIds.includes(ex.id)}
                          onChange={() =>
                            setSelectedExcIds((prev) =>
                              prev.includes(ex.id)
                                ? prev.filter((id) => id !== ex.id)
                                : [...prev, ex.id]
                            )
                          }
                          className="mt-0.5 rounded border-slate-300 text-blue-600 cursor-pointer shrink-0"
                        />
                      )}
                      <div className="space-y-1 min-w-0">
                        <div className="font-semibold text-slate-900">
                          关联规则：{ex.rule_code} {ex.rule_title}
                        </div>
                        <div className="text-slate-600">原句摘录：{ex.quoted_text}</div>
                        <div className="text-emerald-700 font-medium">例外原因：{ex.reason}</div>
                        <div className="text-[11px] text-slate-400">记录人：{ex.created_by}</div>
                      </div>
                    </div>
                    {canEdit && (
                      <button
                        onClick={() => handleDeleteException(ex)}
                        className="text-slate-400 hover:text-rose-600 p-1"
                        title="移除例外案例"
                      >
                        <Trash2 className="w-4 h-4" />
                      </button>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>

          <Pagination
            page={excPage}
            pageSize={excPageSize}
            total={excTotal}
            totalPages={excTotalPages}
            pageSizeOptions={[5, 10, 20, 50]}
            onPageChange={setExcPage}
            onPageSizeChange={(sz) => {
              setExcPageSize(sz);
              setExcPage(1);
            }}
          />
        </div>
      )}

      {/* SLIDE-OVER CHUNK DETAIL DRAWER */}
      {activeChunkId && (
        <div className="fixed inset-0 z-50 flex justify-end bg-slate-900/40" onClick={closeChunkDrawer}>
          <div
            className="w-full max-w-2xl bg-white h-full shadow-2xl border-l border-slate-200 flex flex-col"
            onClick={(e) => e.stopPropagation()}
          >
            {/* Drawer Header */}
            <div className="px-6 py-4 border-b border-slate-200 flex items-center justify-between gap-3 shrink-0 bg-slate-50/80">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span className="px-2 py-0.5 rounded bg-blue-600 text-white text-[11px] font-mono font-semibold">
                    切片 #{chunkDetail?.position_1based ?? '—'} / {chunkDetail?.total_chunks ?? '—'}
                  </span>
                  <h3 className="text-sm font-bold text-slate-900 truncate">
                    {chunkDetail?.section_title || '切片详情'}
                  </h3>
                </div>
                <div className="text-[11px] text-slate-500 mt-1 truncate">
                  所属文档：{chunkDetail?.document_title}（{chunkDetail?.source_filename}）
                </div>
              </div>

              <div className="flex items-center gap-1.5 shrink-0">
                <button
                  disabled={!chunkDetail?.prev_chunk || chunkLoading}
                  onClick={() => chunkDetail?.prev_chunk && openChunkDetail(chunkDetail.prev_chunk.id)}
                  className="inline-flex items-center gap-0.5 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-40 text-xs text-slate-700"
                >
                  <ChevronLeft className="w-3.5 h-3.5" />
                  上一条
                </button>
                <button
                  disabled={!chunkDetail?.next_chunk || chunkLoading}
                  onClick={() => chunkDetail?.next_chunk && openChunkDetail(chunkDetail.next_chunk.id)}
                  className="inline-flex items-center gap-0.5 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 disabled:opacity-40 text-xs text-slate-700"
                >
                  下一条
                  <ChevronRight className="w-3.5 h-3.5" />
                </button>
                <button
                  onClick={closeChunkDrawer}
                  className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-500"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
            </div>

            {/* Drawer Body */}
            <div className="flex-1 overflow-y-auto p-6 space-y-5">
              {chunkLoading || !chunkDetail ? (
                <div className="h-48 flex items-center justify-center text-slate-400 gap-2 text-sm">
                  <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
                  <span>正在加载切片详情与向量信息...</span>
                </div>
              ) : (
                <>
                  <div className="grid grid-cols-3 gap-3 text-xs">
                    <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-slate-400">文本长度</div>
                      <div className="font-bold text-slate-900 mt-0.5 text-sm">{chunkDetail.char_count} 字</div>
                    </div>
                    <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-slate-400">本地向量维度</div>
                      <div className="font-bold text-slate-900 mt-0.5 text-sm">
                        {chunkDetail.embedding_dim} 维
                      </div>
                    </div>
                    <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
                      <div className="text-slate-400">向量 L2 模长</div>
                      <div className="font-bold text-slate-900 mt-0.5 text-sm font-mono">
                        {chunkDetail.embedding_norm}
                      </div>
                    </div>
                  </div>

                  <div className="space-y-2.5">
                    <div className="flex items-center justify-between">
                      <span className="text-xs font-semibold text-slate-700">切片完整原文</span>
                      <div className="flex items-center gap-2">
                        <button
                          onClick={() => {
                            navigator.clipboard?.writeText(chunkDetail.content);
                            setCopiedChunk(true);
                            notify('success', '已复制切片原文到剪贴板');
                            setTimeout(() => setCopiedChunk(false), 1800);
                          }}
                          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-slate-200 text-[11px] text-slate-600 hover:bg-slate-50"
                        >
                          {copiedChunk ? (
                            <>
                              <Check className="w-3 h-3 text-emerald-600" /> 已复制
                            </>
                          ) : (
                            <>
                              <Copy className="w-3 h-3" /> 复制原文
                            </>
                          )}
                        </button>
                        {canEdit && !editingChunk && (
                          <button
                            onClick={() => setEditingChunk(true)}
                            className="inline-flex items-center gap-1 px-2.5 py-1 rounded-md border border-blue-200 bg-blue-50 text-[11px] text-blue-700 hover:bg-blue-100 font-medium"
                          >
                            <Edit3 className="w-3 h-3" />
                            编辑切片
                          </button>
                        )}
                      </div>
                    </div>

                    {editingChunk ? (
                      <div className="space-y-3 p-4 rounded-xl border-2 border-blue-300 bg-blue-50/30">
                        <div>
                          <label className="block text-[11px] font-medium text-slate-600 mb-1">
                            章节标题
                          </label>
                          <input
                            value={editSection}
                            onChange={(e) => setEditSection(e.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                          />
                        </div>
                        <div>
                          <label className="block text-[11px] font-medium text-slate-600 mb-1">
                            切片正文（保存后将自动在本地重算向量）
                          </label>
                          <textarea
                            rows={10}
                            value={editContent}
                            onChange={(e) => setEditContent(e.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white p-3 text-xs leading-relaxed focus:outline-none focus:ring-2 focus:ring-blue-500"
                          />
                        </div>
                        <div className="flex justify-end gap-2">
                          <button
                            onClick={() => {
                              setEditingChunk(false);
                              setEditSection(chunkDetail.section_title);
                              setEditContent(chunkDetail.content);
                            }}
                            className="px-3 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
                          >
                            取消
                          </button>
                          <button
                            disabled={savingChunk}
                            onClick={handleSaveChunkEdit}
                            className="inline-flex items-center gap-1 px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
                          >
                            {savingChunk ? (
                              <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <Save className="w-3.5 h-3.5" />
                            )}
                            保存并重算本地向量
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 text-sm text-slate-800 leading-7 whitespace-pre-wrap select-text">
                        {chunkDetail.content}
                      </div>
                    )}
                  </div>

                  <div className="p-4 rounded-xl border border-slate-200 bg-white space-y-3">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                        <Cpu className="w-4 h-4 text-blue-600" />
                        <span>检索特征与本地向量预览</span>
                      </div>
                      <button
                        onClick={() => setShowVectorRaw((v) => !v)}
                        className="text-[11px] text-blue-600 hover:underline"
                      >
                        {showVectorRaw ? '隐藏向量数组' : '查看前 10 维向量数值'}
                      </button>
                    </div>

                    <div>
                      <div className="text-[11px] text-slate-400 mb-1.5">BM25 高频索引词条：</div>
                      <div className="flex flex-wrap gap-1.5">
                        {chunkDetail.top_tokens.map((tok, i) => (
                          <span
                            key={i}
                            className="px-2 py-0.5 rounded-full bg-slate-100 text-slate-700 border border-slate-200 text-[11px]"
                          >
                            {tok}
                          </span>
                        ))}
                      </div>
                    </div>

                    {showVectorRaw && (
                      <div className="p-2.5 rounded-lg bg-slate-900 text-emerald-300 font-mono text-[11px] break-all">
                        [{chunkDetail.embedding_preview.join(', ')}, ... ({chunkDetail.embedding_dim} dims)]
                      </div>
                    )}
                  </div>

                  {chunkDetail.linked_rules.length > 0 && (
                    <div className="space-y-2">
                      <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-800">
                        <Link2 className="w-3.5 h-3.5 text-indigo-600" />
                        <span>绑定此法条的结构化审查规则（{chunkDetail.linked_rules.length}）</span>
                      </div>
                      <div className="space-y-1.5">
                        {chunkDetail.linked_rules.map((r) => (
                          <div
                            key={r.id}
                            className="px-3 py-2 rounded-lg bg-indigo-50/60 border border-indigo-100 text-xs flex items-center justify-between"
                          >
                            <span className="font-medium text-indigo-950">
                              <span className="font-mono mr-2">{r.rule_code}</span>
                              {r.title}
                            </span>
                            <span
                              className={`px-2 py-0.5 rounded border text-[10px] ${
                                SEV_BADGE[r.default_severity] || SEV_BADGE.MEDIUM
                              }`}
                            >
                              {r.default_severity}
                            </span>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}

                  <div className="space-y-2 pt-2 border-t border-slate-200">
                    <div className="text-xs font-semibold text-slate-700">上下文相邻切片（点击快速切换）</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                      {chunkDetail.prev_chunk ? (
                        <button
                          onClick={() => openChunkDetail(chunkDetail.prev_chunk!.id)}
                          className="text-left p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 transition-colors"
                        >
                          <div className="text-[11px] text-blue-600 font-medium flex items-center gap-1">
                            <ChevronLeft className="w-3 h-3" />
                            上一切片 #{chunkDetail.prev_chunk.chunk_index + 1} · {chunkDetail.prev_chunk.section_title}
                          </div>
                          <p className="text-[11px] text-slate-500 mt-1 line-clamp-2">
                            {chunkDetail.prev_chunk.snippet}...
                          </p>
                        </button>
                      ) : (
                        <div className="p-3 rounded-lg border border-dashed border-slate-200 text-[11px] text-slate-400">
                          已是文档第一个切片
                        </div>
                      )}

                      {chunkDetail.next_chunk ? (
                        <button
                          onClick={() => openChunkDetail(chunkDetail.next_chunk!.id)}
                          className="text-left p-3 rounded-lg border border-slate-200 hover:border-blue-400 hover:bg-blue-50/40 transition-colors"
                        >
                          <div className="text-[11px] text-blue-600 font-medium flex items-center justify-end gap-1">
                            下一切片 #{chunkDetail.next_chunk.chunk_index + 1} · {chunkDetail.next_chunk.section_title}
                            <ChevronRight className="w-3 h-3" />
                          </div>
                          <p className="text-[11px] text-slate-500 mt-1 line-clamp-2">
                            {chunkDetail.next_chunk.snippet}...
                          </p>
                        </button>
                      ) : (
                        <div className="p-3 rounded-lg border border-dashed border-slate-200 text-[11px] text-slate-400 text-right">
                          已是文档最后一个切片
                        </div>
                      )}
                    </div>
                  </div>
                </>
              )}
            </div>

            {canEdit && chunkDetail && (
              <div className="px-6 py-3 border-t border-slate-200 bg-slate-50 flex items-center justify-between text-xs shrink-0">
                <span className="text-slate-400 font-mono">Chunk ID: {chunkDetail.id.slice(0, 12)}...</span>
                <button
                  onClick={() => handleDeleteChunk(chunkDetail.id)}
                  className="inline-flex items-center gap-1 text-rose-600 hover:text-rose-800 font-medium"
                >
                  <Trash2 className="w-3.5 h-3.5" />
                  删除此切片
                </button>
              </div>
            )}
          </div>
        </div>
      )}

      {/* Create / Edit Rule Modal */}
      {showRuleModal && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-lg w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">
              {editingRuleId ? '编辑结构化审查规则' : '新增结构化审查规则'}
            </h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">规则编号</label>
                <input
                  value={ruleForm.rule_code}
                  onChange={(e) => setRuleForm({ ...ruleForm, rule_code: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">规则分类</label>
                <input
                  value={ruleForm.category}
                  onChange={(e) => setRuleForm({ ...ruleForm, category: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">规则标题</label>
                <input
                  value={ruleForm.title}
                  onChange={(e) => setRuleForm({ ...ruleForm, title: e.target.value })}
                  placeholder="例如：不可抗力通知期限要求"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">检查类型</label>
                <select
                  value={ruleForm.check_type}
                  onChange={(e) => setRuleForm({ ...ruleForm, check_type: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                >
                  <option value="THRESHOLD_CHECK">阈值校验</option>
                  <option value="MANDATORY_PRESENCE">必备项检查</option>
                  <option value="SEMANTIC_RISK">语义风险</option>
                </select>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">默认风险等级</label>
                <select
                  value={ruleForm.default_severity}
                  onChange={(e) => setRuleForm({ ...ruleForm, default_severity: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                >
                  <option value="HIGH">高风险</option>
                  <option value="MEDIUM">中风险</option>
                  <option value="LOW">低风险</option>
                </select>
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">合规标准 / 合规义务描述</label>
                <textarea
                  rows={2}
                  value={ruleForm.standard_desc}
                  onChange={(e) => setRuleForm({ ...ruleForm, standard_desc: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">不合规红线 / 合规风险</label>
                <textarea
                  rows={2}
                  value={ruleForm.redline_desc}
                  onChange={(e) => setRuleForm({ ...ruleForm, redline_desc: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">归口部门</label>
                <input
                  value={ruleForm.owner_department}
                  onChange={(e) => setRuleForm({ ...ruleForm, owner_department: e.target.value })}
                  placeholder="例如：法务合规部 / 信息安全部"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">溯源类型</label>
                <input
                  value={ruleForm.source_type}
                  onChange={(e) => setRuleForm({ ...ruleForm, source_type: e.target.value })}
                  placeholder="例如：法律法规 / 国家标准 / 内部制度"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">义务溯源（依据法条/制度文号）</label>
                <input
                  value={ruleForm.legal_source}
                  onChange={(e) => setRuleForm({ ...ruleForm, legal_source: e.target.value })}
                  placeholder="例如：《中华人民共和国数据安全法》第27条"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">检索关键词（逗号分隔）</label>
                <input
                  value={ruleForm.keywords}
                  onChange={(e) => setRuleForm({ ...ruleForm, keywords: e.target.value })}
                  placeholder="不可抗力, 书面通知, 免责"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowRuleModal(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleSubmitRule}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                {editingRuleId ? '保存修改' : '发布规则'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Extract Rules from Policy Document Modal */}
      {extractDoc && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-4">
            <div className="flex items-start gap-3">
              <div className="w-9 h-9 rounded-lg bg-indigo-50 border border-indigo-200 flex items-center justify-center text-indigo-600 shrink-0">
                <Wand2 className="w-4 h-4" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">AI 一键提炼 Checklist 规则草稿</h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  来源文档：《{extractDoc.title}》（共 {extractDoc.chunk_count} 个切片）
                </p>
              </div>
            </div>

            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 font-medium mb-1">写入目标规则集</label>
                <select
                  value={extractTargetSetId}
                  onChange={(e) => setExtractTargetSetId(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                >
                  {ruleSets.map((rs) => (
                    <option key={rs.id} value={rs.id}>
                      {rs.name} ({rs.version})
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block text-slate-600 font-medium mb-1">本次最多提炼条数</label>
                <input
                  type="number"
                  min={3}
                  max={30}
                  value={extractMaxRules}
                  onChange={(e) => setExtractMaxRules(Number(e.target.value) || 12)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-600 leading-relaxed">
                提炼出的规则会先以<strong>「草稿/停用」</strong>状态写入目标清单并自动绑定原始法条切片，供法务审阅微调后一键发布，不会误影响正在进行的审查。
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              <button
                disabled={extracting}
                onClick={() => setExtractDoc(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                disabled={extracting}
                onClick={handleRunExtractRules}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-indigo-600 hover:bg-indigo-700 disabled:opacity-50 text-white"
              >
                {extracting ? (
                  <>
                    <Loader2 className="w-3.5 h-3.5 animate-spin" />
                    正在提炼规则草稿...
                  </>
                ) : (
                  <>
                    <Wand2 className="w-3.5 h-3.5" />
                    开始提炼草稿
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Multi-Sheet Excel (.xlsx) Compliance Library Import Wizard Modal */}
      {xlsxPreview && (() => {
        const activeSheetObj =
          xlsxPreview.sheets.find((s) => s.name === xlsxActiveSheet) || xlsxPreview.sheets[0];
        const fieldDefs: Array<{ key: string; label: string; required?: boolean }> = [
          { key: 'rule_code', label: '风险编号' },
          { key: 'domain', label: '业务领域' },
          { key: 'category', label: '业务类别' },
          { key: 'standard_desc', label: '合规义务', required: true },
          { key: 'redline_desc', label: '合规风险' },
          { key: 'default_severity', label: '风险等级' },
          { key: 'legal_source', label: '义务溯源' },
          { key: 'source_type', label: '溯源类型' },
          { key: 'owner_department', label: '归口部门' },
        ];
        const allSheetsChecked =
          xlsxPreview.sheets.length > 0 &&
          xlsxPreview.sheets.every((s) => xlsxSelectedSheets.includes(s.name));
        const selectedRowTotal = xlsxPreview.sheets
          .filter((s) => xlsxSelectedSheets.includes(s.name))
          .reduce((acc, s) => acc + s.row_count, 0);

        return (
          <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-50 p-4">
            <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl max-w-5xl w-full max-h-[90vh] flex flex-col overflow-hidden">
              {/* Header */}
              <div className="px-6 py-4 border-b border-slate-200 bg-emerald-50/60 flex items-center justify-between gap-3 shrink-0">
                <div className="flex items-center gap-3 min-w-0">
                  <div className="w-10 h-10 rounded-xl bg-emerald-600 text-white flex items-center justify-center shrink-0">
                    <FileSpreadsheet className="w-5 h-5" />
                  </div>
                  <div className="min-w-0">
                    <h3 className="text-base font-bold text-slate-900 truncate">
                      导入多 Sheet Excel 合规库向导 · {xlsxPreview.file_name}
                    </h3>
                    <p className="text-xs text-slate-600 mt-0.5">
                      共识别 <strong>{xlsxPreview.sheet_count}</strong> 个工作表、合计{' '}
                      <strong>{xlsxPreview.total_rows}</strong> 条记录（已自动展开纵向合并单元格并智能映射表头列）
                    </p>
                  </div>
                </div>
                <button
                  disabled={xlsxCommitting}
                  onClick={() => setXlsxPreview(null)}
                  className="p-1.5 rounded-lg hover:bg-slate-200/70 text-slate-500"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              {/* Body */}
              <div className="flex-1 min-h-0 overflow-y-auto p-6 grid grid-cols-1 lg:grid-cols-12 gap-5">
                {/* Left: Sheet Multi-Selector */}
                <div className="lg:col-span-4 space-y-2.5">
                  <div className="flex items-center justify-between">
                    <span className="text-xs font-bold text-slate-800">
                      1. 勾选需要导入的 Sheet（{xlsxSelectedSheets.length}/{xlsxPreview.sheet_count}）
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        setXlsxSelectedSheets(
                          allSheetsChecked ? [] : xlsxPreview.sheets.map((s) => s.name)
                        )
                      }
                      className="text-[11px] text-blue-600 hover:underline font-medium"
                    >
                      {allSheetsChecked ? '全不选' : '全选'}
                    </button>
                  </div>

                  <div className="border border-slate-200 rounded-xl divide-y divide-slate-100 max-h-[380px] overflow-y-auto bg-slate-50/40">
                    {xlsxPreview.sheets.map((sh) => {
                      const isChecked = xlsxSelectedSheets.includes(sh.name);
                      const isInspecting = activeSheetObj?.name === sh.name;
                      return (
                        <div
                          key={sh.name}
                          onClick={() => setXlsxActiveSheet(sh.name)}
                          className={`px-3 py-2.5 flex items-center justify-between gap-2 cursor-pointer text-xs transition-colors ${
                            isInspecting ? 'bg-blue-50/90' : 'hover:bg-white'
                          }`}
                        >
                          <label
                            className="flex items-center gap-2 min-w-0 flex-1 cursor-pointer"
                            onClick={(e) => e.stopPropagation()}
                          >
                            <input
                              type="checkbox"
                              checked={isChecked}
                              onChange={() =>
                                setXlsxSelectedSheets((prev) =>
                                  prev.includes(sh.name)
                                    ? prev.filter((x) => x !== sh.name)
                                    : [...prev, sh.name]
                                )
                              }
                              className="rounded border-slate-300 text-emerald-600 shrink-0"
                            />
                            <span className="font-medium text-slate-800 truncate" title={sh.name}>
                              {sh.name}
                            </span>
                          </label>
                          <span className="text-[11px] px-1.5 py-0.5 rounded bg-white border border-slate-200 text-slate-600 shrink-0 font-mono">
                            {sh.row_count} 行
                          </span>
                        </div>
                      );
                    })}
                  </div>
                  <p className="text-[11px] text-slate-500">
                    点击左侧任意工作表名称，可在右侧预览该表前 3 行数据与识别结果。
                  </p>
                </div>

                {/* Right: Import Mode + Column Mapping + 3-Row Preview */}
                <div className="lg:col-span-8 space-y-4">
                  {/* Import Strategy */}
                  <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                    <div className="text-xs font-bold text-slate-800">2. 导入组织方式与业务属性</div>
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                      <button
                        type="button"
                        onClick={() => setXlsxMode('PER_SHEET')}
                        className={`p-2.5 rounded-lg border text-left transition-all ${
                          xlsxMode === 'PER_SHEET'
                            ? 'bg-emerald-50 border-emerald-500 ring-1 ring-emerald-200 text-emerald-950'
                            : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
                        }`}
                      >
                        <div className="font-semibold">每个 Sheet 自动建独立规则集（推荐）</div>
                        <div className="text-[11px] opacity-80 mt-0.5">
                          按 14 个业务领域分表治理，审查合同时按需多选领域
                        </div>
                      </button>
                      <button
                        type="button"
                        onClick={() => setXlsxMode('MERGE')}
                        className={`p-2.5 rounded-lg border text-left transition-all ${
                          xlsxMode === 'MERGE'
                            ? 'bg-blue-50 border-blue-500 ring-1 ring-blue-200 text-blue-950'
                            : 'bg-white border-slate-200 text-slate-600 hover:border-slate-300'
                        }`}
                      >
                        <div className="font-semibold">合并导入到单个既有规则集</div>
                        <div className="text-[11px] opacity-80 mt-0.5">
                          把选中的所有 Sheet 统一归并至指定规则集下
                        </div>
                      </button>
                    </div>

                    <div className="grid grid-cols-1 sm:grid-cols-3 gap-2.5 text-xs">
                      {xlsxMode === 'MERGE' && (
                        <div className="sm:col-span-3">
                          <label className="block text-[11px] text-slate-600 mb-1">目标规则集</label>
                          <select
                            value={xlsxTargetSetId}
                            onChange={(e) => setXlsxTargetSetId(e.target.value)}
                            className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                          >
                            {ruleSets.map((rs) => (
                              <option key={rs.id} value={rs.id}>
                                {rs.name}
                              </option>
                            ))}
                          </select>
                        </div>
                      )}
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-1">适用文档类型</label>
                        <select
                          value={xlsxDocType}
                          onChange={(e) => setXlsxDocType(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                        >
                          {docTypes.map((dt) => (
                            <option key={dt.id} value={dt.code}>
                              {dt.name}
                            </option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label className="block text-[11px] text-slate-600 mb-1">默认审查立场</label>
                        <select
                          value={xlsxPartyStance}
                          onChange={(e) => setXlsxPartyStance(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                        >
                          <option value="NEUTRAL">通用合规（中立）</option>
                          <option value="PARTY_A">我方甲方</option>
                          <option value="PARTY_B">我方乙方</option>
                        </select>
                      </div>
                      <div className="flex items-end pb-1">
                        <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                          <input
                            type="checkbox"
                            checked={xlsxAlsoRag}
                            onChange={(e) => setXlsxAlsoRag(e.target.checked)}
                            className="rounded border-slate-300 text-emerald-600"
                          />
                          同步写入 RAG 向量库
                        </label>
                      </div>
                    </div>
                  </div>

                  {/* Column Auto-Mapping */}
                  <div className="space-y-2">
                    <div className="text-xs font-bold text-slate-800">
                      3. 表头字段自动映射（已适配 10 列企业合规库格式，可微调）
                    </div>
                    <div className="grid grid-cols-2 sm:grid-cols-3 gap-2 text-xs">
                      {fieldDefs.map((fd) => (
                        <div key={fd.key} className="bg-slate-50 border border-slate-200 rounded-lg p-2">
                          <label className="block text-[11px] font-medium text-slate-600 mb-1">
                            {fd.label} {fd.required && <span className="text-rose-600">*</span>}
                          </label>
                          <select
                            value={xlsxMapping[fd.key] ?? ''}
                            onChange={(e) =>
                              setXlsxMapping((prev) => ({
                                ...prev,
                                [fd.key]: e.target.value === '' ? null : Number(e.target.value),
                              }))
                            }
                            className="w-full rounded border border-slate-300 bg-white px-2 py-1 text-[11px]"
                          >
                            <option value="">（不映射/自动）</option>
                            {(xlsxPreview.default_headers || []).map((h, idx) => (
                              <option key={idx} value={idx}>
                                列{idx + 1}: {h || '(空表头)'}
                              </option>
                            ))}
                          </select>
                        </div>
                      ))}
                    </div>
                  </div>

                  {/* Preview Table of Active Sheet */}
                  {activeSheetObj && (
                    <div className="space-y-1.5">
                      <div className="text-xs font-bold text-slate-800">
                        4. 数据预览：「{activeSheetObj.name}」（前 {activeSheetObj.preview_rows.length} 行 / 共{' '}
                        {activeSheetObj.row_count} 行）
                      </div>
                      <div className="border border-slate-200 rounded-xl overflow-x-auto max-h-44">
                        <table className="w-full text-left border-collapse text-[11px]">
                          <thead>
                            <tr className="bg-slate-100 border-b border-slate-200 text-slate-600">
                              {activeSheetObj.headers.map((h, i) => (
                                <th key={i} className="py-1.5 px-2.5 font-semibold whitespace-nowrap">
                                  {h || `列${i + 1}`}
                                </th>
                              ))}
                            </tr>
                          </thead>
                          <tbody className="divide-y divide-slate-100">
                            {activeSheetObj.preview_rows.map((row, rIdx) => (
                              <tr key={rIdx} className="hover:bg-slate-50">
                                {activeSheetObj.headers.map((_, cIdx) => (
                                  <td
                                    key={cIdx}
                                    className="py-1.5 px-2.5 text-slate-700 max-w-[180px] truncate"
                                    title={row[cIdx] || ''}
                                  >
                                    {row[cIdx] || '—'}
                                  </td>
                                ))}
                              </tr>
                            ))}
                          </tbody>
                        </table>
                      </div>
                    </div>
                  )}
                </div>
              </div>

              {/* Footer */}
              <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex flex-wrap items-center justify-between gap-3 shrink-0">
                <span className="text-xs text-slate-600">
                  预计导入 <strong>{xlsxSelectedSheets.length}</strong> 个 Sheet · 约{' '}
                  <strong>{selectedRowTotal}</strong> 条合规义务（将自动按当前向量引擎计算语义向量）
                </span>
                <div className="flex items-center gap-2">
                  <button
                    disabled={xlsxCommitting}
                    onClick={() => setXlsxPreview(null)}
                    className="px-4 py-2 rounded-lg text-xs text-slate-600 hover:bg-slate-200/70"
                  >
                    取消
                  </button>
                  <button
                    disabled={xlsxCommitting || xlsxSelectedSheets.length === 0}
                    onClick={handleCommitXlsxImport}
                    className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white text-xs font-semibold shadow-sm"
                  >
                    {xlsxCommitting ? (
                      <>
                        <Loader2 className="w-3.5 h-3.5 animate-spin" />
                        正在导入并计算语义向量...
                      </>
                    ) : (
                      <>
                        <FileSpreadsheet className="w-3.5 h-3.5" />
                        开始导入并向量化
                      </>
                    )}
                  </button>
                </div>
              </div>
            </div>
          </div>
        );
      })()}

      {/* Create / Edit Rule Set Modal */}
      {showRuleSetModal && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">
              {editingRuleSetId ? '修改合规审查清单' : '新建合规审查清单'}
            </h3>
            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">清单名称</label>
                <input
                  value={ruleSetForm.name}
                  onChange={(e) => setRuleSetForm({ ...ruleSetForm, name: e.target.value })}
                  placeholder="例如：软件外包合同 · 我方甲方合规清单"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-3 gap-2">
                <div>
                  <label className="block text-slate-600 mb-1">文档类型</label>
                  <select
                    value={ruleSetForm.doc_type}
                    onChange={(e) => setRuleSetForm({ ...ruleSetForm, doc_type: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5"
                  >
                    {docTypes.map((dt) => (
                      <option key={dt.id} value={dt.code}>
                        {dt.name}
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">我方立场</label>
                  <select
                    value={ruleSetForm.party_stance}
                    onChange={(e) => setRuleSetForm({ ...ruleSetForm, party_stance: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5"
                  >
                    <option value="PARTY_A">我方甲方</option>
                    <option value="PARTY_B">我方乙方</option>
                    <option value="NEUTRAL">中立审查</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">版本号</label>
                  <input
                    value={ruleSetForm.version}
                    onChange={(e) => setRuleSetForm({ ...ruleSetForm, version: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2 py-1.5 font-mono"
                  />
                </div>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">适用说明</label>
                <textarea
                  rows={2}
                  value={ruleSetForm.description}
                  onChange={(e) => setRuleSetForm({ ...ruleSetForm, description: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              {editingRuleSetId && (
                <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={ruleSetForm.is_active}
                    onChange={(e) => setRuleSetForm({ ...ruleSetForm, is_active: e.target.checked })}
                    className="rounded border-slate-300 text-blue-600"
                  />
                  启用该审查清单（停用后工作台默认隐藏）
                </label>
              )}
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => {
                  setShowRuleSetModal(false);
                  setEditingRuleSetId(null);
                }}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleSubmitRuleSet}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                {editingRuleSetId ? '保存修改' : '创建清单'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Document Types CRUD Modal */}
      {showDocTypeModal && (() => {
        const kw = docTypeKeyword.trim().toLowerCase();
        const filteredDocTypes = kw
          ? docTypes.filter(
              (dt) =>
                dt.code.toLowerCase().includes(kw) ||
                dt.name.toLowerCase().includes(kw) ||
                (dt.description || '').toLowerCase().includes(kw)
            )
          : docTypes;

        return (
          <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-50 p-4">
            <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl max-w-3xl w-full max-h-[88vh] flex flex-col overflow-hidden">
              <div className="px-6 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between shrink-0">
                <div className="flex items-center gap-2.5">
                  <div className="w-8 h-8 rounded-lg bg-indigo-50 border border-indigo-200 text-indigo-600 flex items-center justify-center">
                    <Tags className="w-4 h-4" />
                  </div>
                  <div>
                    <h3 className="text-base font-bold text-slate-900">审查清单文档类型管理</h3>
                    <p className="text-[11px] text-slate-500">
                      增删改查自定义文档类型（如劳动合同、租赁合同、数据出境协议等），实时同步至清单与审查工作台。
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => setShowDocTypeModal(false)}
                  className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-500"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
                {/* Create / Edit Form */}
                <div className="p-4 rounded-xl bg-slate-50 border border-slate-200 space-y-3">
                  <div className="flex items-center justify-between">
                    <span className="font-bold text-slate-800">
                      {editingDocTypeId ? '编辑文档类型' : '新增文档类型'}
                    </span>
                    {editingDocTypeId && (
                      <button
                        type="button"
                        onClick={resetDocTypeForm}
                        className="text-[11px] text-blue-600 hover:underline"
                      >
                        取消编辑，切换为新增
                      </button>
                    )}
                  </div>
                  <div className="grid grid-cols-1 sm:grid-cols-12 gap-2.5">
                    <div className="sm:col-span-3">
                      <label className="block text-[11px] text-slate-600 mb-1">类型编码（英文）</label>
                      <input
                        value={docTypeForm.code}
                        onChange={(e) =>
                          setDocTypeForm({ ...docTypeForm, code: e.target.value.toUpperCase() })
                        }
                        placeholder="如 HR_CONTRACT"
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 font-mono"
                      />
                    </div>
                    <div className="sm:col-span-3">
                      <label className="block text-[11px] text-slate-600 mb-1">显示名称</label>
                      <input
                        value={docTypeForm.name}
                        onChange={(e) => setDocTypeForm({ ...docTypeForm, name: e.target.value })}
                        placeholder="如 劳动人事合同"
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div className="sm:col-span-4">
                      <label className="block text-[11px] text-slate-600 mb-1">适用场景说明</label>
                      <input
                        value={docTypeForm.description}
                        onChange={(e) =>
                          setDocTypeForm({ ...docTypeForm, description: e.target.value })
                        }
                        placeholder="简述该类文档适用范围"
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label className="block text-[11px] text-slate-600 mb-1">排序</label>
                      <input
                        type="number"
                        value={docTypeForm.sort_order}
                        onChange={(e) =>
                          setDocTypeForm({ ...docTypeForm, sort_order: Number(e.target.value) })
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5"
                      />
                    </div>
                  </div>
                  <div className="flex justify-end">
                    <button
                      type="button"
                      onClick={handleSubmitDocType}
                      className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white font-medium"
                    >
                      {editingDocTypeId ? <Save className="w-3.5 h-3.5" /> : <Plus className="w-3.5 h-3.5" />}
                      {editingDocTypeId ? '保存修改' : '添加文档类型'}
                    </button>
                  </div>
                </div>

                {/* Search & Table */}
                <div className="space-y-2.5">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-bold text-slate-800">已有文档类型（共 {docTypes.length} 种）</span>
                    <div className="relative">
                      <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                      <input
                        value={docTypeKeyword}
                        onChange={(e) => setDocTypeKeyword(e.target.value)}
                        placeholder="搜索编码或名称..."
                        className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-48 focus:outline-none focus:ring-2 focus:ring-blue-500"
                      />
                    </div>
                  </div>

                  <div className="border border-slate-200 rounded-xl overflow-hidden">
                    <table className="w-full text-left border-collapse">
                      <thead>
                        <tr className="bg-slate-50 border-b border-slate-200 text-slate-500">
                          <th className="py-2.5 px-3.5 font-medium">编码</th>
                          <th className="py-2.5 px-3.5 font-medium">类型名称</th>
                          <th className="py-2.5 px-3.5 font-medium">说明</th>
                          <th className="py-2.5 px-3 font-medium">关联统计</th>
                          <th className="py-2.5 px-3.5 font-medium text-right">操作</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {filteredDocTypes.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="py-8 text-center text-slate-400">
                              暂无匹配的文档类型
                            </td>
                          </tr>
                        ) : (
                          filteredDocTypes.map((dt) => (
                            <tr
                              key={dt.id}
                              className={`hover:bg-slate-50/70 ${
                                editingDocTypeId === dt.id ? 'bg-blue-50/60' : ''
                              }`}
                            >
                              <td className="py-2.5 px-3.5 font-mono font-semibold text-slate-700 whitespace-nowrap">
                                {dt.code}
                              </td>
                              <td className="py-2.5 px-3.5 font-semibold text-slate-900 whitespace-nowrap">
                                {dt.name}
                              </td>
                              <td className="py-2.5 px-3.5 text-slate-500 max-w-xs truncate" title={dt.description}>
                                {dt.description || '—'}
                              </td>
                              <td className="py-2.5 px-3 text-slate-500 whitespace-nowrap">
                                {dt.rule_set_count} 清单 / {dt.task_count} 任务
                              </td>
                              <td className="py-2.5 px-3.5 text-right whitespace-nowrap">
                                <div className="inline-flex items-center gap-1">
                                  <button
                                    type="button"
                                    onClick={() => {
                                      setEditingDocTypeId(dt.id);
                                      setDocTypeForm({
                                        code: dt.code,
                                        name: dt.name,
                                        description: dt.description || '',
                                        sort_order: dt.sort_order || 0,
                                      });
                                    }}
                                    className="p-1.5 rounded text-slate-400 hover:text-blue-600 hover:bg-blue-50"
                                    title="编辑类型"
                                  >
                                    <Edit3 className="w-3.5 h-3.5" />
                                  </button>
                                  <button
                                    type="button"
                                    onClick={() => handleDeleteDocType(dt)}
                                    className="p-1.5 rounded text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                                    title="删除类型"
                                  >
                                    <Trash2 className="w-3.5 h-3.5" />
                                  </button>
                                </div>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>
              </div>

              <div className="px-6 py-3 border-t border-slate-200 bg-slate-50 flex justify-end shrink-0">
                <button
                  onClick={() => setShowDocTypeModal(false)}
                  className="px-4 py-1.5 rounded-lg text-xs font-medium bg-slate-900 hover:bg-slate-800 text-white"
                >
                  完成关闭
                </button>
              </div>
            </div>
          </div>
        );
      })()}
    </div>
  );
}
