import { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileText,
  Loader2,
  RefreshCw,
  Search,
  ShieldAlert,
  Sparkles,
  Square,
  Trash2,
  UploadCloud,
} from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { Pagination } from '../components/Pagination';
import { ReAuditModal } from '../components/ReAuditModal';
import type { DashboardData, DocTypeItem, RuleSet, TaskListItem } from '../types';

interface WorkbenchPageProps {
  dashboard: DashboardData | null;
  ruleSets: RuleSet[];
  docTypes?: DocTypeItem[];
  onRefresh: () => void;
  onOpenDesensitization: (taskId: string) => void;
  onOpenReview: (taskId: string) => void;
}

const DOC_TYPE_LABEL: Record<string, string> = {
  PURCHASE: '采购合同',
  SALES: '销售合同',
  NDA: '保密协议 NDA',
  PROPOSAL: '技术方案',
  BIDDING: '招投标方案',
};

const STANCE_LABEL: Record<string, string> = {
  PARTY_A: '我方甲方',
  PARTY_B: '我方乙方',
  NEUTRAL: '中立审查',
};

export function WorkbenchPage({
  dashboard,
  ruleSets,
  docTypes = [],
  onRefresh,
  onOpenDesensitization,
  onOpenReview,
}: WorkbenchPageProps) {
  const docTypeLabel = (code: string) =>
    docTypes.find((d) => d.code === code)?.name || DOC_TYPE_LABEL[code] || code;
  const { notify, confirm } = useFeedback();
  const [tasks, setTasks] = useState<TaskListItem[]>([]);
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(10);
  const [total, setTotal] = useState(0);
  const [totalPages, setTotalPages] = useState(1);
  const [keyword, setKeyword] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [selectedTaskIds, setSelectedTaskIds] = useState<string[]>([]);

  const [selectedRuleSetIds, setSelectedRuleSetIds] = useState<string[]>([]);
  const [amountStrategy, setAmountStrategy] = useState<'RANGE' | 'STRICT' | 'KEEP'>('RANGE');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState('');
  const [reAuditTarget, setReAuditTarget] = useState<TaskListItem | null>(null);
  const [reAuditing, setReAuditing] = useState(false);
  const fileInputRef = useRef<HTMLInputElement>(null);

  const activeRuleSets = ruleSets.filter((r) => r.is_active);
  const selectableRuleSets = activeRuleSets.length > 0 ? activeRuleSets : ruleSets;

  useEffect(() => {
    if (selectableRuleSets.length > 0 && selectedRuleSetIds.length === 0) {
      setSelectedRuleSetIds([selectableRuleSets[0].id]);
    }
  }, [selectableRuleSets, selectedRuleSetIds.length]);

  const toggleRuleSetSelection = (id: string) => {
    setSelectedRuleSetIds((prev) => {
      if (prev.includes(id)) {
        if (prev.length === 1) return prev; // Keep at least one selected
        return prev.filter((x) => x !== id);
      }
      return [...prev, id];
    });
  };

  const loadTasks = useCallback(async () => {
    try {
      const res = await api.listTasks({
        page,
        page_size: pageSize,
        keyword: keyword.trim() || undefined,
        status: statusFilter || undefined,
      });
      setTasks(res.items);
      setTotal(res.total);
      setTotalPages(res.total_pages);
      if (res.page !== page) setPage(res.page);
    } catch (err) {
      console.error(err);
    }
  }, [page, pageSize, keyword, statusFilter]);

  useEffect(() => {
    loadTasks();
    const timer = setInterval(loadTasks, 5000);
    return () => clearInterval(timer);
  }, [loadTasks, dashboard?.user.username]);

  const handleUploadSubmit = async () => {
    if (!selectedFile) {
      setError('请先选择需要审查的合同或方案文件（.doc / .docx / .pptx / .xlsx / .pdf / .txt / .md）');
      notify('warning', '请先选择待审文件');
      return;
    }
    if (selectedRuleSetIds.length === 0) {
      setError('请至少选择一个适用的合规规则集');
      return;
    }
    setError('');
    setUploading(true);
    try {
      const res = await api.uploadTask(selectedFile, selectedRuleSetIds, amountStrategy);
      const fname = selectedFile.name;
      setSelectedFile(null);
      notify('success', '文档解析与本地脱敏完成', `已创建审查任务《${fname}》，请确认脱敏实体后放行`);
      onRefresh();
      onOpenDesensitization(res.task_id);
    } catch (err) {
      const msg = err instanceof Error ? err.message : '上传解析失败';
      setError(msg);
      notify('error', '文档上传解析失败', msg);
    } finally {
      setUploading(false);
    }
  };

  const handleReAuditTask = (t: TaskListItem) => {
    setReAuditTarget(t);
  };

  const handleConfirmReAudit = async (ruleSetIds: string[]) => {
    if (!reAuditTarget) return;
    setReAuditing(true);
    try {
      await api.reAuditTask(reAuditTarget.id, ruleSetIds);
      const targetId = reAuditTarget.id;
      const targetName = reAuditTarget.file_name;
      setReAuditTarget(null);
      notify('info', '已按所选规则集启动重新审查', `正在并发核查《${targetName}》`);
      onRefresh();
      onOpenDesensitization(targetId);
    } catch (err) {
      notify('error', '重新审查失败', err instanceof Error ? err.message : undefined);
    } finally {
      setReAuditing(false);
    }
  };

  const handleCancelAuditTask = async (t: TaskListItem) => {
    const ok = await confirm({
      title: '确认中止正在运行的审查任务？',
      description: `将立即中止《${t.file_name}》的 AI 并发审查并退回至「待脱敏确认」状态，随后可调整规则集或模型重新发起审查。`,
      confirmText: '确认中止审查',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.cancelAuditTask(t.id);
      notify('warning', '已中止审查任务', `《${t.file_name}》已退回待脱敏确认状态`);
      onRefresh();
      loadTasks();
    } catch (err) {
      notify('error', '中止任务失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteTask = async (t: TaskListItem) => {
    const ok = await confirm({
      title: '确认删除审查任务？',
      description: `删除任务《${t.file_name}》将同时清除其审查结论、脱敏映射库与本地暂存原件，此操作不可恢复。`,
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteTask(t.id);
      setSelectedTaskIds((prev) => prev.filter((id) => id !== t.id));
      notify('success', '审查任务已删除', `已移除《${t.file_name}》及相关敏感缓存`);
      onRefresh();
      loadTasks();
    } catch (err) {
      notify('error', '删除任务失败', err instanceof Error ? err.message : '请稍后重试');
    }
  };

  const handleBatchDeleteTasks = async () => {
    if (selectedTaskIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量删除选中的 ${selectedTaskIds.length} 个审查任务？`,
      description: '将同时永久删除所选任务的审查报告、脱敏映射表及本地暂存文件，此操作不可恢复。',
      confirmText: `确认删除 (${selectedTaskIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteTasks(selectedTaskIds);
      setSelectedTaskIds([]);
      notify('success', `已批量删除 ${res.deleted_count} 个审查任务`);
      onRefresh();
      loadTasks();
    } catch (err) {
      notify('error', '批量删除任务失败', err instanceof Error ? err.message : undefined);
    }
  };

  const allTasksOnPageSelected =
    tasks.length > 0 && tasks.every((t) => selectedTaskIds.includes(t.id));

  const toggleAllTasksOnPage = () => {
    if (allTasksOnPageSelected) {
      const pageIds = new Set(tasks.map((t) => t.id));
      setSelectedTaskIds((prev) => prev.filter((id) => !pageIds.has(id)));
    } else {
      setSelectedTaskIds((prev) => Array.from(new Set([...prev, ...tasks.map((t) => t.id)])));
    }
  };

  const toggleTaskSelect = (id: string) => {
    setSelectedTaskIds((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  const totalSelectedRules = ruleSets
    .filter((r) => selectedRuleSetIds.includes(r.id))
    .reduce((acc, r) => acc + r.published_count, 0);

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Page Title */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">合规审查工作台</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            上传待审合同或技术方案，先在本地完成三层实体脱敏与人工放行，再启动全文锚点批量 + RAG 双引擎分析。
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
          {dashboard?.embedding_provider && (
            <span
              className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-lg border text-xs ${
                dashboard.embedding_provider === 'LOCAL_HASH'
                  ? 'bg-slate-100 border-slate-200 text-slate-600'
                  : 'bg-emerald-50 border-emerald-200 text-emerald-800 font-medium'
              }`}
            >
              语义向量：
              {dashboard.embedding_provider === 'OLLAMA'
                ? `纯离线 Ollama (${dashboard.embedding_model})`
                : dashboard.embedding_provider === 'OPENAI_COMPAT'
                ? `语义 API (${dashboard.embedding_model})`
                : '轻量字词兜底（建议配 Ollama bge-m3）'}
            </span>
          )}
          {dashboard?.llm_mode === 'DEMO' && (
            <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-900 text-xs">
              <Sparkles className="w-3.5 h-3.5 text-amber-600 shrink-0" />
              <span>
                当前为<strong>本地演示模式</strong>（无法推理自定义 Excel 规则）· 请在「模型与向量网关」接入免费智谱 glm-4.7-flash 或本地 Ollama
              </span>
            </div>
          )}
        </div>
      </div>

      {/* KPI Summary Cards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>累计提交审查文档</span>
            <FileCheck2 className="w-4 h-4 text-blue-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900">{dashboard?.kpi.total_docs ?? 0}</span>
            <span className="text-xs text-slate-500">份</span>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>拦截高风险红线</span>
            <ShieldAlert className="w-4 h-4 text-rose-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-rose-600">
              {dashboard?.kpi.high_risk_intercepted ?? 0}
            </span>
            <span className="text-xs text-slate-500">处</span>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>平均单份审查耗时</span>
            <Clock className="w-4 h-4 text-emerald-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900">{dashboard?.kpi.avg_seconds ?? 42}</span>
            <span className="text-xs text-slate-500">秒</span>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm">
          <div className="flex items-center justify-between text-slate-500 text-xs font-medium">
            <span>已发布合规审查规则</span>
            <CheckCircle2 className="w-4 h-4 text-indigo-600" />
          </div>
          <div className="mt-2 flex items-baseline gap-1.5">
            <span className="text-2xl font-bold text-slate-900">
              {dashboard?.kpi.published_rules ?? 0}
            </span>
            <span className="text-xs text-slate-500">条</span>
          </div>
        </div>
      </div>

      {/* Main Upload & Configuration Card */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <div className="flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">新建合规审查任务</h2>
          <span className="text-xs text-emerald-700 bg-emerald-50 border border-emerald-200 px-2 py-0.5 rounded-full">
            本地解析 · 原件不出内网
          </span>
        </div>

        {error && (
          <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-2">
            <AlertTriangle className="w-4 h-4 shrink-0" />
            <span>{error}</span>
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-stretch">
          {/* Drag-and-drop file box */}
          <div
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) setSelectedFile(f);
            }}
            className={`lg:col-span-5 border-2 border-dashed rounded-xl p-6 flex flex-col items-center justify-center text-center cursor-pointer transition-colors ${
              selectedFile
                ? 'border-blue-400 bg-blue-50/40'
                : 'border-slate-300 hover:border-blue-400 hover:bg-slate-50'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".doc,.docx,.pptx,.xlsx,.pdf,.txt,.md"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) setSelectedFile(f);
              }}
            />
            <UploadCloud className="w-9 h-9 text-blue-600 mx-auto mb-2.5" />
            {selectedFile ? (
              <div>
                <div className="text-sm font-semibold text-slate-900 break-all">{selectedFile.name}</div>
                <div className="text-xs text-slate-500 mt-1">
                  {(selectedFile.size / 1024).toFixed(1)} KB · 点击重新选择文件
                </div>
              </div>
            ) : (
              <div>
                <div className="text-sm font-medium text-slate-800">
                  点击或拖拽合同 / 方案文件到此处上传
                </div>
                <div className="text-xs text-slate-500 mt-1.5 leading-relaxed">
                  支持 <code className="text-slate-700">.doc / .docx</code>（.docx 支持原生批注回写）、
                  <code className="text-slate-700">.pptx</code>（幻灯片方案）、
                  <code className="text-slate-700">.xlsx</code>（多表清单）、
                  <code className="text-slate-700">.pdf</code>（{dashboard?.ocr_capabilities?.scanned_pdf_ready ? 'RapidOCR 就绪' : '文字型/Docker OCR'}）、
                  <code className="text-slate-700">.txt/.md</code>
                </div>
              </div>
            )}
          </div>

          {/* Right: Multi-RuleSet Selector & Amount Strategy */}
          <div className="lg:col-span-7 flex flex-col justify-between gap-4">
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <label className="text-xs font-medium text-slate-700">
                  适用合规规则集（支持多选业务领域，已选 {selectedRuleSetIds.length} 个 · 共 {totalSelectedRules} 条）
                </label>
                {selectableRuleSets.length > 1 && (
                  <button
                    type="button"
                    onClick={() =>
                      setSelectedRuleSetIds(
                        selectedRuleSetIds.length === selectableRuleSets.length
                          ? [selectableRuleSets[0].id]
                          : selectableRuleSets.map((r) => r.id)
                      )
                    }
                    className="text-[11px] text-blue-600 hover:underline"
                  >
                    {selectedRuleSetIds.length === selectableRuleSets.length ? '仅选首项' : '全选领域'}
                  </button>
                )}
              </div>
              <div className="max-h-36 overflow-y-auto rounded-lg border border-slate-300 bg-slate-50/50 p-2 grid grid-cols-1 sm:grid-cols-2 gap-1.5">
                {selectableRuleSets.map((rs) => {
                  const checked = selectedRuleSetIds.includes(rs.id);
                  return (
                    <label
                      key={rs.id}
                      className={`flex items-center justify-between gap-2 px-2.5 py-1.5 rounded-md cursor-pointer text-xs transition-colors ${
                        checked
                          ? 'bg-blue-50 text-blue-900 border border-blue-200 font-medium'
                          : 'hover:bg-white text-slate-700 border border-transparent'
                      }`}
                    >
                      <span className="flex items-center gap-2 min-w-0">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleRuleSetSelection(rs.id)}
                          className="rounded border-slate-300 text-blue-600 shrink-0"
                        />
                        <span className="truncate">{rs.name}</span>
                      </span>
                      <span className="text-[10px] text-slate-500 shrink-0">
                        {rs.published_count}条 · {STANCE_LABEL[rs.party_stance] || rs.party_stance}
                      </span>
                    </label>
                  );
                })}
              </div>
              <p className="text-[11px] text-slate-500 mt-1">
                支持按业务领域自由组合勾选（规则超 30 条时自动启用语义预筛）。
              </p>
            </div>

            <div className="flex flex-wrap items-end justify-between gap-4">
              <div className="flex-1 min-w-[260px]">
                <label className="block text-xs font-medium text-slate-700 mb-1.5">
                  合同金额脱敏策略（违约金比例/账期默认保留）
                </label>
                <div className="grid grid-cols-3 gap-1.5 bg-slate-100 p-1 rounded-lg">
                  {(
                    [
                      ['RANGE', '区间化(推荐)'],
                      ['STRICT', '严格隐藏'],
                      ['KEEP', '保留原值'],
                    ] as const
                  ).map(([key, label]) => (
                    <button
                      key={key}
                      type="button"
                      onClick={() => setAmountStrategy(key)}
                      className={`py-1.5 px-2 rounded-md text-xs font-medium transition-colors ${
                        amountStrategy === key
                          ? 'bg-white text-blue-700 shadow-sm'
                          : 'text-slate-600 hover:text-slate-900'
                      }`}
                    >
                      {label}
                    </button>
                  ))}
                </div>
              </div>

              <button
                onClick={handleUploadSubmit}
                disabled={uploading}
                className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-medium shadow-sm transition-colors shrink-0"
              >
                {uploading ? (
                  <>
                    <Loader2 className="w-4 h-4 animate-spin" />
                    正在本地解析与脱敏...
                  </>
                ) : (
                  <>
                    开始本地解析与脱敏
                    <ArrowRight className="w-4 h-4" />
                  </>
                )}
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Recent Audit Tasks Table with Search + Status Filter + Server Pagination */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-base font-semibold text-slate-900">审查任务列表</h2>
            <span className="text-xs text-slate-500">
              {dashboard?.user.role === 'BUSINESS'
                ? '仅显示您本人提交的审查任务（RBAC 隔离）'
                : '法务/管理员全局视图'}
            </span>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {selectedTaskIds.length > 0 && (
              <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-xs">
                <span className="text-rose-800 font-medium">已选 {selectedTaskIds.length} 项</span>
                <button
                  onClick={handleBatchDeleteTasks}
                  className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-700 text-white font-medium"
                >
                  <Trash2 className="w-3 h-3" />
                  批量删除
                </button>
                <button
                  onClick={() => setSelectedTaskIds([])}
                  className="text-rose-700 hover:underline"
                >
                  取消
                </button>
              </div>
            )}
            <div className="relative">
              <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
              <input
                type="text"
                value={keyword}
                onChange={(e) => {
                  setKeyword(e.target.value);
                  setPage(1);
                }}
                placeholder="按文档名搜索..."
                className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-48 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => {
                setStatusFilter(e.target.value);
                setPage(1);
              }}
              className="rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-700 focus:outline-none focus:ring-2 focus:ring-blue-500"
            >
              <option value="">全部状态</option>
              <option value="AWAITING_CONFIRM">待脱敏确认</option>
              <option value="AUDITING">AI 审查中</option>
              <option value="COMPLETED">已完成</option>
              <option value="FAILED">执行失败</option>
            </select>
          </div>
        </div>

        {tasks.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-400">
            {keyword || statusFilter
              ? '未找到匹配条件的审查任务。'
              : '暂无审查记录，请在上方上传合同或方案文档开始首次合规审查。'}
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-xs text-slate-500">
                  <th className="py-3 pl-5 pr-2 w-10">
                    <input
                      type="checkbox"
                      checked={allTasksOnPageSelected}
                      onChange={toggleAllTasksOnPage}
                      className="rounded border-slate-300 text-blue-600 cursor-pointer"
                    />
                  </th>
                  <th className="py-3 px-3 font-medium">文档名称</th>
                  <th className="py-3 px-4 font-medium">适用规则集与立场</th>
                  <th className="py-3 px-4 font-medium">当前状态</th>
                  <th className="py-3 px-4 font-medium">风险概览</th>
                  <th className="py-3 px-4 font-medium">创建时间</th>
                  <th className="py-3 px-5 font-medium text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {tasks.map((t) => (
                  <tr
                    key={t.id}
                    className={`hover:bg-slate-50/70 ${
                      selectedTaskIds.includes(t.id) ? 'bg-blue-50/40' : ''
                    }`}
                  >
                    <td className="py-3.5 pl-5 pr-2">
                      <input
                        type="checkbox"
                        checked={selectedTaskIds.includes(t.id)}
                        onChange={() => toggleTaskSelect(t.id)}
                        className="rounded border-slate-300 text-blue-600 cursor-pointer"
                      />
                    </td>
                    <td className="py-3.5 px-3">
                      <div className="font-medium text-slate-900 flex items-center gap-2">
                        <FileText className="w-4 h-4 text-slate-400 shrink-0" />
                        <span className="truncate max-w-xs">{t.file_name}</span>
                      </div>
                      {t.used_demo_mode && t.status === 'COMPLETED' && (
                        <span className="inline-block mt-0.5 text-[10px] text-amber-700 bg-amber-50 border border-amber-200 px-1.5 rounded">
                          本地演示模式
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-xs text-slate-600">
                      {t.rule_sets && t.rule_sets.length > 0 ? (
                        <div
                          className="space-y-1 max-w-[260px]"
                          title={t.rule_sets
                            .map(
                              (rs) =>
                                `${rs.name}（${docTypeLabel(rs.doc_type)} · ${STANCE_LABEL[rs.party_stance] || rs.party_stance}）`
                            )
                            .join('\n')}
                        >
                          <div className="flex flex-wrap items-center gap-1">
                            {t.rule_sets.slice(0, 2).map((rs) => (
                              <span
                                key={rs.id}
                                className="inline-block max-w-[160px] truncate px-2 py-0.5 rounded bg-indigo-50 text-indigo-800 border border-indigo-200 font-medium text-[11px]"
                              >
                                {rs.name.replace(/\s*·\s*合规义务清单$/, '')}
                              </span>
                            ))}
                            {t.rule_sets.length > 2 && (
                              <span className="inline-block px-1.5 py-0.5 rounded bg-slate-100 text-slate-600 border border-slate-200 text-[10px] font-medium">
                                +{t.rule_sets.length - 2}
                              </span>
                            )}
                          </div>
                          <div className="text-[11px] text-slate-500">
                            {Array.from(
                              new Set(t.rule_sets.map((rs) => docTypeLabel(rs.doc_type)))
                            ).join(' / ')}{' '}
                            ·{' '}
                            {Array.from(
                              new Set(
                                t.rule_sets.map(
                                  (rs) => STANCE_LABEL[rs.party_stance] || rs.party_stance
                                )
                              )
                            ).join(' / ')}
                          </div>
                        </div>
                      ) : (
                        <span>
                          {docTypeLabel(t.doc_type)} · {STANCE_LABEL[t.party_stance] || t.party_stance}
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4">
                      {t.status === 'AWAITING_CONFIRM' && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-amber-50 text-amber-700 border border-amber-200">
                          待脱敏确认
                        </span>
                      )}
                      {t.status === 'AUDITING' && (
                        <div className="space-y-1">
                          <span className="inline-flex items-center gap-1 text-xs font-medium text-blue-700">
                            <Loader2 className="w-3.5 h-3.5 animate-spin" />
                            AI 双引擎审查中 {t.progress_pct}%
                          </span>
                          <div className="w-32 h-1.5 bg-slate-200 rounded-full overflow-hidden">
                            <div
                              className="h-full bg-blue-600 transition-all"
                              style={{ width: `${t.progress_pct}%` }}
                            />
                          </div>
                        </div>
                      )}
                      {t.status === 'COMPLETED' && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-emerald-50 text-emerald-700 border border-emerald-200">
                          已完成
                        </span>
                      )}
                      {t.status === 'FAILED' && (
                        <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-xs font-medium bg-rose-50 text-rose-700 border border-rose-200">
                          执行失败
                        </span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-xs">
                      {t.status === 'COMPLETED' ? (
                        <div className="flex flex-wrap gap-1.5">
                          {t.summary.non_compliant > 0 && (
                            <span className="px-2 py-0.5 rounded bg-rose-50 text-rose-700 font-medium">
                              不合规 {t.summary.non_compliant}
                            </span>
                          )}
                          {t.summary.missing > 0 && (
                            <span className="px-2 py-0.5 rounded bg-orange-50 text-orange-700 font-medium">
                              缺失 {t.summary.missing}
                            </span>
                          )}
                          {t.summary.uncertain > 0 && (
                            <span className="px-2 py-0.5 rounded bg-amber-50 text-amber-700 font-medium">
                              存疑 {t.summary.uncertain}
                            </span>
                          )}
                          <span className="px-2 py-0.5 rounded bg-emerald-50 text-emerald-700">
                            合规 {t.summary.compliant}
                          </span>
                        </div>
                      ) : (
                        <span className="text-slate-400">—</span>
                      )}
                    </td>
                    <td className="py-3.5 px-4 text-xs text-slate-500">
                      {t.created_at ? new Date(t.created_at).toLocaleString('zh-CN') : '—'}
                    </td>
                    <td className="py-3.5 px-5 text-right">
                      <div className="inline-flex items-center gap-2">
                        {t.status === 'AWAITING_CONFIRM' && (
                          <button
                            onClick={() => onOpenDesensitization(t.id)}
                            className="text-xs font-medium text-amber-700 hover:text-amber-900 bg-amber-50 hover:bg-amber-100 border border-amber-200 px-3 py-1.5 rounded-lg"
                          >
                            去确认脱敏
                          </button>
                        )}
                        {t.status === 'AUDITING' && (
                          <>
                            <button
                              onClick={() => onOpenDesensitization(t.id)}
                              className="text-xs font-medium text-blue-700 hover:text-blue-900 px-2.5 py-1.5"
                            >
                              查看进度
                            </button>
                            <button
                              onClick={() => handleCancelAuditTask(t)}
                              title="手动中止本次 AI 审查"
                              className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-medium"
                            >
                              <Square className="w-3 h-3" />
                              中止
                            </button>
                          </>
                        )}
                        {t.status === 'COMPLETED' && (
                          <button
                            onClick={() => onOpenReview(t.id)}
                            className="text-xs font-medium text-blue-700 hover:text-white bg-blue-50 hover:bg-blue-600 border border-blue-200 px-3 py-1.5 rounded-lg transition-colors"
                          >
                            进入双栏审阅台
                          </button>
                        )}
                        {(t.status === 'COMPLETED' || t.status === 'FAILED') && (
                          <button
                            onClick={() => handleReAuditTask(t)}
                            title="按最新规则与模型重新审查"
                            className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-lg border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 text-xs font-medium"
                          >
                            <RefreshCw className="w-3.5 h-3.5" />
                            重审
                          </button>
                        )}
                        <button
                          onClick={() => handleDeleteTask(t)}
                          title="删除审查任务"
                          className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                        >
                          <Trash2 className="w-3.5 h-3.5" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        <Pagination
          page={page}
          pageSize={pageSize}
          total={total}
          totalPages={totalPages}
          pageSizeOptions={[5, 10, 20, 50]}
          onPageChange={setPage}
          onPageSizeChange={(sz) => {
            setPageSize(sz);
            setPage(1);
          }}
        />
      </div>

      <ReAuditModal
        open={Boolean(reAuditTarget)}
        fileName={reAuditTarget?.file_name || ''}
        ruleSets={ruleSets}
        initialRuleSetIds={reAuditTarget?.rule_set_ids || []}
        submitting={reAuditing}
        onClose={() => setReAuditTarget(null)}
        onConfirm={handleConfirmReAudit}
      />
    </div>
  );
}
