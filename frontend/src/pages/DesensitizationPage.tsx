import { useEffect, useMemo, useRef, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  Check,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  Crosshair,
  Download,
  Eye,
  EyeOff,
  FileText,
  Loader2,
  Lock,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  ShieldCheck,
  Square,
  X,
} from 'lucide-react';
import { api, downloadAuthedFile } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import type { DesensitizationPreview, DetectedEntity } from '../types';

interface DesensitizationPageProps {
  taskId: string;
  onBack: () => void;
  onAuditCompleted: (taskId: string) => void;
}

const ENTITY_BADGE_COLOR: Record<string, string> = {
  ORG: 'bg-blue-100 text-blue-800 border-blue-200',
  BRAND: 'bg-purple-100 text-purple-900 border-purple-200',
  PERSON: 'bg-purple-100 text-purple-800 border-purple-200',
  ACCOUNT: 'bg-rose-100 text-rose-800 border-rose-200',
  ID_CARD: 'bg-rose-100 text-rose-800 border-rose-200',
  CONTACT: 'bg-amber-100 text-amber-800 border-amber-200',
  ADDRESS: 'bg-teal-100 text-teal-800 border-teal-200',
  AMOUNT: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  HEADER: 'bg-sky-100 text-sky-800 border-sky-200',
  CUSTOM: 'bg-indigo-100 text-indigo-800 border-indigo-200',
};

function renderHighlightedDesensitizedText(
  text: string,
  entities: DetectedEntity[],
  focusedPlaceholder?: string | null
) {
  const activePlaceholders = entities
    .filter((e) => e.enabled)
    .sort((a, b) => b.placeholder.length - a.placeholder.length);
  if (activePlaceholders.length === 0) return text;

  const escaped = activePlaceholders.map((e) =>
    e.placeholder.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  );
  const regex = new RegExp(`(${escaped.join('|')})`, 'g');
  const phMap = new Map(activePlaceholders.map((e) => [e.placeholder, e]));

  const parts = text.split(regex);
  return parts.map((part, idx) => {
    const ent = phMap.get(part);
    if (!ent) return <span key={idx}>{part}</span>;
    const cls = ENTITY_BADGE_COLOR[ent.entity_type] || ENTITY_BADGE_COLOR.CUSTOM;
    const isFocused = Boolean(focusedPlaceholder && part === focusedPlaceholder);
    return (
      <span
        key={idx}
        title={`原文：${ent.original}（类型：${ent.category_label}）`}
        className={`inline-block px-1.5 py-0.2 mx-0.5 rounded border text-xs font-mono font-medium ${cls} ${
          isFocused ? 'ring-2 ring-blue-600 shadow-sm scale-[1.03]' : ''
        }`}
      >
        {part}
      </span>
    );
  });
}

export function DesensitizationPage({
  taskId,
  onBack,
  onAuditCompleted,
}: DesensitizationPageProps) {
  const { notify, confirm } = useFeedback();
  const [data, setData] = useState<DesensitizationPreview | null>(null);
  const [loading, setLoading] = useState(true);
  const [updating, setUpdating] = useState(false);
  const [showRaw, setShowRaw] = useState(false);
  const [newTerm, setNewTerm] = useState('');
  const [newPlaceholder, setNewPlaceholder] = useState('');
  const [newTermType, setNewTermType] = useState<'BRAND' | 'ORG' | 'PERSON' | 'HEADER' | 'CUSTOM'>('ORG');
  const [saveToGlobal, setSaveToGlobal] = useState(true);
  const [editingEntityId, setEditingEntityId] = useState<string | null>(null);
  const [editingPlaceholder, setEditingPlaceholder] = useState('');
  const [auditing, setAuditing] = useState(false);
  const [cancelling, setCancelling] = useState(false);
  const [progress, setProgress] = useState({
    pct: 0,
    message: '',
    elapsedSeconds: 0,
    speedMode: 'BALANCED',
    modelName: '',
  });
  const [error, setError] = useState('');
  const [docSearch, setDocSearch] = useState('');
  const [focusedEntityId, setFocusedEntityId] = useState<string | null>(null);
  const [focusedOccIdx, setFocusedOccIdx] = useState(0);
  const leftScrollRef = useRef<HTMLDivElement | null>(null);
  const blockRefs = useRef<Record<string, HTMLDivElement | null>>({});

  const loadPreview = async () => {
    try {
      const res = await api.getDesensitization(taskId);
      setData(res);
      if (res.task.status === 'AUDITING') {
        setAuditing(true);
      } else if (res.task.status === 'COMPLETED') {
        onAuditCompleted(taskId);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : '加载脱敏预览失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadPreview();
  }, [taskId]);

  // Poll audit progress when auditing is running
  useEffect(() => {
    if (!auditing) return;
    let active = true;
    const poll = async () => {
      try {
        const st = await api.getTaskStatus(taskId);
        if (!active) return;
        setProgress((prev) => ({
          pct: st.progress_pct,
          message: st.progress_message,
          elapsedSeconds: Math.max(prev.elapsedSeconds, st.elapsed_seconds ?? 0),
          speedMode: st.audit_speed_mode || prev.speedMode,
          modelName: st.llm_main_model || prev.modelName,
        }));
        if (st.status === 'COMPLETED') {
          onAuditCompleted(taskId);
        } else if (st.status === 'FAILED') {
          setAuditing(false);
          setError(st.error_message || '审查任务执行失败');
        } else if (st.status === 'AWAITING_CONFIRM') {
          setAuditing(false);
          loadPreview();
        }
      } catch (err) {
        console.error(err);
      }
    };
    poll();
    const pollTimer = setInterval(poll, 1000);
    const tickTimer = setInterval(() => {
      setProgress((prev) => ({ ...prev, elapsedSeconds: prev.elapsedSeconds + 1 }));
    }, 1000);
    return () => {
      active = false;
      clearInterval(pollTimer);
      clearInterval(tickTimer);
    };
  }, [auditing, taskId, onAuditCompleted]);

  const groupedEntities = useMemo(() => {
    const groups: Record<string, DetectedEntity[]> = {};
    for (const ent of data?.entities || []) {
      const key = ent.category_label || '其他';
      if (!groups[key]) groups[key] = [];
      groups[key].push(ent);
    }
    return groups;
  }, [data]);

  const focusedEntity = useMemo(
    () => (data?.entities || []).find((e) => e.id === focusedEntityId) || null,
    [data, focusedEntityId]
  );

  const focusedBlockIds = useMemo(() => {
    if (!focusedEntity || !data) return [] as string[];
    const ids: string[] = [];
    for (const b of data.blocks) {
      if (
        (focusedEntity.original && b.raw_text.includes(focusedEntity.original)) ||
        (focusedEntity.enabled &&
          focusedEntity.placeholder &&
          b.desensitized_text.includes(focusedEntity.placeholder))
      ) {
        ids.push(b.id);
      }
    }
    return ids;
  }, [focusedEntity, data]);

  const visibleBlocks = useMemo(() => {
    const all = data?.blocks || [];
    const kw = docSearch.trim().toLowerCase();
    if (!kw) return all;
    return all.filter(
      (b) =>
        b.raw_text.toLowerCase().includes(kw) || b.desensitized_text.toLowerCase().includes(kw)
    );
  }, [data, docSearch]);

  const scrollToBlock = (blockId: string) => {
    const container = leftScrollRef.current;
    const target = blockRefs.current[blockId];
    if (!container || !target) return;
    const cRect = container.getBoundingClientRect();
    const tRect = target.getBoundingClientRect();
    const relTop = tRect.top - cRect.top + container.scrollTop;
    const offset = Math.min(container.clientHeight * 0.25, 140);
    container.scrollTo({ top: Math.max(0, relTop - offset), behavior: 'smooth' });
  };

  const handleFocusEntity = (ent: DetectedEntity) => {
    if (!data) return;
    const matchedIds = data.blocks
      .filter(
        (b) =>
          (ent.original && b.raw_text.includes(ent.original)) ||
          (ent.enabled && ent.placeholder && b.desensitized_text.includes(ent.placeholder))
      )
      .map((b) => b.id);
    if (matchedIds.length === 0) {
      notify('info', `未在当前预览段落中找到「${ent.original}」`);
      return;
    }
    const nextIdx =
      focusedEntityId === ent.id ? (focusedOccIdx + 1) % matchedIds.length : 0;
    setFocusedEntityId(ent.id);
    setFocusedOccIdx(nextIdx);
    if (docSearch.trim()) setDocSearch('');
    requestAnimationFrame(() => scrollToBlock(matchedIds[nextIdx]));
  };

  const stepFocusedEntity = (delta: -1 | 1) => {
    if (focusedBlockIds.length === 0) return;
    const nextIdx = (focusedOccIdx + delta + focusedBlockIds.length) % focusedBlockIds.length;
    setFocusedOccIdx(nextIdx);
    requestAnimationFrame(() => scrollToBlock(focusedBlockIds[nextIdx]));
  };

  const handleDownload = async (path: string, fallbackName: string, infoMsg: string) => {
    notify('info', infoMsg);
    try {
      await downloadAuthedFile(path, fallbackName);
    } catch (err) {
      notify('error', '导出失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleToggleEntity = async (entityId: string) => {
    if (!data) return;
    const target = data.entities.find((e) => e.id === entityId);
    setUpdating(true);
    try {
      const next = data.entities.map((e) =>
        e.id === entityId ? { ...e, enabled: !e.enabled } : e
      );
      const updated = await api.updateDesensitization(taskId, { entities: next });
      setData(updated);
      if (target) {
        notify(
          'info',
          target.enabled ? `已取消脱敏：${target.original}` : `已重新启用脱敏：${target.original}`
        );
      }
    } catch (err) {
      const msg = err instanceof Error ? err.message : '更新失败';
      setError(msg);
      notify('error', '更新脱敏状态失败', msg);
    } finally {
      setUpdating(false);
    }
  };

  const handleAddManualTerm = async () => {
    if (!newTerm.trim()) return;
    const term = newTerm.trim();
    const customPh = newPlaceholder.trim();
    setUpdating(true);
    try {
      const updated = await api.updateDesensitization(taskId, {
        entities: data?.entities || [],
        add_term: term,
        add_placeholder: customPh || undefined,
        add_entity_type: newTermType,
        add_to_global_dict: saveToGlobal,
      });
      setData(updated);
      setNewTerm('');
      setNewPlaceholder('');
      notify(
        'success',
        `已补充脱敏词：${term}`,
        saveToGlobal ? '并已同步沉淀到企业全局敏感词库' : '仅对当前文档生效'
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : '补充敏感词失败';
      setError(msg);
      notify('error', '补充敏感词失败', msg);
    } finally {
      setUpdating(false);
    }
  };

  const handleSavePlaceholder = async (entityId: string) => {
    if (!data) return;
    const trimmed = editingPlaceholder.trim();
    if (!trimmed) {
      notify('warning', '替换词不能为空');
      return;
    }
    setUpdating(true);
    try {
      const next = data.entities.map((e) =>
        e.id === entityId ? { ...e, placeholder: trimmed } : e
      );
      const updated = await api.updateDesensitization(taskId, { entities: next });
      setData(updated);
      setEditingEntityId(null);
      setEditingPlaceholder('');
      notify('success', `已更新替换词为：${trimmed}`);
    } catch (err) {
      notify('error', '更新替换词失败', err instanceof Error ? err.message : undefined);
    } finally {
      setUpdating(false);
    }
  };

  const handleWhitelistEntity = async (ent: DetectedEntity) => {
    if (!data) return;
    setUpdating(true);
    try {
      const next = data.entities.map((e) =>
        e.id === ent.id ? { ...e, enabled: false } : e
      );
      const updated = await api.updateDesensitization(taskId, {
        entities: next,
        whitelist_term: ent.original,
      });
      setData(updated);
      notify('success', `已加入全局脱敏白名单：${ent.original}`, '后续文档解析将不再误脱敏该词条');
    } catch (err) {
      notify('error', '加入白名单失败', err instanceof Error ? err.message : undefined);
    } finally {
      setUpdating(false);
    }
  };

  const handleRedetect = async () => {
    const ok = await confirm({
      title: '按最新规则重新识别脱敏？',
      description:
        '系统将使用最新脱敏识别规则与全局敏感词/白名单重新扫描当前文档，自动清理旧版误识别词条，并保留您手动补充的脱敏项。',
      confirmText: '立即重新识别',
      variant: 'primary',
    });
    if (!ok) return;

    setUpdating(true);
    setError('');
    try {
      const updated = await api.redetectDesensitization(taskId);
      setData(updated);
      notify(
        'success',
        '已按最新规则重新识别完成',
        `当前共识别 ${updated.entities.length} 项实体`
      );
    } catch (err) {
      const msg = err instanceof Error ? err.message : '重新识别失败';
      setError(msg);
      notify('error', '重新识别失败', msg);
    } finally {
      setUpdating(false);
    }
  };

  const handleConfirmAndAudit = async () => {
    const activeCnt = (data?.entities || []).filter((e) => e.enabled).length;
    const ok = await confirm({
      title: '确认脱敏安全并放行审查？',
      description: `当前已启用 ${activeCnt} 项实体脱敏。确认后系统将记录放行审计时间戳，并将脱敏后的文本送入 Checklist + RAG 双引擎审查。`,
      confirmText: '确认放行并开始审查',
      variant: 'primary',
    });
    if (!ok) return;

    setError('');
    setAuditing(true);
    setProgress({
      pct: 8,
      message: '脱敏已人工确认放行，正在启动 Checklist + RAG 双引擎...',
      elapsedSeconds: 0,
      speedMode: 'BALANCED',
      modelName: '',
    });
    try {
      await api.confirmAndAudit(taskId);
      notify('info', '脱敏已放行，双引擎合规审查启动中');
    } catch (err) {
      setAuditing(false);
      const msg = err instanceof Error ? err.message : '启动审查失败';
      setError(msg);
      notify('error', '启动审查失败', msg);
    }
  };

  const handleCancelAudit = async () => {
    const ok = await confirm({
      title: '确认中止当前 AI 合规审查？',
      description: '中止后将退回脱敏确认页面，您可返回工作台更换规则集或在「模型网关」切换速度模式/模型后重新发起审查。',
      confirmText: '确认中止审查',
      variant: 'danger',
    });
    if (!ok) return;
    setCancelling(true);
    try {
      await api.cancelAuditTask(taskId);
      setAuditing(false);
      notify('warning', '已中止 AI 审查', '任务已安全退回至脱敏确认阶段');
      await loadPreview();
    } catch (err) {
      notify('error', '中止审查失败', err instanceof Error ? err.message : undefined);
    } finally {
      setCancelling(false);
    }
  };

  const handleDocumentMouseUp = () => {
    const sel = window.getSelection()?.toString().trim();
    if (sel && sel.length >= 2 && sel.length <= 40 && !sel.startsWith('[')) {
      setNewTerm(sel);
    }
  };

  if (loading) {
    return (
      <div className="h-full flex items-center justify-center text-slate-500 gap-2">
        <Loader2 className="w-5 h-5 animate-spin text-blue-600" />
        <span>正在加载本地脱敏网关...</span>
      </div>
    );
  }

  if (auditing) {
    const speedLabel =
      progress.speedMode === 'FAST'
        ? '极速模式'
        : progress.speedMode === 'THOROUGH'
        ? '深度复核模式'
        : '均衡加速模式';
    return (
      <div className="max-w-2xl mx-auto mt-16 bg-white rounded-2xl border border-slate-200 p-8 shadow-sm text-center space-y-5">
        <div className="w-14 h-14 rounded-2xl bg-blue-50 border border-blue-200 flex items-center justify-center mx-auto text-blue-600">
          <Loader2 className="w-7 h-7 animate-spin" />
        </div>
        <div>
          <h2 className="text-lg font-bold text-slate-900">正在执行双引擎合规审查与二次复核</h2>
          <p className="text-sm text-slate-500 mt-1">{progress.message || '准备中...'}</p>
          <div className="flex flex-wrap items-center justify-center gap-2 mt-3 text-xs">
            <span className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full bg-blue-50 text-blue-800 border border-blue-200 font-medium">
              <Clock className="w-3.5 h-3.5" />
              已耗时 {progress.elapsedSeconds} 秒
            </span>
            <span className="inline-flex items-center px-2.5 py-1 rounded-full bg-slate-100 text-slate-700 border border-slate-200 font-medium">
              {speedLabel}
            </span>
            {progress.modelName && (
              <span className="inline-flex items-center px-2.5 py-1 rounded-full bg-indigo-50 text-indigo-800 border border-indigo-200 font-mono text-[11px]">
                {progress.modelName}
              </span>
            )}
          </div>
        </div>
        <div className="w-full h-2.5 bg-slate-100 rounded-full overflow-hidden">
          <div
            className="h-full bg-blue-600 transition-all duration-500"
            style={{ width: `${Math.max(10, progress.pct)}%` }}
          />
        </div>
        <div className="grid grid-cols-3 gap-3 text-xs text-left pt-2">
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <div className="font-semibold text-slate-800">1. Checklist 逐条扫描</div>
            <div className="text-slate-500 mt-0.5">核对阈值规则与必备条款，防止缺失漏检</div>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <div className="font-semibold text-slate-800">2. RAG 原文兜底扫描</div>
            <div className="text-slate-500 mt-0.5">对照制度库识别非标商业陷阱条款</div>
          </div>
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200">
            <div className="font-semibold text-slate-800">3. 防幻觉锚定 & Verifier</div>
            <div className="text-slate-500 mt-0.5">校验原文存在性并计算多维置信度</div>
          </div>
        </div>
        <div className="pt-2 flex items-center justify-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
          >
            后台运行，返回工作台
          </button>
          <button
            type="button"
            disabled={cancelling}
            onClick={handleCancelAudit}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-rose-300 bg-rose-50 hover:bg-rose-100 disabled:opacity-50 text-rose-700 text-xs font-semibold"
          >
            {cancelling ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Square className="w-3.5 h-3.5" />
            )}
            中止审查
          </button>
        </div>
      </div>
    );
  }

  const activeCount = (data?.entities || []).filter((e) => e.enabled).length;

  return (
    <div className="h-full flex flex-col">
      {/* Top Step Bar */}
      <div className="bg-white border-b border-slate-200 px-6 py-3.5 flex flex-wrap items-center justify-between gap-4">
        <div className="flex items-center gap-3">
          <button
            onClick={onBack}
            className="p-1.5 rounded-lg hover:bg-slate-100 text-slate-500 hover:text-slate-800"
          >
            <ArrowLeft className="w-4 h-4" />
          </button>
          <div>
            <div className="text-sm font-bold text-slate-900">{data?.task.file_name}</div>
            <div className="text-xs text-slate-500 flex items-center gap-2 mt-0.5">
              <span className="text-emerald-600 font-medium">1. 本地解析 ✓</span>
              <span>→</span>
              <span className="text-blue-600 font-semibold">2. 本地脱敏确认（当前）</span>
              <span>→</span>
              <span>3. 双引擎 AI 审查</span>
              <span>→</span>
              <span>4. 审阅与报告导出</span>
            </div>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            onClick={handleRedetect}
            disabled={updating}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-blue-200 bg-blue-50 hover:bg-blue-100 disabled:opacity-50 text-blue-700 text-xs font-semibold transition-colors"
          >
            <RefreshCw className={`w-3.5 h-3.5 ${updating ? 'animate-spin' : ''}`} />
            按最新规则重新识别
          </button>
          <button
            type="button"
            onClick={() =>
              handleDownload(
                `/api/tasks/${taskId}/export/desensitized-txt`,
                `${data?.task.file_name || 'document'}_脱敏版.txt`,
                '正在导出脱敏纯文本 (.txt)...'
              )
            }
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 text-slate-700 text-xs font-medium"
          >
            <FileText className="w-3.5 h-3.5" />
            导出脱敏 TXT
          </button>
          <button
            type="button"
            onClick={() =>
              handleDownload(
                `/api/tasks/${taskId}/export/desensitized`,
                `${data?.task.file_name || 'document'}_脱敏版.docx`,
                '正在按原字体排版无损生成脱敏文件...'
              )
            }
            className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" />
            导出脱敏文件（原格式）
          </button>
          <button
            onClick={handleConfirmAndAudit}
            disabled={updating}
            className="inline-flex items-center gap-2 px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-sm font-semibold shadow-sm transition-colors"
          >
            <ShieldCheck className="w-4 h-4" />
            确认无敏感泄露，开始 AI 合规审查
          </button>
        </div>
      </div>

      {/* Offline Security Banner */}
      <div className="bg-emerald-50 border-b border-emerald-200 px-6 py-2 text-xs text-emerald-800 flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <Lock className="w-3.5 h-3.5 text-emerald-700" />
          <span>
            <strong>本地离线脱敏已完成</strong> · 已识别 {data?.entities.length || 0} 项实体（当前启用脱敏 {activeCount} 项），映射表已使用 AES 加密留存本地。点击放行前，<strong>0 字节数据离开公司内网</strong>。
          </span>
        </div>
        <button
          onClick={() => setShowRaw((v) => !v)}
          className="inline-flex items-center gap-1 text-emerald-800 hover:text-emerald-950 font-medium underline"
        >
          {showRaw ? <EyeOff className="w-3.5 h-3.5" /> : <Eye className="w-3.5 h-3.5" />}
          {showRaw ? '切回脱敏预览视图' : '对照查看原始未脱敏文本'}
        </button>
      </div>

      {data?.task.has_tracked_changes && (
        <div className="bg-amber-50 border-b border-amber-200 px-6 py-2 text-xs text-amber-800 flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-600" />
          <span>检测到该 Word 文档残留未接受的“修订痕迹（Tracked Changes）”，建议确认最终文本版本。</span>
        </div>
      )}

      {error && (
        <div className="mx-6 mt-3 p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs">
          {error}
        </div>
      )}

      {/* Two-Column Desensitization Workbench */}
      <div className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
        {/* Left: Desensitized Document Preview */}
        <div
          ref={leftScrollRef}
          onMouseUp={handleDocumentMouseUp}
          className="lg:col-span-8 overflow-y-auto p-6 bg-slate-50 border-r border-slate-200"
        >
          <div className="max-w-3xl mx-auto bg-white rounded-xl border border-slate-200 shadow-sm p-8 space-y-4">
            <div className="sticky top-0 z-10 -mx-8 -mt-8 px-8 py-3 mb-2 bg-white/95 backdrop-blur border-b border-slate-100 space-y-2">
              <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-500">
                <span>
                  {showRaw
                    ? '原始文档内容（仅内网可见）'
                    : '待出境脱敏预览（划选漏网词可补充，点击右侧实体可快速定位）'}
                </span>
                <div className="flex items-center gap-2">
                  <div className="relative">
                    <Search className="w-3 h-3 text-slate-400 absolute left-2 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={docSearch}
                      onChange={(e) => setDocSearch(e.target.value)}
                      placeholder="搜索文档原文/替换词..."
                      className="pl-6 pr-6 py-1 rounded-md border border-slate-200 bg-slate-50 text-[11px] w-44 focus:w-56 focus:bg-white focus:outline-none focus:ring-1 focus:ring-blue-500 transition-all"
                    />
                    {docSearch && (
                      <button
                        type="button"
                        onClick={() => setDocSearch('')}
                        className="absolute right-1.5 top-1/2 -translate-y-1/2 text-slate-400 hover:text-slate-700"
                      >
                        <X className="w-3 h-3" />
                      </button>
                    )}
                  </div>
                  {docSearch.trim() && (
                    <span className="text-[11px] text-blue-700 font-medium">
                      命中 {visibleBlocks.length} 段
                    </span>
                  )}
                </div>
              </div>

              {focusedEntity && focusedBlockIds.length > 0 && (
                <div className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5 rounded-lg bg-blue-50 border border-blue-200 text-xs text-blue-900">
                  <div className="flex items-center gap-1.5 min-w-0">
                    <Crosshair className="w-3.5 h-3.5 text-blue-600 shrink-0" />
                    <span className="truncate">
                      定位实体：<strong>{focusedEntity.original}</strong> →{' '}
                      <span className="font-mono">{focusedEntity.placeholder}</span>
                    </span>
                  </div>
                  <div className="flex items-center gap-1.5 shrink-0">
                    <span className="font-mono text-[11px] text-blue-700">
                      {focusedOccIdx + 1} / {focusedBlockIds.length} 段
                    </span>
                    <button
                      type="button"
                      onClick={() => stepFocusedEntity(-1)}
                      title="上一处"
                      className="p-0.5 rounded border border-blue-200 bg-white hover:bg-blue-100 text-blue-700"
                    >
                      <ChevronLeft className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => stepFocusedEntity(1)}
                      title="下一处"
                      className="p-0.5 rounded border border-blue-200 bg-white hover:bg-blue-100 text-blue-700"
                    >
                      <ChevronRight className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => setFocusedEntityId(null)}
                      title="清除定位"
                      className="p-0.5 rounded text-blue-500 hover:text-blue-900"
                    >
                      <X className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
              )}
            </div>

            {visibleBlocks.map((b) => {
              const isFocusedBlock =
                Boolean(focusedEntity) && focusedBlockIds[focusedOccIdx] === b.id;
              const isMatchedBlock = Boolean(focusedEntity) && focusedBlockIds.includes(b.id);
              const focusPh = focusedEntity?.enabled ? focusedEntity.placeholder : null;
              return (
                <div
                  key={b.id}
                  ref={(el) => {
                    blockRefs.current[b.id] = el;
                  }}
                  className={`leading-relaxed transition-all ${
                    isFocusedBlock
                      ? 'p-2.5 -mx-2.5 rounded-lg bg-blue-50/70 ring-2 ring-blue-500'
                      : isMatchedBlock
                      ? 'p-1.5 -mx-1.5 rounded-lg bg-blue-50/30 border-l-2 border-blue-300'
                      : ''
                  }`}
                >
                  {b.block_type === 'header' || b.block_type === 'footer' ? (
                    <div className="px-3 py-2 rounded-lg bg-sky-50/70 border border-dashed border-sky-300 text-xs text-slate-700 flex items-start gap-2">
                      <span className="shrink-0 px-1.5 py-0.5 rounded bg-sky-100 text-sky-800 font-semibold text-[10px]">
                        {b.block_type === 'header' ? '页眉' : '页脚'}
                      </span>
                      <span className="whitespace-pre-wrap break-all">
                        {showRaw
                          ? b.raw_text
                          : renderHighlightedDesensitizedText(
                              b.desensitized_text,
                              data?.entities || [],
                              focusPh
                            )}
                      </span>
                    </div>
                  ) : b.block_type === 'heading' ? (
                    <h3 className="text-base font-bold text-slate-900 pt-2">
                      {showRaw
                        ? b.raw_text
                        : renderHighlightedDesensitizedText(
                            b.desensitized_text,
                            data?.entities || [],
                            focusPh
                          )}
                    </h3>
                  ) : b.block_type === 'table' ? (
                    <pre className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-xs font-mono whitespace-pre-wrap text-slate-700 overflow-x-auto">
                      {showRaw
                        ? b.raw_text
                        : renderHighlightedDesensitizedText(
                            b.desensitized_text,
                            data?.entities || [],
                            focusPh
                          )}
                    </pre>
                  ) : (
                    <p className="text-sm text-slate-700 whitespace-pre-wrap">
                      {showRaw
                        ? b.raw_text
                        : renderHighlightedDesensitizedText(
                            b.desensitized_text,
                            data?.entities || [],
                            focusPh
                          )}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>

        {/* Right: Entity Controls & Manual Addition */}
        <div className="lg:col-span-4 overflow-y-auto p-5 bg-white space-y-5">
          {/* Manual Add Missed Sensitive Word */}
          <div className="p-3.5 rounded-xl bg-slate-50 border border-slate-200 space-y-2.5">
            <div className="text-xs font-semibold text-slate-800">补充漏网敏感词（支持左侧划选填入）</div>
            <div className="flex gap-1.5">
              <select
                value={newTermType}
                onChange={(e) =>
                  setNewTermType(
                    e.target.value as 'BRAND' | 'ORG' | 'PERSON' | 'HEADER' | 'CUSTOM'
                  )
                }
                className="rounded-lg border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-700"
              >
                <option value="BRAND">品牌核心词</option>
                <option value="ORG">公司机构</option>
                <option value="PERSON">自然人</option>
                <option value="HEADER">页眉标识</option>
                <option value="CUSTOM">自定义词</option>
              </select>
              <input
                type="text"
                value={newTerm}
                onChange={(e) => setNewTerm(e.target.value)}
                onKeyDown={(e) => e.key === 'Enter' && handleAddManualTerm()}
                placeholder="输入或在左侧划选原文..."
                className="flex-1 min-w-0 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
              <button
                onClick={handleAddManualTerm}
                disabled={updating || !newTerm.trim()}
                className="inline-flex items-center gap-1 px-3 py-1.5 rounded-lg bg-slate-900 hover:bg-slate-800 disabled:opacity-40 text-white text-xs font-medium shrink-0"
              >
                <Plus className="w-3.5 h-3.5" />
                脱敏
              </button>
            </div>
            <input
              type="text"
              value={newPlaceholder}
              onChange={(e) => setNewPlaceholder(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleAddManualTerm()}
              placeholder="自定义替换词（留空则自动生成如：某公司A / 张某）"
              className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
            <label className="flex items-center gap-1.5 text-[11px] text-slate-600 cursor-pointer">
              <input
                type="checkbox"
                checked={saveToGlobal}
                onChange={(e) => setSaveToGlobal(e.target.checked)}
                className="rounded border-slate-300 text-blue-600"
              />
              同时沉淀到公司全局敏感词库（后续审查自动识别）
            </label>
          </div>

          {/* Grouped Entity List */}
          <div className="space-y-4">
            <div className="flex items-center justify-between">
              <h3 className="text-xs font-semibold text-slate-700 uppercase tracking-wider">
                已识别敏感实体分组
              </h3>
              {updating && <Loader2 className="w-3.5 h-3.5 animate-spin text-blue-600" />}
            </div>

            {Object.entries(groupedEntities).map(([category, items]) => (
              <div key={category} className="space-y-2">
                <div className="text-xs font-semibold text-slate-600 flex items-center justify-between">
                  <span>{category}</span>
                  <span className="text-[11px] text-slate-400">{items.length} 项</span>
                </div>
                <div className="space-y-1.5">
                  {items.map((ent) => {
                    const badgeCls = ENTITY_BADGE_COLOR[ent.entity_type] || ENTITY_BADGE_COLOR.CUSTOM;
                    const isEntFocused = focusedEntityId === ent.id;
                    return (
                      <div
                        key={ent.id}
                        onClick={() => {
                          if (editingEntityId !== ent.id) handleFocusEntity(ent);
                        }}
                        title="点击定位左侧文档中出现位置（重复点击切换下一处）"
                        className={`p-2.5 rounded-lg border transition-colors cursor-pointer ${
                          isEntFocused
                            ? 'bg-blue-50/60 border-blue-500 ring-1 ring-blue-300'
                            : ent.enabled
                            ? 'bg-white border-slate-200 hover:border-blue-300'
                            : 'bg-slate-50 border-slate-200/70 opacity-60'
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="min-w-0">
                            <div className="text-xs font-medium text-slate-900 break-all flex items-center gap-1">
                              <span>{ent.original}</span>
                              {isEntFocused && (
                                <Crosshair className="w-3 h-3 text-blue-600 shrink-0" />
                              )}
                            </div>
                            {editingEntityId === ent.id ? (
                              <div
                                onClick={(e) => e.stopPropagation()}
                                className="flex items-center gap-1 mt-1.5"
                              >
                                <input
                                  type="text"
                                  value={editingPlaceholder}
                                  onChange={(e) => setEditingPlaceholder(e.target.value)}
                                  onKeyDown={(e) => {
                                    if (e.key === 'Enter') handleSavePlaceholder(ent.id);
                                    if (e.key === 'Escape') setEditingEntityId(null);
                                  }}
                                  autoFocus
                                  className="w-32 rounded border border-blue-400 bg-white px-1.5 py-0.5 text-[11px] focus:outline-none focus:ring-1 focus:ring-blue-500"
                                />
                                <button
                                  onClick={() => handleSavePlaceholder(ent.id)}
                                  disabled={updating}
                                  title="保存替换词"
                                  className="p-0.5 rounded bg-blue-600 text-white hover:bg-blue-700"
                                >
                                  <Check className="w-3 h-3" />
                                </button>
                                <button
                                  onClick={() => setEditingEntityId(null)}
                                  title="取消"
                                  className="p-0.5 rounded bg-slate-200 text-slate-600 hover:bg-slate-300"
                                >
                                  <X className="w-3 h-3" />
                                </button>
                              </div>
                            ) : (
                              <div className="flex items-center gap-1.5 mt-1 flex-wrap">
                                <span className={`text-[10px] font-mono px-1.5 py-0.5 rounded border ${badgeCls}`}>
                                  {ent.placeholder}
                                </span>
                                <button
                                  onClick={(e) => {
                                    e.stopPropagation();
                                    setEditingEntityId(ent.id);
                                    setEditingPlaceholder(ent.placeholder);
                                  }}
                                  disabled={updating}
                                  title="自定义替换词"
                                  className="p-0.5 rounded text-slate-400 hover:text-blue-600 hover:bg-blue-50"
                                >
                                  <Pencil className="w-3 h-3" />
                                </button>
                                <span className="text-[10px] text-slate-400">命中 {ent.count} 处</span>
                              </div>
                            )}
                          </div>
                          <div
                            onClick={(e) => e.stopPropagation()}
                            className="flex flex-col items-end gap-1 shrink-0"
                          >
                            <button
                              onClick={() => handleToggleEntity(ent.id)}
                              disabled={updating}
                              className={`px-2 py-0.5 rounded text-[11px] font-medium border ${
                                ent.enabled
                                  ? 'bg-emerald-50 text-emerald-700 border-emerald-200 hover:bg-rose-50 hover:text-rose-700 hover:border-rose-200'
                                  : 'bg-slate-100 text-slate-600 border-slate-200 hover:bg-blue-50 hover:text-blue-700'
                              }`}
                            >
                              {ent.enabled ? '已脱敏' : '已取消'}
                            </button>
                            <button
                              onClick={() => handleWhitelistEntity(ent)}
                              disabled={updating}
                              title="取消脱敏并永久加入全局白名单"
                              className="text-[10px] text-slate-400 hover:text-blue-600 underline"
                            >
                              加白名单
                            </button>
                          </div>
                        </div>
                      </div>
                    );
                  })}
                </div>
              </div>
            ))}
          </div>

          <div className="pt-2 border-t border-slate-100 text-[11px] text-slate-500 flex items-start gap-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
            <span>
              生成报告与导出 Word 批注时，系统会在公司本地自动将上述占位符还原为真实主体名称，不牺牲审阅可读性。
            </span>
          </div>
        </div>
      </div>
    </div>
  );
}
