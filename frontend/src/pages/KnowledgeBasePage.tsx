import { useEffect, useState } from 'react';
import {
  BookOpen,
  FileUp,
  Layers,
  Loader2,
  Plus,
  Search,
  Sparkles,
  Trash2,
} from 'lucide-react';
import { api } from '../api/client';
import type { ComplianceRule, KBDocumentItem, RuleSet, UserInfo } from '../types';

interface KnowledgeBasePageProps {
  ruleSets: RuleSet[];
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
  currentUser,
  onRuleSetsChanged,
}: KnowledgeBasePageProps) {
  const [tab, setTab] = useState<'checklist' | 'rag' | 'exceptions'>('checklist');
  const [selectedSetId, setSelectedSetId] = useState<string>('');
  const [rules, setRules] = useState<ComplianceRule[]>([]);
  const [kbDocs, setKbDocs] = useState<KBDocumentItem[]>([]);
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
  const [showAddRule, setShowAddRule] = useState(false);
  const [newRule, setNewRule] = useState({
    rule_code: 'CUS-001',
    title: '',
    category: '通用条款',
    check_type: 'SEMANTIC_RISK',
    default_severity: 'HIGH',
    standard_desc: '',
    redline_desc: '',
    keywords: '',
  });
  const [msg, setMsg] = useState('');
  const canEdit = currentUser?.role !== 'BUSINESS';

  useEffect(() => {
    if (ruleSets.length > 0 && !selectedSetId) {
      setSelectedSetId(ruleSets[0].id);
    }
  }, [ruleSets, selectedSetId]);

  const loadRules = async (rsId: string) => {
    if (!rsId) return;
    const list = await api.listRules(rsId);
    setRules(list);
  };

  const loadKBDocs = async () => {
    const docs = await api.listKBDocuments();
    setKbDocs(docs);
  };

  const loadExceptions = async () => {
    const list = await api.listExceptions();
    setExceptions(list);
  };

  useEffect(() => {
    if (selectedSetId) loadRules(selectedSetId);
  }, [selectedSetId]);

  useEffect(() => {
    if (tab === 'rag') loadKBDocs();
    if (tab === 'exceptions') loadExceptions();
  }, [tab]);

  const handleCreateRule = async () => {
    if (!selectedSetId || !newRule.title.trim() || !newRule.standard_desc.trim()) return;
    try {
      await api.createRule(selectedSetId, {
        ...newRule,
        keywords: newRule.keywords
          .split(/[,，\s]+/)
          .map((s) => s.trim())
          .filter(Boolean),
        status: 'PUBLISHED',
      });
      setShowAddRule(false);
      setNewRule({
        rule_code: 'CUS-002',
        title: '',
        category: '通用条款',
        check_type: 'SEMANTIC_RISK',
        default_severity: 'HIGH',
        standard_desc: '',
        redline_desc: '',
        keywords: '',
      });
      loadRules(selectedSetId);
      onRuleSetsChanged();
      setMsg('新合规规则已发布生效');
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '创建失败');
    }
  };

  const handleToggleRuleStatus = async (r: ComplianceRule) => {
    const next = r.status === 'PUBLISHED' ? 'DRAFT' : 'PUBLISHED';
    await api.updateRule(r.id, { status: next });
    loadRules(selectedSetId);
    onRuleSetsChanged();
  };

  const handleDeleteRule = async (ruleId: string) => {
    await api.deleteRule(ruleId);
    loadRules(selectedSetId);
    onRuleSetsChanged();
  };

  const handleUploadPolicy = async (file: File) => {
    setUploadingKB(true);
    try {
      const res = await api.uploadKBDocument(file, '', 'GENERAL');
      await loadKBDocs();
      setMsg(`《${res.title}》已完成本地切片与向量化入库（共 ${res.chunk_count} 个条文切片）`);
    } catch (err) {
      setMsg(err instanceof Error ? err.message : '上传失败');
    } finally {
      setUploadingKB(false);
    }
  };

  const handleSearchKB = async () => {
    if (!searchQuery.trim()) return;
    const res = await api.searchKB(searchQuery, 5);
    setSearchResults(res);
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
          当前角色为「业务经办人」，仅可只读浏览合规规则集。如需维护规则或上传制度文档，请在左下角切换为法务审核员或系统管理员。
        </div>
      )}

      {msg && (
        <div className="p-3 rounded-lg bg-blue-50 border border-blue-200 text-blue-800 text-xs flex justify-between">
          <span>{msg}</span>
          <button onClick={() => setMsg('')} className="underline">
            关闭
          </button>
        </div>
      )}

      {/* TAB 1: STRUCTURED CHECKLIST */}
      {tab === 'checklist' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Rule Set Sidebar */}
          <div className="lg:col-span-3 space-y-2.5">
            <div className="text-xs font-semibold text-slate-500 px-1">按「文档类型 × 我方立场」分组</div>
            {ruleSets.map((rs) => (
              <button
                key={rs.id}
                onClick={() => setSelectedSetId(rs.id)}
                className={`w-full text-left p-3.5 rounded-xl border transition-all ${
                  selectedSetId === rs.id
                    ? 'bg-blue-50 border-blue-400 shadow-sm'
                    : 'bg-white border-slate-200 hover:border-slate-300'
                }`}
              >
                <div className="font-semibold text-sm text-slate-900">{rs.name}</div>
                <div className="flex items-center gap-2 mt-1.5 text-[11px] text-slate-500">
                  <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono">
                    {rs.version}
                  </span>
                  <span>已发布 {rs.published_count} / {rs.rule_count} 条</span>
                </div>
              </button>
            ))}
          </div>

          {/* Rules Table */}
          <div className="lg:col-span-9 bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
            <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
              <div className="flex items-center gap-2">
                <Layers className="w-4 h-4 text-blue-600" />
                <h2 className="text-sm font-bold text-slate-900">
                  {ruleSets.find((r) => r.id === selectedSetId)?.name || '审查规则列表'}
                </h2>
              </div>
              {canEdit && (
                <button
                  onClick={() => setShowAddRule(true)}
                  className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
                >
                  <Plus className="w-3.5 h-3.5" />
                  新增审查规则
                </button>
              )}
            </div>

            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-xs text-slate-500">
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
                  {rules.map((r) => (
                    <tr key={r.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-4 font-mono font-semibold text-slate-700 whitespace-nowrap">
                        {r.rule_code}
                      </td>
                      <td className="py-3 px-4">
                        <div className="font-semibold text-slate-900">{r.title}</div>
                        <div className="text-[11px] text-slate-400 mt-0.5">
                          {r.category} · 绑定法条 {r.source_chunk_count} · 例外案例 {r.exception_count}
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
                        <td className="py-3 px-4 text-right">
                          <button
                            onClick={() => handleDeleteRule(r.id)}
                            className="p-1 text-slate-400 hover:text-rose-600"
                            title="删除规则"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: LOCAL VECTOR KB (RAG) */}
      {tab === 'rag' && (
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
          {/* Left: Uploaded Policy Docs & Local Chunk Upload */}
          <div className="lg:col-span-7 space-y-4">
            {canEdit && (
              <div className="bg-white rounded-xl border border-slate-200 p-4 flex items-center justify-between gap-4">
                <div>
                  <div className="text-sm font-semibold text-slate-900">导入公司制度 / 法律法规原文</div>
                  <div className="text-xs text-slate-500 mt-0.5">
                    上传后自动在本地切片并计算向量（数据不出内网），供 RAG 兜底引擎检索溯源。
                  </div>
                </div>
                <label className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium cursor-pointer shrink-0">
                  {uploadingKB ? <Loader2 className="w-4 h-4 animate-spin" /> : <FileUp className="w-4 h-4" />}
                  {uploadingKB ? '本地向量化中...' : '上传制度文档'}
                  <input
                    type="file"
                    accept=".docx,.pdf,.txt,.md"
                    className="hidden"
                    onChange={(e) => {
                      const f = e.target.files?.[0];
                      if (f) handleUploadPolicy(f);
                    }}
                  />
                </label>
              </div>
            )}

            {kbDocs.map((doc) => (
              <div key={doc.id} className="bg-white rounded-xl border border-slate-200 p-5 space-y-3 shadow-sm">
                <div className="flex items-start justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <BookOpen className="w-4 h-4 text-blue-600" />
                    <h3 className="text-sm font-bold text-slate-900">{doc.title}</h3>
                  </div>
                  <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-600">
                    {doc.chunk_count} 个本地切片
                  </span>
                </div>
                <div className="space-y-2 max-h-64 overflow-y-auto pr-1">
                  {doc.chunks.map((c) => (
                    <div key={c.id} className="p-2.5 rounded-lg bg-slate-50 border border-slate-200/70 text-xs">
                      <div className="font-semibold text-slate-800">{c.section_title}</div>
                      <p className="text-slate-600 mt-1 leading-relaxed">{c.content}</p>
                    </div>
                  ))}
                </div>
              </div>
            ))}
          </div>

          {/* Right: Live Hybrid Search Tester */}
          <div className="lg:col-span-5 bg-white rounded-xl border border-slate-200 p-5 shadow-sm h-fit space-y-4">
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
                placeholder="例如：违约金上限、AGPL 开源组件、自动续约..."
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
              {searchResults.map((hit) => (
                <div key={hit.chunk_id} className="p-3 rounded-lg bg-blue-50/40 border border-blue-100 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-blue-900">{hit.section_title}</span>
                    <span className="font-mono text-[11px] text-blue-700 bg-blue-100 px-1.5 py-0.5 rounded">
                      相关度 {Math.round(hit.score * 100)}%
                    </span>
                  </div>
                  <div className="text-[11px] text-slate-400 mt-0.5">{hit.document_title}</div>
                  <p className="text-slate-700 mt-1.5 leading-relaxed">{hit.content}</p>
                </div>
              ))}
            </div>
          </div>
        </div>
      )}

      {/* TAB 3: LEARNED EXCEPTIONS */}
      {tab === 'exceptions' && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm p-5 space-y-3">
          <div className="flex items-center gap-2">
            <Sparkles className="w-4 h-4 text-blue-600" />
            <h2 className="text-sm font-bold text-slate-900">人工标误报沉淀的例外案例（Few-shot 持续进化）</h2>
          </div>
          {exceptions.length === 0 ? (
            <div className="p-8 text-center text-xs text-slate-400">
              暂无例外案例。当法务在双栏审阅台点击「标误报」并勾选沉淀后，案例会自动出现在这里并在下次审查同类规则时作为反向提示注入模型。
            </div>
          ) : (
            <div className="space-y-2.5">
              {exceptions.map((ex) => (
                <div
                  key={ex.id}
                  className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 flex items-start justify-between gap-4 text-xs"
                >
                  <div className="space-y-1">
                    <div className="font-semibold text-slate-900">
                      关联规则：{ex.rule_code} {ex.rule_title}
                    </div>
                    <div className="text-slate-600">原句摘录：{ex.quoted_text}</div>
                    <div className="text-emerald-700 font-medium">例外原因：{ex.reason}</div>
                    <div className="text-[11px] text-slate-400">记录人：{ex.created_by}</div>
                  </div>
                  {canEdit && (
                    <button
                      onClick={async () => {
                        await api.deleteException(ex.id);
                        loadExceptions();
                      }}
                      className="text-slate-400 hover:text-rose-600 p-1"
                    >
                      <Trash2 className="w-4 h-4" />
                    </button>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}

      {/* Add Rule Modal */}
      {showAddRule && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-lg w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">新增结构化审查规则</h3>
            <div className="grid grid-cols-2 gap-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">规则编号</label>
                <input
                  value={newRule.rule_code}
                  onChange={(e) => setNewRule({ ...newRule, rule_code: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">规则分类</label>
                <input
                  value={newRule.category}
                  onChange={(e) => setNewRule({ ...newRule, category: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">规则标题</label>
                <input
                  value={newRule.title}
                  onChange={(e) => setNewRule({ ...newRule, title: e.target.value })}
                  placeholder="例如：不可抗力通知期限要求"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">检查类型</label>
                <select
                  value={newRule.check_type}
                  onChange={(e) => setNewRule({ ...newRule, check_type: e.target.value })}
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
                  value={newRule.default_severity}
                  onChange={(e) => setNewRule({ ...newRule, default_severity: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                >
                  <option value="HIGH">高风险</option>
                  <option value="MEDIUM">中风险</option>
                  <option value="LOW">低风险</option>
                </select>
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">合规标准描述</label>
                <textarea
                  rows={2}
                  value={newRule.standard_desc}
                  onChange={(e) => setNewRule({ ...newRule, standard_desc: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">不合规红线条件</label>
                <textarea
                  rows={2}
                  value={newRule.redline_desc}
                  onChange={(e) => setNewRule({ ...newRule, redline_desc: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              <div className="col-span-2">
                <label className="block text-slate-600 mb-1">检索关键词（逗号分隔）</label>
                <input
                  value={newRule.keywords}
                  onChange={(e) => setNewRule({ ...newRule, keywords: e.target.value })}
                  placeholder="不可抗力, 书面通知, 免责"
                  className="w-full rounded-lg border border-slate-300 px-2.5 py-1.5"
                />
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowAddRule(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleCreateRule}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                发布规则
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
