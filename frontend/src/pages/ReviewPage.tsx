import { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertCircle,
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCheck,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Crosshair,
  Download,
  FileSpreadsheet,
  FileWarning,
  Flag,
  HelpCircle,
  Loader2,
  Pencil,
  Printer,
  RefreshCw,
  Scale,
  Search,
  ShieldCheck,
  Sparkles,
  Undo2,
  X,
} from 'lucide-react';
import { api, downloadAuthedFile, openAuthedHtmlPreview } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { ReAuditModal } from '../components/ReAuditModal';
import type { AuditFinding, DocTypeItem, ReviewWorkspaceData, RuleSet } from '../types';

interface ReviewPageProps {
  taskId: string;
  ruleSets?: RuleSet[];
  docTypes?: DocTypeItem[];
  onBack: () => void;
  onReAuditStarted?: (taskId: string) => void;
}

type FilterKey = 'ALL' | 'FOCUS' | 'NON_COMPLIANT' | 'MISSING' | 'UNCERTAIN' | 'COMPLIANT';

const STATUS_META: Record<
  string,
  {
    label: string;
    badge: string;
    activePill: string;
    cardBorder: string;
    idleBlock: string;
    activeBlock: string;
    activeMark: string;
    idleMark: string;
    flashClass: string;
  }
> = {
  NON_COMPLIANT: {
    label: '不合规',
    badge: 'bg-rose-100 text-rose-800 border-rose-300',
    activePill: 'bg-rose-600 text-white border-rose-700 shadow-sm',
    cardBorder: 'border-l-rose-500',
    idleBlock:
      'bg-rose-50/85 border border-rose-200 border-l-4 border-l-rose-500 hover:bg-rose-100/70 hover:border-rose-300',
    activeBlock:
      'bg-rose-100/85 border-2 border-rose-600 border-l-[6px] border-l-rose-600 ring-4 ring-rose-200/80 shadow-lg',
    activeMark:
      'bg-rose-300/90 text-rose-950 font-semibold px-1 py-0.5 rounded underline decoration-rose-600 decoration-2 underline-offset-2',
    idleMark: 'bg-rose-200/75 text-rose-950 px-0.5 rounded',
    flashClass: 'animate-focus-rose',
  },
  MISSING: {
    label: '条款缺失',
    badge: 'bg-orange-100 text-orange-800 border-orange-300',
    activePill: 'bg-orange-600 text-white border-orange-700 shadow-sm',
    cardBorder: 'border-l-orange-500',
    idleBlock: 'bg-orange-50/80 border border-orange-200 border-l-4 border-l-orange-500',
    activeBlock:
      'bg-orange-100/80 border-2 border-orange-600 border-l-[6px] border-l-orange-600 ring-4 ring-orange-200/80 shadow-lg',
    activeMark: 'bg-orange-300/80 text-orange-950 font-semibold px-1 py-0.5 rounded',
    idleMark: 'bg-orange-200/70 text-orange-950 px-0.5 rounded',
    flashClass: 'animate-focus-amber',
  },
  UNCERTAIN: {
    label: '存疑待核',
    badge: 'bg-amber-100 text-amber-800 border-amber-300',
    activePill: 'bg-amber-600 text-white border-amber-700 shadow-sm',
    cardBorder: 'border-l-amber-500',
    idleBlock:
      'bg-amber-50/85 border border-amber-200 border-l-4 border-l-amber-500 hover:bg-amber-100/70 hover:border-amber-300',
    activeBlock:
      'bg-amber-100/85 border-2 border-amber-600 border-l-[6px] border-l-amber-600 ring-4 ring-amber-200/80 shadow-lg',
    activeMark:
      'bg-amber-300/90 text-amber-950 font-semibold px-1 py-0.5 rounded underline decoration-amber-600 decoration-2 underline-offset-2',
    idleMark: 'bg-amber-200/75 text-amber-950 px-0.5 rounded',
    flashClass: 'animate-focus-amber',
  },
  COMPLIANT: {
    label: '合规',
    badge: 'bg-emerald-100 text-emerald-800 border-emerald-300',
    activePill: 'bg-emerald-600 text-white border-emerald-700 shadow-sm',
    cardBorder: 'border-l-emerald-500',
    idleBlock:
      'bg-emerald-50/45 border border-emerald-200/80 border-l-4 border-l-emerald-400 hover:bg-emerald-50/90',
    activeBlock:
      'bg-emerald-100/75 border-2 border-emerald-600 border-l-[6px] border-l-emerald-600 ring-4 ring-emerald-200/80 shadow-lg',
    activeMark:
      'bg-emerald-200/90 text-emerald-950 font-semibold px-1 py-0.5 rounded underline decoration-emerald-600 decoration-2 underline-offset-2',
    idleMark: 'bg-emerald-100/80 text-emerald-950 px-0.5 rounded',
    flashClass: 'animate-focus-emerald',
  },
};

const SEV_META: Record<string, { label: string; cls: string }> = {
  HIGH: { label: '高风险 · 红线阻断', cls: 'bg-rose-600 text-white' },
  MEDIUM: { label: '中风险 · 建议修改', cls: 'bg-amber-500 text-white' },
  LOW: { label: '低风险 · 优化提示', cls: 'bg-slate-200 text-slate-700' },
};

const SKIP_NORM_CHAR_RE = /[\s，。；：、,.!！?？“”"'‘’（）()【】\[\]《》<>—\-_]/;

function findQuoteRangeInText(text: string, quote: string): [number, number] | null {
  if (!text || !quote || quote.trim().length < 4) return null;

  // 1. Direct exact substring match
  const directIdx = text.indexOf(quote.trim());
  if (directIdx !== -1) {
    return [directIdx, directIdx + quote.trim().length];
  }

  // 2. Punctuation & whitespace tolerant match mapping normalized indices back to original offsets
  const normChars: string[] = [];
  const origOffsets: number[] = [];
  for (let i = 0; i < text.length; i++) {
    const ch = text[i];
    if (!SKIP_NORM_CHAR_RE.test(ch)) {
      normChars.push(ch.toLowerCase());
      origOffsets.push(i);
    }
  }
  const textNorm = normChars.join('');

  const quoteNormChars: string[] = [];
  for (let i = 0; i < quote.length; i++) {
    const ch = quote[i];
    if (!SKIP_NORM_CHAR_RE.test(ch)) {
      quoteNormChars.push(ch.toLowerCase());
    }
  }
  const quoteNorm = quoteNormChars.join('');
  if (quoteNorm.length < 4 || textNorm.length < 4) return null;

  const hit = textNorm.indexOf(quoteNorm);
  if (hit !== -1) {
    const startOrig = origOffsets[hit];
    const endOrig = origOffsets[hit + quoteNorm.length - 1] + 1;
    return [startOrig, endOrig];
  }

  // 3. Partial prefix/core probe if LLM trimmed or slightly altered the tail of the quote
  const probeLen = Math.min(quoteNorm.length, 24);
  if (probeLen >= 6) {
    const probe = quoteNorm.slice(0, probeLen);
    const probeHit = textNorm.indexOf(probe);
    if (probeHit !== -1) {
      const startOrig = origOffsets[probeHit];
      const endNormIdx = Math.min(textNorm.length - 1, probeHit + quoteNorm.length - 1);
      const endOrig = origOffsets[endNormIdx] + 1;
      return [startOrig, endOrig];
    }
  }

  return null;
}

function renderHighlightedParagraph(
  text: string,
  finding: AuditFinding | null,
  isSelected: boolean
) {
  if (!finding || !finding.quoted_text) return text;
  const range = findQuoteRangeInText(text, finding.quoted_text);
  if (!range) return text;

  const [start, end] = range;
  const sm = STATUS_META[finding.effective_status] || STATUS_META.UNCERTAIN;
  const markCls = isSelected ? sm.activeMark : sm.idleMark;

  return (
    <>
      {text.slice(0, start)}
      <mark className={markCls}>{text.slice(start, end)}</mark>
      {text.slice(end)}
    </>
  );
}

function scrollPaneToElement(
  container: HTMLDivElement | null,
  target: HTMLDivElement | null,
  behavior: ScrollBehavior = 'smooth'
) {
  if (!container || !target) return;
  const cRect = container.getBoundingClientRect();
  const tRect = target.getBoundingClientRect();
  const relativeTop = tRect.top - cRect.top + container.scrollTop;
  // Place target in the comfortable upper-middle ~26% of the pane (leaves room for sticky header)
  const offset = Math.min(container.clientHeight * 0.26, 150);
  const desiredTop = Math.max(0, relativeTop - offset);
  container.scrollTo({ top: desiredTop, behavior });
}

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

export function ReviewPage({
  taskId,
  ruleSets = [],
  docTypes = [],
  onBack,
  onReAuditStarted,
}: ReviewPageProps) {
  const docTypeName = (code: string) => docTypes.find((d) => d.code === code)?.name || code;
  const { notify, confirm } = useFeedback();
  const [data, setData] = useState<ReviewWorkspaceData | null>(null);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<FilterKey>('ALL');
  const [activeFindingId, setActiveFindingId] = useState<string | null>(null);
  const [pulseBlockId, setPulseBlockId] = useState<string | null>(null);
  const pulseTimerRef = useRef<number | null>(null);
  const [fpModalFinding, setFpModalFinding] = useState<AuditFinding | null>(null);
  const [fpReason, setFpReason] = useState('');
  const [fpSaveException, setFpSaveException] = useState(true);
  const [docSearch, setDocSearch] = useState('');
  const [exportScope, setExportScope] = useState<'all' | 'accepted'>('all');
  const [editingSuggestionId, setEditingSuggestionId] = useState<string | null>(null);
  const [editingSuggestionText, setEditingSuggestionText] = useState('');
  const [savingSuggestion, setSavingSuggestion] = useState(false);
  const [showReAuditModal, setShowReAuditModal] = useState(false);
  const [reAuditing, setReAuditing] = useState(false);

  const leftScrollRef = useRef<HTMLDivElement | null>(null);
  const rightScrollRef = useRef<HTMLDivElement | null>(null);
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const cardRefs = useRef<Record<string, HTMLDivElement | null>>({});
  const pendingRightScrollId = useRef<string | null>(null);
  const hasInitialScrolled = useRef(false);

  const loadData = async () => {
    try {
      const res = await api.getReview(taskId);
      setData(res);
      setActiveFindingId((prev) => {
        if (prev && res.findings.some((f) => f.id === prev)) return prev;
        // Prefer the first anchored risk finding on initial load so left pane highlights immediately
        const firstAnchored = res.findings.find(
          (f) => f.block_id && f.effective_status !== 'COMPLIANT'
        );
        return firstAnchored?.id || res.findings[0]?.id || null;
      });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    hasInitialScrolled.current = false;
    loadData();
  }, [taskId]);

  const fireBlockFlash = useCallback((blockId: string) => {
    if (pulseTimerRef.current) window.clearTimeout(pulseTimerRef.current);
    setPulseBlockId(null);
    requestAnimationFrame(() => {
      setPulseBlockId(blockId);
      pulseTimerRef.current = window.setTimeout(() => setPulseBlockId(null), 1150);
    });
  }, []);

  const triggerLeftFocus = useCallback(
    (blockId: string | null, behavior: ScrollBehavior = 'smooth') => {
      if (!blockId) return;
      const target = blockRefs.current[blockId];
      scrollPaneToElement(leftScrollRef.current, target, behavior);
      fireBlockFlash(blockId);
    },
    [fireBlockFlash]
  );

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

  // Ordered anchored actionable findings for Prev/Next stepping
  const anchoredFindings = useMemo(() => {
    if (!data) return [];
    const blockOrder = new Map(data.blocks.map((b) => [b.id, b.order_index]));
    return data.findings
      .filter((f) => f.block_id && f.human_review_status !== 'FALSE_POSITIVE')
      .sort((a, b) => (blockOrder.get(a.block_id!) ?? 9999) - (blockOrder.get(b.block_id!) ?? 9999));
  }, [data]);

  // Multi-finding map: block_id -> ALL active (non-FP) findings anchored to that block
  const blockFindingsMap = useMemo(() => {
    const map = new Map<string, AuditFinding[]>();
    const statusPriority: Record<string, number> = {
      NON_COMPLIANT: 0,
      UNCERTAIN: 1,
      MISSING: 2,
      COMPLIANT: 3,
    };
    for (const f of data?.findings || []) {
      if (!f.block_id || f.human_review_status === 'FALSE_POSITIVE') continue;
      const list = map.get(f.block_id) || [];
      list.push(f);
      map.set(f.block_id, list);
    }
    for (const [, list] of map) {
      list.sort(
        (a, b) =>
          (statusPriority[a.effective_status] ?? 4) - (statusPriority[b.effective_status] ?? 4)
      );
    }
    return map;
  }, [data]);

  // Scroll left pane to the initial active finding once blocks have mounted
  useEffect(() => {
    if (!data || hasInitialScrolled.current || !activeFinding?.block_id) return;
    const timer = requestAnimationFrame(() => {
      triggerLeftFocus(activeFinding.block_id, 'auto');
      hasInitialScrolled.current = true;
    });
    return () => cancelAnimationFrame(timer);
  }, [data, activeFinding, triggerLeftFocus]);

  // Complete pending Left -> Right scroll after filter updates
  useEffect(() => {
    if (!pendingRightScrollId.current) return;
    const fid = pendingRightScrollId.current;
    const cardEl = cardRefs.current[fid];
    if (cardEl) {
      scrollPaneToElement(rightScrollRef.current, cardEl, 'smooth');
      pendingRightScrollId.current = null;
    }
  }, [filteredFindings, activeFindingId]);

  // Right card clicked -> focus & scroll LEFT document pane accurately
  const selectFindingFromRight = (f: AuditFinding) => {
    setActiveFindingId(f.id);
    if (f.block_id) {
      triggerLeftFocus(f.block_id, 'smooth');
    } else if (leftScrollRef.current) {
      // Missing/unanchored finding: scroll left pane smoothly to top where sticky notice is shown
      leftScrollRef.current.scrollTo({ top: 0, behavior: 'smooth' });
    }
  };

  // Left block or rule pill clicked -> focus & scroll RIGHT finding card accurately
  const selectFindingFromLeft = (f: AuditFinding) => {
    setActiveFindingId(f.id);
    if (f.block_id) {
      fireBlockFlash(f.block_id);
    }
    const visibleInCurrentFilter = filteredFindings.some((item) => item.id === f.id);
    if (!visibleInCurrentFilter) {
      pendingRightScrollId.current = f.id;
      setFilter('ALL');
    } else {
      const cardEl = cardRefs.current[f.id];
      if (cardEl) {
        scrollPaneToElement(rightScrollRef.current, cardEl, 'smooth');
      } else {
        pendingRightScrollId.current = f.id;
      }
    }
  };

  const stepAnchoredFinding = (delta: -1 | 1) => {
    if (anchoredFindings.length === 0) return;
    const curIdx = anchoredFindings.findIndex((f) => f.id === activeFindingId);
    const nextIdx =
      curIdx === -1
        ? 0
        : (curIdx + delta + anchoredFindings.length) % anchoredFindings.length;
    const target = anchoredFindings[nextIdx];
    selectFindingFromLeft(target);
    triggerLeftFocus(target.block_id, 'smooth');
  };

  const handleAction = async (
    f: AuditFinding,
    status: 'ACCEPTED' | 'OVERRIDDEN' | 'FALSE_POSITIVE' | 'PENDING',
    overrideStatus?: string,
    notes = '',
    saveException = false
  ) => {
    if (status === 'OVERRIDDEN') {
      const ok = await confirm({
        title: '确认人工改判为「合规」？',
        description: `将把规则「${f.rule_code} ${f.rule_title}」的结论人工覆盖为合规，导出汇总报告与 Word 批注时将不再作为风险提示。`,
        confirmText: '确认改判合规',
        variant: 'primary',
      });
      if (!ok) return;
    }
    try {
      const res = await api.updateFindingReview(taskId, f.id, {
        human_review_status: status,
        human_override_status: overrideStatus,
        human_notes: notes,
        save_as_exception: saveException,
      });
      await loadData();
      if (status === 'ACCEPTED') {
        notify('success', '已采纳修改建议', '导出汇总报告与原生 Word 批注时将自动包含该项');
      } else if (status === 'OVERRIDDEN') {
        notify('info', '已人工改判该条款为合规', `${f.rule_code} ${f.rule_title}`);
      } else if (status === 'FALSE_POSITIVE') {
        notify(
          'success',
          '已标记为误报',
          saveException ? '已同步沉淀至知识库「已沉淀例外案例」' : undefined
        );
      } else if (status === 'PENDING') {
        notify(
          'info',
          '已撤销人工复核',
          res.removed_exception
            ? '已恢复 AI 原始结论，并同步撤回已沉淀的例外案例'
            : '已恢复 AI 原始审查结论'
        );
      }
    } catch (err) {
      notify('error', '操作失败', err instanceof Error ? err.message : '请稍后重试');
    }
  };

  const handleSaveSuggestion = async (f: AuditFinding) => {
    const trimmed = editingSuggestionText.trim();
    if (!trimmed) {
      notify('warning', '修改建议内容不能为空');
      return;
    }
    setSavingSuggestion(true);
    try {
      await api.updateFindingReview(taskId, f.id, { suggestion: trimmed });
      setEditingSuggestionId(null);
      setEditingSuggestionText('');
      await loadData();
      notify('success', '修改建议已保存', '导出原生批注 Word、汇总报告及台账将自动采用最新措辞');
    } catch (err) {
      notify('error', '保存修改建议失败', err instanceof Error ? err.message : undefined);
    } finally {
      setSavingSuggestion(false);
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

  const activeAnchoredIndex = anchoredFindings.findIndex((f) => f.id === activeFindingId);
  const actionableFindings = data.findings.filter((f) => f.status !== 'COMPLIANT');
  const reviewedCount = actionableFindings.filter((f) => f.human_review_status !== 'PENDING').length;
  const acceptedCount = data.findings.filter(
    (f) => f.human_review_status === 'ACCEPTED' && f.effective_status !== 'COMPLIANT'
  ).length;
  const effectiveExportScope: 'all' | 'accepted' =
    exportScope === 'accepted' && acceptedCount > 0 ? 'accepted' : 'all';
  const scopeQs = effectiveExportScope === 'accepted' ? '?scope=accepted' : '';

  const triggerDownload = async (path: string, fallbackName: string, infoMsg: string) => {
    notify('info', infoMsg);
    try {
      await downloadAuthedFile(path, fallbackName);
    } catch (err) {
      notify('error', '导出失败', err instanceof Error ? err.message : undefined);
    }
  };

  const triggerHtmlPreview = async (path: string, infoMsg: string) => {
    notify('info', infoMsg);
    try {
      await openAuthedHtmlPreview(path);
    } catch (err) {
      notify('error', '打开报告预览失败', err instanceof Error ? err.message : undefined);
    }
  };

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
              <span
                className="text-[11px] px-2 py-0.5 rounded bg-slate-100 text-slate-700 font-medium max-w-xs truncate"
                title={
                  data.task.rule_sets && data.task.rule_sets.length > 0
                    ? data.task.rule_sets.map((rs) => rs.name).join(' / ')
                    : `${docTypeName(data.task.doc_type)} · ${data.task.party_stance}`
                }
              >
                {data.task.rule_sets && data.task.rule_sets.length > 0
                  ? `${data.task.rule_sets[0].name.replace(/\s*·\s*合规义务清单$/, '')}${
                      data.task.rule_sets.length > 1 ? ` +${data.task.rule_sets.length - 1}` : ''
                    } · ${
                      ({ PARTY_A: '我方甲方', PARTY_B: '我方乙方', NEUTRAL: '中立审查' } as Record<string, string>)[
                        data.task.party_stance
                      ] || data.task.party_stance
                    }`
                  : `${docTypeName(data.task.doc_type)} · ${
                      ({ PARTY_A: '我方甲方', PARTY_B: '我方乙方', NEUTRAL: '中立审查' } as Record<string, string>)[
                        data.task.party_stance
                      ] || data.task.party_stance
                    }`}
              </span>
              {data.task.used_demo_mode && (
                <span className="text-[10px] px-1.5 py-0.5 rounded bg-amber-50 text-amber-700 border border-amber-200">
                  本地演示引擎
                </span>
              )}
            </div>
            {/* Four-state counters + Review Progress */}
            <div className="flex flex-wrap items-center gap-2.5 mt-1 text-xs">
              <span className="text-emerald-700 font-medium">合规 {data.counts.compliant}</span>
              <span className="text-rose-700 font-semibold">不合规 {data.counts.non_compliant}</span>
              <span className="text-orange-700 font-semibold">条款缺失 {data.counts.missing}</span>
              <span className="text-amber-700 font-semibold">存疑待核 {data.counts.uncertain}</span>
              {actionableFindings.length > 0 && (
                <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-blue-50 text-blue-800 border border-blue-200 font-medium text-[11px]">
                  复核进度 {reviewedCount} / {actionableFindings.length}
                  {acceptedCount > 0 ? ` · 已采纳 ${acceptedCount}` : ''}
                </span>
              )}
              <span className="text-slate-400">· 已在本地自动还原真实主体名称</span>
            </div>
          </div>
        </div>

        {/* Export Scope Switcher & Export / Re-Audit Buttons */}
        <div className="flex flex-wrap items-center gap-2">
          {acceptedCount > 0 && (
            <div
              className="inline-flex items-center rounded-lg bg-slate-100 p-0.5 border border-slate-200 text-[11px]"
              title="切换右侧所有报告与批注的导出范围"
            >
              <button
                type="button"
                onClick={() => setExportScope('all')}
                className={`px-2 py-1 rounded-md font-medium transition-colors ${
                  effectiveExportScope === 'all'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                导出全部
              </button>
              <button
                type="button"
                onClick={() => setExportScope('accepted')}
                className={`px-2 py-1 rounded-md font-semibold transition-colors ${
                  effectiveExportScope === 'accepted'
                    ? 'bg-indigo-600 text-white shadow-sm'
                    : 'text-indigo-700 hover:text-indigo-900'
                }`}
              >
                仅已采纳 ({acceptedCount})
              </button>
            </div>
          )}
          <button
            onClick={() => setShowReAuditModal(true)}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
          >
            <RefreshCw className="w-3.5 h-3.5" />
            重新审查
          </button>
          <button
            type="button"
            onClick={() =>
              triggerHtmlPreview(
                `/api/tasks/${taskId}/export/report-html${scopeQs}`,
                effectiveExportScope === 'accepted'
                  ? `已打开仅含已采纳项 (${acceptedCount}) 的 PDF 报告预览`
                  : '已在新标签页打开 A4 排版级 PDF 报告预览'
              )
            }
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-medium ${
              effectiveExportScope === 'accepted'
                ? 'border-indigo-300 bg-indigo-50/70 hover:bg-indigo-100 text-indigo-800'
                : 'border-slate-300 bg-white hover:bg-slate-50 text-slate-700'
            }`}
          >
            <Printer className="w-3.5 h-3.5" />
            {effectiveExportScope === 'accepted' ? '已采纳 PDF' : '打印 / PDF 报告'}
          </button>
          <button
            type="button"
            onClick={() =>
              triggerDownload(
                `/api/tasks/${taskId}/export/findings-csv${scopeQs}`,
                `${data.task.file_name}_合规审查台账.csv`,
                effectiveExportScope === 'accepted'
                  ? '正在导出仅含已采纳意见的 Excel 风险台账...'
                  : '正在导出 Excel 兼容 CSV 风险台账...'
              )
            }
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-medium ${
              effectiveExportScope === 'accepted'
                ? 'border-indigo-300 bg-indigo-50/70 hover:bg-indigo-100 text-indigo-800'
                : 'border-slate-300 bg-white hover:bg-slate-50 text-slate-700'
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            {effectiveExportScope === 'accepted' ? '已采纳台账' : 'Excel 台账'}
          </button>
          <button
            type="button"
            onClick={() =>
              triggerDownload(
                `/api/tasks/${taskId}/export/desensitized`,
                `${data.task.file_name}_脱敏版.docx`,
                '正在按原字体排版无损生成脱敏文件...'
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-medium"
          >
            <Download className="w-3.5 h-3.5" />
            脱敏原格式
          </button>
          <button
            type="button"
            title="独立的合规审查汇总报告（纯表格与结论，不含原稿批注）"
            onClick={() =>
              triggerDownload(
                `/api/tasks/${taskId}/export/report-docx${scopeQs}`,
                `${data.task.file_name}_合规审查报告.docx`,
                effectiveExportScope === 'accepted'
                  ? '正在生成并下载仅含已采纳意见的汇总报告 Word...'
                  : '正在生成并下载汇总报告 Word...'
              )
            }
            className={`inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border text-xs font-medium ${
              effectiveExportScope === 'accepted'
                ? 'border-indigo-300 bg-indigo-50/70 hover:bg-indigo-100 text-indigo-800'
                : 'border-slate-300 bg-white hover:bg-slate-50 text-slate-700'
            }`}
          >
            <Download className="w-3.5 h-3.5" />
            {effectiveExportScope === 'accepted' ? '已采纳报告 Word' : '汇总报告 Word'}
          </button>
          {data.task.can_export_annotated_docx && (
            <button
              type="button"
              title={
                effectiveExportScope === 'accepted'
                  ? '仅将已点击「采纳建议」的审查意见以 Word 原生批注回写至原稿'
                  : '将全部未标误报的风险意见以 Word 原生批注回写至原稿'
              }
              onClick={() =>
                triggerDownload(
                  `/api/tasks/${taskId}/export/annotated-docx${scopeQs}`,
                  `${data.task.file_name}_批注版.docx`,
                  effectiveExportScope === 'accepted'
                    ? '正在生成并下载仅含已采纳意见的原生批注 Word...'
                    : '正在生成并下载带原生批注的原稿 Word...'
                )
              }
              className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-white text-xs font-semibold shadow-sm ${
                effectiveExportScope === 'accepted'
                  ? 'bg-indigo-600 hover:bg-indigo-700'
                  : 'bg-blue-600 hover:bg-blue-700'
              }`}
            >
              <Download className="w-3.5 h-3.5" />
              {effectiveExportScope === 'accepted'
                ? `已采纳批注 Word (${acceptedCount})`
                : '原稿带批注 Word'}
            </button>
          )}
        </div>
      </div>

      {/* Dual-Pane Split Layout */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
        {/* LEFT PANE: Original Restored Document with High-Contrast Highlight Anchors */}
        <div className="lg:col-span-6 flex flex-col min-h-0 bg-slate-100/80 border-r border-slate-200">
          {/* Sticky Left Pane Toolbar */}
          <div className="px-5 py-2.5 bg-white border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 text-xs shrink-0">
            <div className="flex items-center gap-2">
              <span className="font-semibold text-slate-800">原文高亮对照视图</span>
              <span className="inline-flex items-center gap-1 text-[11px] text-rose-700">
                <span className="w-2.5 h-2.5 rounded-sm bg-rose-500 inline-block" /> 不合规
              </span>
              <span className="inline-flex items-center gap-1 text-[11px] text-amber-700">
                <span className="w-2.5 h-2.5 rounded-sm bg-amber-500 inline-block" /> 存疑
              </span>
              <span className="inline-flex items-center gap-1 text-[11px] text-emerald-700">
                <span className="w-2.5 h-2.5 rounded-sm bg-emerald-500 inline-block" /> 合规
              </span>
            </div>

            <div className="flex items-center gap-2">
              <div className="relative">
                <Search className="w-3 h-3 text-slate-400 absolute left-2 top-1/2 -translate-y-1/2" />
                <input
                  value={docSearch}
                  onChange={(e) => setDocSearch(e.target.value)}
                  placeholder="搜原文..."
                  className="pl-6 pr-2 py-1 rounded border border-slate-200 bg-slate-50 text-[11px] w-28 focus:w-40 focus:bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 transition-all"
                />
              </div>
              {anchoredFindings.length > 0 && (
                <div className="flex items-center gap-1.5">
                  <span className="text-[11px] text-slate-500 font-mono">
                    {activeAnchoredIndex >= 0
                      ? `定位 ${activeAnchoredIndex + 1} / ${anchoredFindings.length}`
                      : `共 ${anchoredFindings.length} 处定位`}
                  </span>
                  <button
                    onClick={() => stepAnchoredFinding(-1)}
                    title="上一处高亮条款"
                    className="p-1 rounded border border-slate-200 bg-white hover:bg-slate-100 text-slate-700"
                  >
                    <ChevronLeft className="w-3.5 h-3.5" />
                  </button>
                  <button
                    onClick={() => stepAnchoredFinding(1)}
                    title="下一处高亮条款"
                    className="p-1 rounded border border-slate-200 bg-white hover:bg-slate-100 text-slate-700"
                  >
                    <ChevronRight className="w-3.5 h-3.5" />
                  </button>
                </div>
              )}
            </div>
          </div>

          {/* Sticky Banner when Active Finding is MISSING or Unanchored */}
          {activeFinding && !activeFinding.block_id && (
            <div
              className={`px-5 py-2.5 border-b text-xs flex items-start gap-2.5 shrink-0 ${
                activeFinding.effective_status === 'MISSING'
                  ? 'bg-orange-50 border-orange-200 text-orange-900'
                  : 'bg-amber-50 border-amber-200 text-amber-900'
              }`}
            >
              {activeFinding.effective_status === 'MISSING' ? (
                <FileWarning className="w-4 h-4 text-orange-600 shrink-0 mt-0.5" />
              ) : (
                <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0 mt-0.5" />
              )}
              <div>
                <div className="font-semibold">
                  {activeFinding.effective_status === 'MISSING'
                    ? `当前选中「条款缺失」：${activeFinding.rule_code} ${activeFinding.rule_title}`
                    : `当前项未能在原文中精准定位：${activeFinding.rule_code} ${activeFinding.rule_title}`}
                </div>
                <div className="text-[11px] opacity-85 mt-0.5">
                  {activeFinding.effective_status === 'MISSING'
                    ? '全文检索确认原合同未包含该必备条款，因此左侧无对应高亮段落；导出带原生批注 Word 时将自动批注于文档抬头提醒增补。'
                    : '模型未返回与原文匹配的准确摘录，系统已触发防幻觉熔断（不强行定位错误段落），请法务人工通读核实。'}
                </div>
              </div>
            </div>
          )}

          {/* Scrollable Original Document */}
          <div ref={leftScrollRef} className="flex-1 overflow-y-auto p-5">
            <div className="max-w-3xl mx-auto bg-white rounded-xl border border-slate-200 shadow-sm p-7 space-y-3">
              {data.blocks
                .filter((blk) =>
                  docSearch.trim()
                    ? blk.text.toLowerCase().includes(docSearch.trim().toLowerCase())
                    : true
                )
                .map((blk) => {
                const attachedFindings = blockFindingsMap.get(blk.id) || [];
                const activeOnThisBlock = attachedFindings.find((f) => f.id === activeFindingId) || null;
                const primaryFinding = activeOnThisBlock || attachedFindings[0] || null;
                const isSelected = Boolean(activeOnThisBlock) || activeFinding?.block_id === blk.id;
                const displayFinding = activeOnThisBlock || primaryFinding;
                const statusStyle = displayFinding
                  ? STATUS_META[displayFinding.effective_status] || STATUS_META.UNCERTAIN
                  : null;
                const shouldFlash = isSelected && pulseBlockId === blk.id;

                const containerCls = isSelected && statusStyle
                  ? `rounded-xl p-3.5 transition-all cursor-pointer ${statusStyle.activeBlock} ${
                      shouldFlash ? statusStyle.flashClass : ''
                    }`
                  : displayFinding && statusStyle
                  ? `rounded-xl p-3 transition-all cursor-pointer ${statusStyle.idleBlock}`
                  : 'py-1 px-2 rounded-lg';

                return (
                  <div
                    key={blk.id}
                    ref={(el) => {
                      blockRefs.current[blk.id] = el;
                    }}
                    onClick={() => {
                      if (displayFinding) selectFindingFromLeft(displayFinding);
                    }}
                    className={containerCls}
                  >
                    {/* Top Rule Pills Strip for Any Anchored Block */}
                    {attachedFindings.length > 0 && (
                      <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                        <div className="flex flex-wrap items-center gap-1.5">
                          {isSelected && (
                            <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-900 text-white">
                              <Crosshair className="w-3 h-3" />
                              当前定位
                            </span>
                          )}
                          {attachedFindings.map((af) => {
                            const afMeta = STATUS_META[af.effective_status] || STATUS_META.UNCERTAIN;
                            const isPillActive = af.id === activeFindingId;
                            return (
                              <button
                                key={af.id}
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  selectFindingFromLeft(af);
                                }}
                                className={`text-[10px] font-semibold px-2 py-0.5 rounded-full border transition-colors ${
                                  isPillActive ? afMeta.activePill : afMeta.badge
                                }`}
                              >
                                {af.rule_code} · {afMeta.label} · {af.confidence_pct}%
                              </button>
                            );
                          })}
                        </div>
                        <span className="text-[10px] text-slate-500 font-mono">第 {blk.page_num} 页</span>
                      </div>
                    )}

                    {blk.block_type === 'heading' ? (
                      <h3 className="text-base font-bold text-slate-900">
                        {renderHighlightedParagraph(blk.text, displayFinding, isSelected)}
                      </h3>
                    ) : blk.block_type === 'table' ? (
                      <pre className="p-3 rounded-lg bg-white/80 border border-slate-200 text-xs font-mono whitespace-pre-wrap text-slate-800 overflow-x-auto">
                        {renderHighlightedParagraph(blk.text, displayFinding, isSelected)}
                      </pre>
                    ) : (
                      <p className="text-sm text-slate-900 leading-relaxed whitespace-pre-wrap">
                        {renderHighlightedParagraph(blk.text, displayFinding, isSelected)}
                      </p>
                    )}
                  </div>
                );
              })}
            </div>
          </div>
        </div>

        {/* RIGHT PANE: Filterable Explainable Confidence Cards */}
        <div className="lg:col-span-6 flex flex-col min-h-0 bg-slate-50">
          {/* Filter Pills + One-Click Accept High Confidence */}
          <div className="px-5 py-3 bg-white border-b border-slate-200 flex flex-wrap items-center justify-between gap-2 shrink-0">
            <div className="flex flex-wrap gap-1.5">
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

            {data.findings.some(
              (f) =>
                f.human_review_status === 'PENDING' &&
                f.confidence_score >= 0.85 &&
                (f.effective_status === 'NON_COMPLIANT' || f.effective_status === 'MISSING')
            ) && (
              <button
                onClick={async () => {
                  try {
                    const res = await api.acceptHighConfidenceFindings(taskId);
                    await loadData();
                    notify(
                      'success',
                      `已一键采纳 ${res.accepted_count} 条高置信（≥85%）修改建议`
                    );
                  } catch (err) {
                    notify('error', '批量采纳失败', err instanceof Error ? err.message : undefined);
                  }
                }}
                className="inline-flex items-center gap-1 px-2.5 py-1 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-700 border border-emerald-200 text-[11px] font-semibold"
              >
                <CheckCheck className="w-3.5 h-3.5" />
                一键采纳高置信建议
              </button>
            )}
          </div>

          {/* Cards List */}
          <div ref={rightScrollRef} className="flex-1 overflow-y-auto p-5 space-y-3.5">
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
                    ref={(el) => {
                      cardRefs.current[f.id] = el;
                    }}
                    onClick={() => selectFindingFromRight(f)}
                    className={`bg-white rounded-xl border border-l-4 p-4 cursor-pointer transition-all ${
                      sm.cardBorder
                    } ${
                      isSelected
                        ? 'border-blue-600 ring-2 ring-blue-200 shadow-md'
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
                        {f.owner_department && (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                            归口：{f.owner_department}
                          </span>
                        )}
                        {f.engine_source === 'RAG_SCAN' && (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                            <Sparkles className="w-3 h-3" />
                            RAG 兜底发现
                          </span>
                        )}
                        {f.block_id ? (
                          <span className="inline-flex items-center gap-0.5 px-1.5 py-0.5 rounded text-[10px] bg-blue-50 text-blue-700 border border-blue-200 font-medium">
                            <Crosshair className="w-3 h-3" />
                            点击定位原文
                          </span>
                        ) : (
                          <span className="px-1.5 py-0.5 rounded text-[10px] bg-slate-100 text-slate-500">
                            无原文段落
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
                        {f.human_review_status === 'OVERRIDDEN' && (
                          <span className="px-2 py-0.5 rounded text-[10px] bg-blue-100 text-blue-800 font-medium">
                            已改判合规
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

                    {f.effective_status !== 'COMPLIANT' && (f.suggestion || editingSuggestionId === f.id) && (
                      <div
                        onClick={(e) => e.stopPropagation()}
                        className="mt-2.5 p-2.5 rounded-lg bg-blue-50/70 border border-blue-100 text-xs text-blue-950"
                      >
                        {editingSuggestionId === f.id ? (
                          <div className="space-y-2">
                            <div className="flex items-center justify-between">
                              <span className="font-semibold text-blue-800">编辑修改建议（保存后导出批注与报告同步更新）</span>
                            </div>
                            <textarea
                              rows={3}
                              value={editingSuggestionText}
                              onChange={(e) => setEditingSuggestionText(e.target.value)}
                              className="w-full rounded-lg border border-blue-300 bg-white p-2 text-xs text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500"
                            />
                            <div className="flex justify-end gap-1.5">
                              <button
                                type="button"
                                disabled={savingSuggestion}
                                onClick={() => {
                                  setEditingSuggestionId(null);
                                  setEditingSuggestionText('');
                                }}
                                className="inline-flex items-center gap-1 px-2.5 py-1 rounded text-[11px] bg-white border border-slate-200 text-slate-600 hover:bg-slate-50"
                              >
                                <X className="w-3 h-3" />
                                取消
                              </button>
                              <button
                                type="button"
                                disabled={savingSuggestion}
                                onClick={() => handleSaveSuggestion(f)}
                                className="inline-flex items-center gap-1 px-3 py-1 rounded text-[11px] font-semibold bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white"
                              >
                                {savingSuggestion ? (
                                  <Loader2 className="w-3 h-3 animate-spin" />
                                ) : (
                                  <Check className="w-3 h-3" />
                                )}
                                保存建议
                              </button>
                            </div>
                          </div>
                        ) : (
                          <div className="flex items-start justify-between gap-2">
                            <div className="leading-relaxed">
                              <span className="font-semibold text-blue-800">修改建议：</span>
                              {f.suggestion}
                            </div>
                            <button
                              type="button"
                              onClick={() => {
                                setEditingSuggestionId(f.id);
                                setEditingSuggestionText(f.suggestion || '');
                              }}
                              title="行内编辑修改建议措辞"
                              className="shrink-0 inline-flex items-center gap-1 px-2 py-0.5 rounded text-[11px] font-medium text-blue-700 hover:bg-blue-100 border border-blue-200/70 bg-white/80"
                            >
                              <Pencil className="w-3 h-3" />
                              编辑
                            </button>
                          </div>
                        )}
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
                      <span className="text-[11px] text-slate-500 max-w-[340px] truncate" title={f.source_citation}>
                        溯源：{f.source_citation || f.rule_code}
                      </span>

                      <div
                        className="flex items-center gap-1.5"
                        onClick={(e) => e.stopPropagation()}
                      >
                        {f.human_review_status !== 'PENDING' && (
                          <button
                            onClick={() => handleAction(f, 'PENDING')}
                            className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-amber-50 text-amber-800 hover:bg-amber-100 border border-amber-200"
                          >
                            <Undo2 className="w-3 h-3" />
                            {f.human_review_status === 'ACCEPTED'
                              ? '撤销采纳'
                              : f.human_review_status === 'OVERRIDDEN'
                              ? '撤销改判'
                              : '撤销误报'}
                          </button>
                        )}
                        {f.effective_status !== 'COMPLIANT' && !isFP && (
                          <>
                            {f.human_review_status !== 'ACCEPTED' && (
                              <button
                                onClick={() => handleAction(f, 'ACCEPTED')}
                                className="inline-flex items-center gap-1 px-2 py-1 rounded text-[11px] font-medium bg-emerald-50 text-emerald-700 hover:bg-emerald-100 border border-emerald-200"
                              >
                                <Check className="w-3 h-3" />
                                采纳建议
                              </button>
                            )}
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

      {/* Re-Audit RuleSet Picker Modal */}
      <ReAuditModal
        open={showReAuditModal}
        fileName={data.task.file_name}
        ruleSets={ruleSets}
        initialRuleSetIds={data.task.rule_set_ids || []}
        submitting={reAuditing}
        onClose={() => setShowReAuditModal(false)}
        onConfirm={async (selectedIds) => {
          setReAuditing(true);
          try {
            await api.reAuditTask(taskId, selectedIds);
            setShowReAuditModal(false);
            notify('info', '已按所选规则集启动重新审查', '正在实时执行并发审查...');
            if (onReAuditStarted) {
              onReAuditStarted(taskId);
            } else {
              onBack();
            }
          } catch (err) {
            notify('error', '重新审查失败', err instanceof Error ? err.message : undefined);
          } finally {
            setReAuditing(false);
          }
        }}
      />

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
