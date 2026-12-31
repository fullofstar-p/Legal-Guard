import { useEffect, useState } from 'react';
import { Loader2, RefreshCw, X } from 'lucide-react';
import type { RuleSet } from '../types';

interface ReAuditModalProps {
  open: boolean;
  fileName: string;
  ruleSets: RuleSet[];
  initialRuleSetIds: string[];
  submitting?: boolean;
  onClose: () => void;
  onConfirm: (selectedRuleSetIds: string[]) => Promise<void> | void;
}

const STANCE_LABEL: Record<string, string> = {
  PARTY_A: '我方甲方',
  PARTY_B: '我方乙方',
  NEUTRAL: '中立审查',
};

export function ReAuditModal({
  open,
  fileName,
  ruleSets,
  initialRuleSetIds,
  submitting = false,
  onClose,
  onConfirm,
}: ReAuditModalProps) {
  const activeRuleSets = ruleSets.filter((r) => r.is_active);
  const selectable = activeRuleSets.length > 0 ? activeRuleSets : ruleSets;
  const [selectedIds, setSelectedIds] = useState<string[]>([]);

  useEffect(() => {
    if (!open) return;
    const validInit = initialRuleSetIds.filter((id) => selectable.some((r) => r.id === id));
    if (validInit.length > 0) {
      setSelectedIds(validInit);
    } else if (selectable.length > 0) {
      setSelectedIds([selectable[0].id]);
    } else {
      setSelectedIds([]);
    }
  }, [open, initialRuleSetIds, selectable.length]);

  if (!open) return null;

  const toggle = (id: string) => {
    setSelectedIds((prev) => {
      if (prev.includes(id)) {
        if (prev.length === 1) return prev;
        return prev.filter((x) => x !== id);
      }
      return [...prev, id];
    });
  };

  const totalRules = selectable
    .filter((r) => selectedIds.includes(r.id))
    .reduce((sum, r) => sum + r.published_count, 0);

  return (
    <div className="fixed inset-0 bg-slate-900/45 flex items-center justify-center z-50 p-4">
      <div className="bg-white rounded-xl border border-slate-200 shadow-2xl max-w-lg w-full p-5 space-y-4">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h3 className="text-base font-bold text-slate-900">重新审查 · 选择适用合规规则集</h3>
            <p className="text-xs text-slate-500 mt-1">
              将复用《{fileName}》已确认的本地脱敏文本，无需重新上传，可自由更换或组合规则集后重新执行双引擎审查。
            </p>
          </div>
          <button
            type="button"
            onClick={onClose}
            className="p-1 rounded-lg text-slate-400 hover:text-slate-700 hover:bg-slate-100"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        <div className="space-y-2">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-slate-700">
              已选 {selectedIds.length} 个规则集（共 {totalRules} 条已发布规则）
            </span>
            {selectable.length > 1 && (
              <button
                type="button"
                onClick={() =>
                  setSelectedIds(
                    selectedIds.length === selectable.length
                      ? [selectable[0].id]
                      : selectable.map((r) => r.id)
                  )
                }
                className="text-[11px] text-blue-600 hover:underline"
              >
                {selectedIds.length === selectable.length ? '仅保留首项' : '全选全部规则集'}
              </button>
            )}
          </div>

          <div className="max-h-60 overflow-y-auto rounded-lg border border-slate-200 bg-slate-50/60 p-2 space-y-1.5">
            {selectable.map((rs) => {
              const checked = selectedIds.includes(rs.id);
              return (
                <label
                  key={rs.id}
                  className={`flex items-center justify-between gap-2 px-3 py-2 rounded-lg cursor-pointer text-xs border transition-colors ${
                    checked
                      ? 'bg-blue-50 text-blue-950 border-blue-300 font-medium'
                      : 'bg-white text-slate-700 border-slate-200/80 hover:border-slate-300'
                  }`}
                >
                  <span className="flex items-center gap-2 min-w-0">
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggle(rs.id)}
                      className="rounded border-slate-300 text-blue-600 shrink-0"
                    />
                    <span className="truncate">{rs.name}</span>
                  </span>
                  <span className="text-[11px] text-slate-500 shrink-0">
                    {rs.published_count} 条 · {STANCE_LABEL[rs.party_stance] || rs.party_stance}
                  </span>
                </label>
              );
            })}
          </div>
        </div>

        <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="px-3.5 py-2 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
          >
            取消
          </button>
          <button
            type="button"
            disabled={submitting || selectedIds.length === 0}
            onClick={() => onConfirm(selectedIds)}
            className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
          >
            {submitting ? (
              <Loader2 className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <RefreshCw className="w-3.5 h-3.5" />
            )}
            确认按所选规则重审
          </button>
        </div>
      </div>
    </div>
  );
}
