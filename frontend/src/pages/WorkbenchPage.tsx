import { useEffect, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FileCheck2,
  FileText,
  Loader2,
  ShieldAlert,
  Sparkles,
  UploadCloud,
} from 'lucide-react';
import { api } from '../api/client';
import type { DashboardData, RuleSet, TaskListItem } from '../types';

interface WorkbenchPageProps {
  dashboard: DashboardData | null;
  ruleSets: RuleSet[];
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
  onRefresh,
  onOpenDesensitization,
  onOpenReview,
}: WorkbenchPageProps) {
  const [tasks, setTasks] = useState<TaskListItem[]>([]);
  const [selectedRuleSetId, setSelectedRuleSetId] = useState<string>('');
  const [amountStrategy, setAmountStrategy] = useState<'RANGE' | 'STRICT' | 'KEEP'>('RANGE');
  const [selectedFile, setSelectedFile] = useState<File | null>(null);
  const [uploading, setUploading] = useState(false);
  const [sampleLoading, setSampleLoading] = useState<string | null>(null);
  const [error, setError] = useState('');
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (ruleSets.length > 0 && !selectedRuleSetId) {
      setSelectedRuleSetId(ruleSets[0].id);
    }
  }, [ruleSets, selectedRuleSetId]);

  const loadTasks = async () => {
    try {
      const list = await api.listTasks();
      setTasks(list);
    } catch (err) {
      console.error(err);
    }
  };

  useEffect(() => {
    loadTasks();
    const timer = setInterval(loadTasks, 4000);
    return () => clearInterval(timer);
  }, [dashboard?.user.username]);

  const handleUploadSubmit = async () => {
    if (!selectedFile) {
      setError('请先选择需要审查的合同或方案文件（.docx / .pdf / .txt / .md）');
      return;
    }
    if (!selectedRuleSetId) {
      setError('请选择适用的合规规则集');
      return;
    }
    setError('');
    setUploading(true);
    try {
      const res = await api.uploadTask(selectedFile, selectedRuleSetId, amountStrategy);
      setSelectedFile(null);
      onRefresh();
      onOpenDesensitization(res.task_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '上传解析失败');
    } finally {
      setUploading(false);
    }
  };

  const handleRunSample = async (sampleKey: string) => {
    setError('');
    setSampleLoading(sampleKey);
    try {
      const res = await api.createFromSample(sampleKey, undefined, amountStrategy);
      onRefresh();
      onOpenDesensitization(res.task_id);
    } catch (err) {
      setError(err instanceof Error ? err.message : '载入样本失败');
    } finally {
      setSampleLoading(null);
    }
  };

  const selectedRuleSet = ruleSets.find((r) => r.id === selectedRuleSetId);

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-6">
      {/* Page Title */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">合规审查工作台</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            上传待审合同或技术方案，先在本地完成三层实体脱敏与人工放行，再启动 Checklist + RAG 双引擎分析。
          </p>
        </div>
        {dashboard?.llm_mode === 'DEMO' && (
          <div className="inline-flex items-center gap-2 px-3 py-1.5 rounded-lg bg-amber-50 border border-amber-200 text-amber-800 text-xs">
            <Sparkles className="w-3.5 h-3.5 text-amber-600" />
            <span>当前为本地零 Key 演示模式 · 可在「系统与模型设置」接入 DeepSeek / 通义千问 API</span>
          </div>
        )}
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

      {/* Main Upload + Quick Sample Row */}
      <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
        {/* Upload & Configuration Card */}
        <div className="lg:col-span-2 bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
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

          {/* Drag-and-drop file box */}
          <div
            onClick={() => fileInputRef.current?.click()}
            onDragOver={(e) => e.preventDefault()}
            onDrop={(e) => {
              e.preventDefault();
              const f = e.dataTransfer.files?.[0];
              if (f) setSelectedFile(f);
            }}
            className={`border-2 border-dashed rounded-xl p-6 text-center cursor-pointer transition-colors ${
              selectedFile
                ? 'border-blue-400 bg-blue-50/40'
                : 'border-slate-300 hover:border-blue-400 hover:bg-slate-50'
            }`}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".docx,.pdf,.txt,.md"
              className="hidden"
              onChange={(e) => {
                const f = e.target.files?.[0];
                if (f) setSelectedFile(f);
              }}
            />
            <UploadCloud className="w-8 h-8 text-blue-600 mx-auto mb-2" />
            {selectedFile ? (
              <div>
                <div className="text-sm font-semibold text-slate-900">{selectedFile.name}</div>
                <div className="text-xs text-slate-500 mt-1">
                  {(selectedFile.size / 1024).toFixed(1)} KB · 点击重新选择文件
                </div>
              </div>
            ) : (
              <div>
                <div className="text-sm font-medium text-slate-800">
                  点击或拖拽合同 / 方案文件到此处上传
                </div>
                <div className="text-xs text-slate-500 mt-1">
                  支持 <code className="text-slate-700">.docx</code>（推荐，支持原生批注回写）、
                  <code className="text-slate-700">.pdf</code>、<code className="text-slate-700">.txt/.md</code>
                </div>
              </div>
            )}
          </div>

          {/* Stance / RuleSet & Amount Strategy */}
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            <div>
              <label className="block text-xs font-medium text-slate-700 mb-1.5">
                适用规则集（按文档类型 × 我方立场隔离）
              </label>
              <select
                value={selectedRuleSetId}
                onChange={(e) => setSelectedRuleSetId(e.target.value)}
                className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-800 focus:outline-none focus:ring-2 focus:ring-blue-500"
              >
                {ruleSets.map((rs) => (
                  <option key={rs.id} value={rs.id}>
                    {rs.name} ({rs.version} · {rs.published_count}条)
                  </option>
                ))}
              </select>
              {selectedRuleSet && (
                <p className="text-[11px] text-slate-500 mt-1">
                  类型：{DOC_TYPE_LABEL[selectedRuleSet.doc_type] || selectedRuleSet.doc_type} · 立场：
                  {STANCE_LABEL[selectedRuleSet.party_stance] || selectedRuleSet.party_stance}
                </p>
              )}
            </div>

            <div>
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
              <p className="text-[11px] text-slate-500 mt-1">
                区间化将精确金额替换为如 <code className="text-slate-700">[金额_约100万-500万区间]</code>，兼顾保密与审批阈值判定。
              </p>
            </div>
          </div>

          <div className="flex justify-end pt-1">
            <button
              onClick={handleUploadSubmit}
              disabled={uploading}
              className="inline-flex items-center gap-2 px-5 py-2.5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-medium shadow-sm transition-colors"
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

        {/* One-Click Demo Sample Launcher */}
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex flex-col">
          <div className="flex items-center gap-2 mb-1">
            <Sparkles className="w-4 h-4 text-blue-600" />
            <h2 className="text-base font-semibold text-slate-900">一键体验内置真实样本</h2>
          </div>
          <p className="text-xs text-slate-500 mb-4">
            系统已预置真实 Word（.docx）样本，含敏感实体、表格、合规条款、红线违约、缺失条款与 RAG 兜底陷阱，零配置即可跑通全链路。
          </p>
          <div className="space-y-3 flex-1">
            {(dashboard?.samples || []).map((sample) => (
              <div
                key={sample.key}
                className="p-3.5 rounded-lg border border-slate-200 bg-slate-50/70 hover:border-blue-300 transition-colors"
              >
                <div className="flex items-start gap-2.5">
                  <FileText className="w-4 h-4 text-blue-600 shrink-0 mt-0.5" />
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-semibold text-slate-900 truncate">{sample.title}</div>
                    <p className="text-[11px] text-slate-500 mt-1 leading-relaxed">{sample.desc}</p>
                    <button
                      onClick={() => handleRunSample(sample.key)}
                      disabled={sampleLoading !== null}
                      className="mt-2.5 inline-flex items-center gap-1.5 text-xs font-medium text-blue-700 hover:text-blue-800"
                    >
                      {sampleLoading === sample.key ? (
                        <>
                          <Loader2 className="w-3.5 h-3.5 animate-spin" />
                          正在解析样本...
                        </>
                      ) : (
                        <>
                          载入样本并进入脱敏网关
                          <ArrowRight className="w-3.5 h-3.5" />
                        </>
                      )}
                    </button>
                  </div>
                </div>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Recent Audit Tasks Table */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex items-center justify-between">
          <h2 className="text-base font-semibold text-slate-900">最近审查任务</h2>
          <span className="text-xs text-slate-500">
            {dashboard?.user.role === 'BUSINESS' ? '仅显示您本人提交的审查任务（RBAC 隔离）' : '法务/管理员全局视图'}
          </span>
        </div>

        {tasks.length === 0 ? (
          <div className="p-10 text-center text-sm text-slate-400">
            暂无审查记录，请上传文档或点击右侧「一键体验内置真实样本」开始首次审查。
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-xs text-slate-500">
                  <th className="py-3 px-5 font-medium">文档名称</th>
                  <th className="py-3 px-4 font-medium">类型与立场</th>
                  <th className="py-3 px-4 font-medium">当前状态</th>
                  <th className="py-3 px-4 font-medium">风险概览</th>
                  <th className="py-3 px-4 font-medium">创建时间</th>
                  <th className="py-3 px-5 font-medium text-right">操作</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 text-sm">
                {tasks.map((t) => (
                  <tr key={t.id} className="hover:bg-slate-50/70">
                    <td className="py-3.5 px-5">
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
                      {DOC_TYPE_LABEL[t.doc_type] || t.doc_type} · {STANCE_LABEL[t.party_stance] || t.party_stance}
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
                      {t.status === 'AWAITING_CONFIRM' && (
                        <button
                          onClick={() => onOpenDesensitization(t.id)}
                          className="text-xs font-medium text-amber-700 hover:text-amber-900 bg-amber-50 hover:bg-amber-100 border border-amber-200 px-3 py-1.5 rounded-lg"
                        >
                          去确认脱敏
                        </button>
                      )}
                      {t.status === 'AUDITING' && (
                        <button
                          onClick={() => onOpenDesensitization(t.id)}
                          className="text-xs font-medium text-blue-700 hover:text-blue-900 px-3 py-1.5"
                        >
                          查看进度
                        </button>
                      )}
                      {t.status === 'COMPLETED' && (
                        <button
                          onClick={() => onOpenReview(t.id)}
                          className="text-xs font-medium text-blue-700 hover:text-white bg-blue-50 hover:bg-blue-600 border border-blue-200 px-3 py-1.5 rounded-lg transition-colors"
                        >
                          进入双栏审阅台
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
