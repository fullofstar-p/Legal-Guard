import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  Download,
  FileWarning,
  Flag,
  HelpCircle,
  Loader2,
  Scale,
  ShieldCheck,
  Sparkles,
} from 'lucide-react';
import { api } from '../api/client';
import type { AuditFinding, ReviewWorkspaceData } from '../types';

interface ReviewPageProps {
  taskId: string;
  onBack: () => void;
}

type FilterKey = 'ALL' | 'FOCUS' | 'NON_COMPLIANT' | 'MISSING' | 'UNCERTAIN' | 'COMPLIANT';

const STATUS_META: Record<
  string,
  { label: string; badge: string; border: string; highlight: string }
> = {
  NON_COMPLIANT: {
    label: '不合规',
    badge: 'bg-rose-100 text-rose-800 border-rose-200',
    border: 'border-l-rose-500',
    highlight: 'bg-rose-50 border-rose-300 ring-1 ring-rose-300',
  },
  MISSING: {
    label: '条款缺失',
    badge: 'bg-orange-100 text-orange-800 border-orange-200',
    border: 'border-l-orange-500',
    highlight: 'bg-orange-50 border-orange-300',
  },
  UNCERTAIN: {
    label: '存疑待核',
    badge: 'bg-amber-100 text-amber-800 border-amber-200',
    border: 'border-l-amber-500',
    highlight: 'bg-amber-50 border-amber-300 ring-1 ring-amber-300',
  },
  COMPLIANT: {
    label: '合规',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-200',
    border: 'border-l-emerald-500',
    highlight: 'bg-emerald-50/70 border-emerald-300',
  },
};

const SEV_META: Record<string, { label: string; cls: string }> = {
  HIGH: { label: '高风险 · 红线阻断', cls: 'bg-rose-600 text-white' },
  MEDIUM: { label: '中风险 · 建议修改', cls: 'bg-amber-500 text-white' },
  LOW: { label: '低风险 · 优化提示', cls: 'bg-slate-200 text-slate-700' },
};

function ConfidenceBadge({ finding }: { finding: AuditFinding }) {
  const cls =
    finding.confidence_level === 'HIGH'
      ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
      : finding.confidence_level === 'MEDIUM'
      ? 'bg-amber-50 text-amber-800 border-amber-200'
      : 'bg-rose-50 text-rose-800 border-rose-300';
  const label =
    finding.confidence_level === 'HIGH'
      ? '高置信'
      : finding.confidence_level === 'MEDIUM'
      ? '中置信'
      : '低置信 · 需人工核实';

  return (
    <span className={`inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-semibold border ${cls}`}>
      {label} {finding.confidence_pct}%
    </span>
  );
}

export function ReviewPage({ taskId, onBack }: ReviewPageProps) {
  const [data, setData] = useState<ReviewWorkspaceData | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<FilterKey>('ALL');
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [fpModalFinding, setFpModalFinding] = useState<AuditFinding | null>(null);
  const [fpReason, setFpReason] = useState('');
  const [fpSaveException, setFpSaveException] = useState(true);
  const [toast, setToast] = useState('');

  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const loadData = async () => {
    try {
      const res = await api.getReview(taskId);
      setData(res);
      if (!activeFindingId && res.findings.length > 0) {
        setActiveFindingId(res.findings[0].id);
      }
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadData();
  }, [taskId]);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(''), 3000);
  };

  const filteredFindings = useMemo(() => {
    if (!data) return [];
    return data.findings.filter((f) => {
      if (filter === 'ALL') return true;
      if (filter === 'FOCUS') {
        return (
          f.human_review_status !== 'FALSE_POSITIVE' &&
          ((f.effective_status !== 'COMPLIANT' && f.severity === 'HIGH') ||
            f.confidence_score < 0.65)
        );
      }
      return f.effective_status === filter;
    });
  }, [data, filter]);

  const activeFinding = useMemo(
    () => data?.findings.find((f) => f.id === activeFindingId) || null,
    [data, activeFindingId]
  );

  // Map block_id -> highest priority finding on that block
  const blockFindingMap = useMemo(() => {
    const map = new Map<string, AuditFinding>();
    for (const f of data?.findings || []) {
      if (!f.block_id || f.human_review_status === 'FALSE_POSITIVE') continue;
      const prev = map.get(f.block_id);
      if (!prev || prev.effective_status === 'COMPLIANT') {
        map.set(f.block_id, f);
      }
    }
    return map;
  }, [data]);

  const selectFinding = (f: AuditFinding) => {
    setActiveFindingId(f.id);
    if (f.block_id && blockRefs.current[f.block_id]) {
      blockRefs.current[f.block_id]?.scrollIntoView({ behavior: 'smooth', block: 'center' });
    }
  };

  const handleAction = async (
    f: AuditFinding,
    status: 'ACCEPTED' | 'OVERRIDDEN' | 'FALSE_POSITIVE',
    overrideStatus?: string,
    notes = '',
    saveException = false
  ) => {
    await api.updateFindingReview(taskId, f.id, {
      human_review_status: status,
      human_override_status: overrideStatus,
      human_notes: notes,
      save_as_exception: saveException,
    });
    await loadData();
    if (status === 'ACCEPTED') showToast('已采纳修改建议，将写入导出报告与 Word 批注');
    if (status === 'OVERRIDDEN') showToast('已人工改判该条款合规状态');
    if (status === 'FALSE_POSITIVE') {
      showToast(saveException ? '已标为误报并沉淀为规则例外案例（Few-shot）' : '已标记为误报');
    }
  };

  if (loading) {
    return (
      <div className="h-full flex items-center justify-center text-slate-500 gap-2">
        <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
        <span>正在本地还原实体并加载双栏审阅台...</span>
      </div>
    );
  }

  if (!data) return null;

  return (
    <div className="h-full flex flex-col">
      {/* Top Action & Summary Bar */}
      <div className="bg-white border-b border-slate-200 px-5 py-3 flex flex-wrap items-center justify-between gap-3">
        <div className="flex items-center gap-3 min-w-0">
          <button
            onClick={onBack}
            className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-slate-900"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              <h1 className="text-sm font-bold text-slate-900 truncate max-w-md">
                {data.task.file_name}
              </h1>
              <span className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium">
                {data.task.doc_type} · {data.task.party_stance}
              </span>
              {data.task.used_demo_mode && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  本地演示引擎
                </span>
              )}
            </div>
            {/* Four-state counters */}
            <div className="flex items-center gap-3 mt-1 text-xs">
              <span className="text-emerald-700 font-medium">合规 {data.counts.compliant}</span>
              <span className="text-rose-700 font-semibold">不合规 {data.counts.non_compliant}</span>
              <span className="text-orange-700 font-semibold">条款缺失 {data.counts.missing}</span>
              <span className="text-amber-700 font-semibold">存疑待核 {data.counts.uncertain}</span>
              <span className="text-slate-400">· 已在本地自动还原真实主体名称</span>
            </div>
          </div>
        </div>

        {/* Export Buttons */}
        <div className="flex items-center gap-2">
          <a
            href={`/api/tasks/${taskId}/export/report-docx`}
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
          >
            <Download className="w-3.5 h-3.5" />
            导出汇总报告 Word
          </a>
          {data.task.can_export_annotated_docx && (
            <a
              href={`/api/tasks/${taskId}/export/annotated-docx`}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold shadow-sm"
            >
              <Download className="w-3.5 h-3.5" />
              导出带原生批注 Word
            </a>
          )}
        </div>
      </div>

      {toast && (
        <div className="bg-slate-900 text-white text-xs px-6 py-2 flex items-center gap-2">
          <CheckCircle2 className="w-3.5 h-3.5 text-emerald-400" />
          <span>{toast}</span>
        </div>
      )}

      {/* Dual-Pane Split Layout */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
        {/* LEFT PANE: Original Restored Document with Highlight Anchors */}
        <div className="lg:col-span-6 overflow-y-auto p-6 bg-slate-100/80 border-r border-slate-200">
          <div className="max-w-3xl mx-auto bg-white rounded-xl border border-slate-200 shadow-sm p-7 space-y-3">
            <div className="flex items-center justify-between pb-3 border-b border-slate-100 text-xs text-slate-500">
              <span className="font-medium text-slate-700">原文高亮对照视图（真实实体已本地还原）</span>
              <span>点击高亮段落或右侧卡片联动定位</span>
            </div>

            {data.blocks.map((blk) => {
              const linked = blockFindingMap.get(blk.id);
              const isSelected = activeFinding?.block_id === blk.id;
              const statusStyle = linked ? STATUS_META[linked.effective_status] : null;

              const containerCls = isSelected
                ? `rounded-lg p-3 border-2 transition-all ${
                    linked?.effective_status === 'NON_COMPLIANT'
                      ? 'bg-rose-50 border-rose-500 shadow-sm'
                      : linked?.effective_status === 'UNCERTAIN'
                      ? 'bg-amber-50 border-amber-500 shadow-sm'
                      : 'bg-blue-50 border-blue-500 shadow-sm'
                  }`
                : linked && linked.effective_status !== 'COMPLIANT'
                ? `rounded-lg p-2.5 border cursor-pointer transition-all ${statusStyle?.highlight || ''}`
                : 'py-1 px-1';

              return (
                <div
                  key={blk.id}
                  ref={(el) => {
                    blockRefs.current[blk.id] = el;
                  }}
                  onClick={() => {
                    if (linked) setActiveFindingId(linked.id);
                  }}
                  className={containerCls}
                >
                  {linked && linked.effective_status !== 'COMPLIANT' && (
                    <div className="flex items-center justify-between mb-1.5">
                      <span
                        className={`text-[10px] font-semibold px-1.5 py-0.5 rounded border ${statusStyle?.badge}`}
                      >
                        {linked.rule_code} · {statusStyle?.label} · 置信度 {linked.confidence_pct}%
                      </span>
                      <span className="text-[10px] text-slate-400">第 {blk.page_num} 页</span>
                    </div>
                  )}

                  {blk.block_type === 'heading' ? (
                    <h3 className="text-base font-bold text-slate-900">{blk.text}</h3>
                  ) : blk.block_type === 'table' ? (
                    <pre className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs font-mono whitespace-pre-wrap text-slate-700 overflow-x-auto">
                      {blk.text}
                    </pre>
                  ) : (
                    <p className="text-sm text-slate-800 leading-relaxed whitespace-pre-wrap">
                      {blk.text}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* RIGHT PANE: Filterable Explainable Confidence Cards */}
        <div className="lg:col-span-6 flex flex-col min-h-0 bg-slate-50">
          {/* Filter Pills */}
          <div className="px-5 py-3 bg-white border-b border-slate-200 flex flex-wrap gap-1.5">
            {(
              [
                ['ALL', `全部 (${data.counts.total})`],
                ['FOCUS', `聚焦高风险与低置信 (${data.counts.focus_high_or_low_conf})`],
                ['NON_COMPLIANT', `不合规 (${data.counts.non_compliant})`],
                ['MISSING', `条款缺失 (${data.counts.missing})`],
                ['UNCERTAIN', `存疑待核 (${data.counts.uncertain})`],
                ['COMPLIANT', `合规 (${data.counts.compliant})`],
              ] as Array<[FilterKey, string]>
            ).map(([k, label]) => (
              <button
                key={k}
                onClick={() => setFilter(k)}
                className={`px-2.5 py-1 rounded-full text-xs font-medium transition-colors ${
                  filter === k
                    ? k === 'FOCUS'
                      ? 'bg-rose-600 text-white'
                      : 'bg-slate-900 text-white'
                    : 'bg-slate-100 text-slate-600 hover:bg-slate-200'
                }`}
              >
                {label}
              </button>
            ))}
          </div>

          {/* Cards List */}
          <div className="flex-1 overflow-y-auto p-5 space-y-3.5">
            {filteredFindings.length === 0 ? (
              <div className="p-8 text-center text-sm text-slate-400 bg-white rounded-xl border border-slate-200">
                当前筛选条件下暂无审查项。
              </div>
            ) : (
              filteredFindings.map((f) => {
                const isSelected = activeFindingId === f.id;
                const sm = STATUS_META[f.effective_status] || STATUS_META.UNCERTAIN;
                const sev = SEV_META[f.severity] || SEV_META.MEDIUM;
                const bd = f.confidence_breakdown;
                const isFP = f.human_review_status === 'FALSE_POSITIVE';

                return (
                  <div
                    key={f.id}
                    onClick={() => selectFinding(f)}
                    className={`bg-white rounded-xl border border-l-4 p-4 cursor-pointer transition-all ${
                      sm.border
                    } ${
                      isSelected
                        ? 'border-blue-500 ring-2 ring-blue-100 shadow-md'
                        : 'border-slate-200 hover:border-slate-300 shadow-sm'
                    } ${isFP ? 'opacity-55' : ''}`}
                  >
                    {/* Header badges */}
                    <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                      <div className="flex flex-wrap items-center gap-1.5">
                        <span className={`px-2 py-0.5 rounded text-[11px] font-semibold border ${sm.badge}`}>
                          {sm.label}
                        </span>
                        {f.effective_status !== 'COMPLIANT' && (
                          <span className={`px-2 py-0.5 rounded text-[11px] font-medium ${sev.cls}`}>
                            {sev.label}
                          </span>
                        )}
                        {f.engine_source === 'RAG_SCAN' && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                            <Sparkles className="w-3 h-3" />
                            RAG 兜底发现
                          </span>
                        )}
                        {isFP && (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-slate-200 text-slate-700 font-medium">
                            已标误报
                          </span>
                        )}
                        {f.human_review_status === 'ACCEPTED' && (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-emerald-100 text-emerald-800 font-medium">
                            已采纳
                          </span>
                        )}
                      </div>
                      <ConfidenceBadge finding={f} />
                    </div>

                    {/* Rule Title */}
                    <div className="font-semibold text-sm text-slate-900 flex items-center gap-1.5">
                      {f.effective_status === 'NON_COMPLIANT' && <AlertCircle className="w-4 h-4 text-rose-600 shrink-0" />}
                      {f.effective_status === 'MISSING' && <FileWarning className="w-4 h-4 text-orange-600 shrink-0" />}
                      {f.effective_status === 'UNCERTAIN' && <HelpCircle className="w-4 h-4 text-amber-600 shrink-0" />}
                      {f.effective_status === 'COMPLIANT' && <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />}
                      <span>
                        {f.rule_code} · {f.rule_title}
                      </span>
                    </div>

                    {/* Multi-dimensional Confidence Breakdown Strip */}
                    {bd?.summary_tags && bd.summary_tags.length > 0 && (
                      <div className="mt-2 flex flex-wrap items-center gap-1.5 text-[11px]">
                        {bd.hallucination_breaker_triggered && (
                          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-100 text-rose-800 font-semibold">
                            <AlertTriangle className="w-3 h-3" />
                            触发防幻觉熔断
                          </span>
                        )}
                        {bd.summary_tags.map((tag, idx) => (
                          <span
                            key={idx}
                            className="px-2 py-0.5 rounded bg-slate-100 text-slate-600 border border-slate-200/70"
                          >
                            {tag}
                          </span>
                        ))}
                      </div>
                    )}

                    {/* Expanded 4-dimension scores when active */}
                    {isSelected && bd && (
                      <div className="mt-2.5 grid grid-cols-4 gap-2 p-2.5 rounded-lg bg-slate-50 border border-slate-200/80 text-[11px]">
                        <div>
                          <div className="text-slate-400">原文锚定(35%)</div>
                          <div className="font-semibold text-slate-800">{Math.round((bd.grounding_score || 0) * 100)}%</div>
                        </div>
                        <div>
                          <div className="text-slate-400">规则客观(20%)</div>
                          <div className="font-semibold text-slate-800">{Math.round((bd.rule_clarity_score || 0) * 100)}%</div>
                        </div>
                        <div>
                          <div className="text-slate-400">复核一致(30%)</div>
                          <div className="font-semibold text-slate-800">{Math.round((bd.consistency_score || 0) * 100)}%</div>
                        </div>
                        <div>
                          <div className="text-slate-400">推理清晰(15%)</div>
                          <div className="font-semibold text-slate-800">{Math.round((bd.llm_rubric_score || 0) * 100)}%</div>
                        </div>
                      </div>
                    )}

                    {/* Analysis & Suggestion */}
                    <p className="mt-2.5 text-xs text-slate-700 leading-relaxed">{f.analysis}</p>

                    {f.effective_status !== 'COMPLIANT' && f.suggestion && (
                      <div className="mt-2.5 p-2.5 rounded-lg bg-blue-50/70 border border-blue-100 text-xs text-blue-950">
                        <span className="font-semibold text-blue-800">修改建议：</span>
                        {f.suggestion}
                      </div>
                    )}

                    {/* Verifier Secondary Review Box */}
                    {f.verifier_notes && (
                      <div
                        className={`mt-2 p-2.5 rounded-lg border text-xs ${
                          f.verifier_verdict === 'OVERTURNED'
                            ? 'bg-amber-50 border-amber-200 text-amber-900'
                            : 'bg-slate-50 border-slate-200 text-slate-700'
                        }`}
                      >
                        <div className="flex items-center gap-1 font-semibold mb-0.5">
                          <Scale className="w-3.5 h-3.5" />
                          <span>
                            二次独立复核（Verifier）：
                            {f.verifier_verdict === 'AGREED'
                              ? '结论一致'
                              : f.verifier_verdict === 'OVERTURNED'
                              ? '存在分歧 · 建议法务拍板'
                              : '附条件保留'}
                          </span>
                        </div>
                        <p className="leading-relaxed">{f.verifier_notes}</p>
                      </div>
                    )}

                    {/* Source Citation & Reviewer Action Bar */}
                    <div className="mt-3 pt-2.5 border-t border-slate-100 flex flex-wrap items-center justify-between gap-2">
                      <span className="text-[11px] text-slate-400 truncate max-w-[260px]" title={f.source_citation}>
                        依据：{f.source_citation || f.rule_code}
                      </span>

                      <div
                        className="flex items-center gap-1.5"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {f.effective_status !== 'COMPLIANT' && (
                          <>
                            <button
                              onClick={() => handleAction(f, 'ACCEPTED')}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200"
                            >
                              <Check className="w-3 h-3" />
                              采纳建议
                            </button>
                            <button
                              onClick={() => handleAction(f, 'OVERRIDDEN', 'COMPLIANT', '人工复核改判为合规')}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-slate-100 text-slate-700 hover:bg-slate-200"
                            >
                              <ShieldCheck className="w-3 h-3" />
                              改判合规
                            </button>
                            <button
                              onClick={() => {
                                setFpModalFinding(f);
                                setFpReason('');
                                setFpSaveException(true);
                              }}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-rose-50 text-rose-700 hover:bg-rose-100 border border-rose-200"
                            >
                              <Flag className="w-3 h-3" />
                              标误报
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  </div>
                );
              })
            )}
          </div>
        </div>
      </div>

      {/* False Positive Feedback Modal */}
      {fpModalFinding && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-4">
            <div>
              <h3 className="text-base font-bold text-slate-900">标记误报并沉淀例外案例</h3>
              <p className="text-xs text-slate-500 mt-1">
                针对规则「{fpModalFinding.rule_code} {fpModalFinding.rule_title}」，填写原因后可沉淀为规则例外（Few-shot），避免后续审查重复误报。
              </p>
            </div>
            <textarea
              rows={3}
              value={fpReason}
              onChange={(e) => setFpReason(e.target.value)}
              placeholder="例如：该战略供应商已获采购总监特批允许 6 个月质保期，属于业务可接受例外..."
              className="w-full rounded-lg border border-slate-300 p-2.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            {fpModalFinding.rule_id && (
              <label className="flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={fpSaveException}
                  onChange={(e) => setFpSaveException(e.target.checked)}
                  className="rounded border-slate-300 text-blue-600"
                />
                同时沉淀到合规知识库「已沉淀例外案例」
              </label>
            )}
            <div className="flex justify-end gap-2 pt-1">
              <button
                onClick={() => setFpModalFinding(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={async () => {
                  const target = fpModalFinding;
                  setFpModalFinding(null);
                  await handleAction(
                    target,
                    'FALSE_POSITIVE',
                    undefined,
                    fpReason || '法务复核确认为误报',
                    fpSaveException
                  );
                }}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-rose-600 hover:bg-rose-700 text-white"
              >
                确认标记误报
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
