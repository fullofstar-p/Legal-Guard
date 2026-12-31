import { useCallback, useEffect, useState } from 'react';
import { Activity, Cpu, HardDrive, ShieldCheck, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import type { SystemSettingsData, UserInfo } from '../types';

interface SystemSecurityPageProps {
  currentUser: UserInfo;
  onSettingsUpdated: () => void;
}

export function SystemSecurityPage({ currentUser, onSettingsUpdated }: SystemSecurityPageProps) {
  const { notify, confirm } = useFeedback();
  const canWriteSettings =
    currentUser.role === 'ADMIN' || Boolean(currentUser.permissions?.includes('settings:write'));
  const canPurge =
    currentUser.role === 'ADMIN' || Boolean(currentUser.permissions?.includes('purge:execute'));

  const [settingsData, setSettingsData] = useState<SystemSettingsData | null>(null);
  const [retentionDays, setRetentionDays] = useState(7);
  const [autoPurgeEnabled, setAutoPurgeEnabled] = useState(true);

  const loadSettings = useCallback(async () => {
    try {
      const st = await api.getSettings();
      setSettingsData(st);
      setRetentionDays(st.file_retention_days);
      setAutoPurgeEnabled(st.auto_purge_enabled);
    } catch (err) {
      notify('error', '加载存储与引擎配置失败', err instanceof Error ? err.message : undefined);
    }
  }, [notify]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const handleSavePolicy = async () => {
    try {
      const updated = await api.updateSettings({
        file_retention_days: Number(retentionDays) || 7,
        auto_purge_enabled: autoPurgeEnabled,
      });
      setSettingsData(updated);
      onSettingsUpdated();
      notify('success', '敏感文件保留与定时销毁策略已更新');
    } catch (err) {
      notify('error', '保存策略失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handlePurgeExpired = async () => {
    const ok = await confirm({
      title: '立即销毁过期敏感文件与映射库？',
      description:
        '将清理所有已超过保留周期的本地合同原件并清空对应的 AES 脱敏实体映射表，此操作不可恢复。',
      confirmText: '确认立即清理',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.purgeExpired();
      await loadSettings();
      notify(
        'success',
        '过期敏感数据清理完成',
        `已销毁 ${res.removed_files} 份过期原件，清空 ${res.cleared_vaults} 份过期映射表`
      );
    } catch (err) {
      notify('error', '清理失败', err instanceof Error ? err.message : undefined);
    }
  };

  return (
    <div className="p-6 max-w-5xl mx-auto space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">存储治理与本地解析引擎</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          管理本地文档解析与扫描件 OCR 引擎运行状态、敏感原件与 AES 脱敏映射表生命周期及自动销毁任务。
        </p>
      </div>

      {/* Status Overview */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex items-start gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600 shrink-0">
            <Cpu className="w-5 h-5" />
          </div>
          <div className="text-xs space-y-1.5">
            <div className="font-bold text-sm text-slate-900">本地文档解析与 OCR 引擎</div>
            <div className="text-slate-700 font-medium">
              {settingsData?.ocr_capabilities?.engine_label || '检测中...'}
            </div>
            <div className="text-[11px] text-slate-500 leading-relaxed">
              支持格式：.doc（Word 97-2003 二进制 / OA 导出兼容格式）、.docx（含表格与原生批注回写）、.pptx（含幻灯片表格与备注）、.xlsx（多 Sheet 合并单元格展开）、.pdf（文字层直提 + 扫描件 RapidOCR）、.txt/.md
            </div>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm flex items-start gap-3.5">
          <div className="w-10 h-10 rounded-xl bg-emerald-50 border border-emerald-200 flex items-center justify-center text-emerald-600 shrink-0">
            <Activity className="w-5 h-5" />
          </div>
          <div className="text-xs space-y-1.5">
            <div className="font-bold text-sm text-slate-900 flex items-center gap-2">
              <span>定时自动销毁巡检</span>
              <span
                className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                  autoPurgeEnabled
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-slate-200 text-slate-600'
                }`}
              >
                {autoPurgeEnabled ? '已开启 (每6小时)' : '已暂停'}
              </span>
            </div>
            <div className="text-slate-700">
              {settingsData?.last_purge_summary || '尚未执行定时清理'}
            </div>
            {settingsData?.last_purge_at && (
              <div className="text-[11px] text-slate-400">
                上次巡检时间：{new Date(settingsData.last_purge_at).toLocaleString('zh-CN')}
              </div>
            )}
          </div>
        </div>
      </div>

      {/* Retention Policy Card */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <div className="flex items-center gap-2">
          <HardDrive className="w-4 h-4 text-blue-600" />
          <h2 className="text-sm font-bold text-slate-900">敏感合同原件与脱敏映射库保留策略</h2>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block text-slate-600 mb-1.5 font-medium">
              敏感原件与 AES 映射表保留周期（天）
            </label>
            <input
              type="number"
              min={1}
              max={90}
              disabled={!canWriteSettings}
              value={retentionDays}
              onChange={(e) => setRetentionDays(Number(e.target.value))}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 disabled:bg-slate-50"
            />
            <p className="text-[11px] text-slate-400 mt-1">
              超过保留周期的任务将自动物理销毁原始上传文件，并清空对应的实体加密映射表。
            </p>
          </div>

          <div className="flex flex-col justify-center">
            <label className="inline-flex items-center gap-2.5 p-3.5 rounded-lg border border-slate-200 bg-slate-50 cursor-pointer">
              <input
                type="checkbox"
                disabled={!canWriteSettings}
                checked={autoPurgeEnabled}
                onChange={(e) => setAutoPurgeEnabled(e.target.checked)}
                className="rounded border-slate-300 text-blue-600"
              />
              <div>
                <div className="font-semibold text-slate-800">启用后台定时自动销毁任务</div>
                <div className="text-[11px] text-slate-500 mt-0.5">
                  后端每 6 小时自动巡检一次过期文件与映射库，满足数据最小化留存合规要求
                </div>
              </div>
            </label>
          </div>
        </div>

        <div className="flex flex-wrap items-center justify-between gap-3 pt-3 border-t border-slate-100">
          {canPurge ? (
            <button
              onClick={handlePurgeExpired}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-rose-200 bg-rose-50 hover:bg-rose-100 text-rose-700 text-xs font-medium"
            >
              <Trash2 className="w-3.5 h-3.5" />
              立即执行一次过期数据销毁
            </button>
          ) : (
            <span />
          )}

          {canWriteSettings && (
            <button
              onClick={handleSavePolicy}
              className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
            >
              <ShieldCheck className="w-3.5 h-3.5" />
              保存留存策略
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
