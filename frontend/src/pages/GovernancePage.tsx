import { useEffect, useState } from 'react';
import {
  CheckCircle2,
  KeyRound,
  Lock,
  Plus,
  ShieldAlert,
  Trash2,
} from 'lucide-react';
import { api } from '../api/client';
import type { OutboundLogItem, SystemSettingsData, UserInfo } from '../types';

interface GovernancePageProps {
  mode: 'audit-logs' | 'settings';
  currentUser: UserInfo | null;
  onSettingsUpdated: () => void;
}

export function GovernancePage({ mode, currentUser, onSettingsUpdated }: GovernancePageProps) {
  const [logs, setLogs] = useState<OutboundLogItem[]>([]);
  const [logsError, setLogsError] = useState('');
  const [settingsData, setSettingsData] = useState<SystemSettingsData | null>(null);
  const [terms, setTerms] = useState<
    Array<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>
  >([]);
  const [form, setForm] = useState({
    llm_api_key: '',
    llm_base_url: '',
    llm_main_model: '',
    llm_verifier_model: '',
    llm_fast_model: '',
    file_retention_days: 7,
  });
  const [newTerm, setNewTerm] = useState('');
  const [newTermType, setNewTermType] = useState('ORG');
  const [newTermWhitelist, setNewTermWhitelist] = useState(false);
  const [savedNotice, setSavedNotice] = useState('');

  const loadLogs = async () => {
    setLogsError('');
    try {
      const list = await api.listOutboundLogs();
      setLogs(list);
    } catch (err) {
      setLogsError(err instanceof Error ? err.message : '加载审计日志失败');
    }
  };

  const loadSettings = async () => {
    const [st, tm] = await Promise.all([api.getSettings(), api.listSensitiveTerms()]);
    setSettingsData(st);
    setTerms(tm);
    setForm({
      llm_api_key: '',
      llm_base_url: st.llm_base_url,
      llm_main_model: st.llm_main_model,
      llm_verifier_model: st.llm_verifier_model,
      llm_fast_model: st.llm_fast_model,
      file_retention_days: st.file_retention_days,
    });
  };

  useEffect(() => {
    if (mode === 'audit-logs') loadLogs();
    if (mode === 'settings') loadSettings();
  }, [mode, currentUser?.username]);

  const handleSaveSettings = async () => {
    const payload: Record<string, unknown> = {
      llm_base_url: form.llm_base_url,
      llm_main_model: form.llm_main_model,
      llm_verifier_model: form.llm_verifier_model,
      llm_fast_model: form.llm_fast_model,
      file_retention_days: Number(form.file_retention_days) || 7,
    };
    if (form.llm_api_key.trim()) {
      payload.llm_api_key = form.llm_api_key.trim();
    }
    try {
      const updated = await api.updateSettings(payload);
      setSettingsData(updated);
      setForm((f) => ({ ...f, llm_api_key: '' }));
      onSettingsUpdated();
      setSavedNotice('系统与大模型网关配置已热更新生效！');
      setTimeout(() => setSavedNotice(''), 3500);
    } catch (err) {
      setSavedNotice(err instanceof Error ? err.message : '保存失败');
    }
  };

  const handleAddTerm = async () => {
    if (!newTerm.trim()) return;
    await api.addSensitiveTerm(newTerm.trim(), newTermType, newTermWhitelist);
    setNewTerm('');
    loadSettings();
  };

  if (mode === 'audit-logs') {
    return (
      <div className="p-6 max-w-7xl mx-auto space-y-5">
        <div>
          <h1 className="text-xl font-bold text-slate-900">出境脱敏文本审计日志</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            完整留存每次调用外部大模型 API 时实际发送的脱敏文本快照、模型版本与 Token 消耗，满足企业信息安全内审抽查要求。
          </p>
        </div>

        {logsError ? (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-center gap-2">
            <ShieldAlert className="w-5 h-5" />
            <span>{logsError}</span>
          </div>
        ) : logs.length === 0 ? (
          <div className="p-12 text-center bg-white rounded-xl border border-slate-200 text-sm text-slate-400">
            暂无出境调用记录。完成一次合同审查后，实际出境的脱敏载荷将记录于此。
          </div>
        ) : (
          <div className="space-y-3">
            {logs.map((lg) => (
              <div key={lg.id} className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
                  <div className="flex items-center gap-2">
                    <Lock className="w-3.5 h-3.5 text-emerald-600" />
                    <span className="font-semibold text-slate-900">{lg.file_name || lg.task_id}</span>
                    <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 font-mono">
                      {lg.provider_model}
                    </span>
                    <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-600">{lg.stage}</span>
                  </div>
                  <div className="text-slate-500">
                    Token: {lg.prompt_tokens}/{lg.completion_tokens} · 耗时 {lg.latency_ms}ms ·{' '}
                    {lg.created_at ? new Date(lg.created_at).toLocaleString('zh-CN') : ''}
                  </div>
                </div>
                <pre className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] font-mono text-slate-700 whitespace-pre-wrap max-h-40 overflow-y-auto">
                  {lg.sent_desensitized_payload}
                </pre>
              </div>
            ))}
          </div>
        )}
      </div>
    );
  }

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">系统与外部模型网关设置</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          采用统一 OpenAI 兼容适配层，支持热切换 DeepSeek / 通义千问等国内主流商业模型，并管理公司自定义脱敏词库。
        </p>
      </div>

      {savedNotice && (
        <div className="p-3 rounded-lg bg-emerald-50 border border-emerald-200 text-emerald-800 text-xs flex items-center gap-2">
          <CheckCircle2 className="w-4 h-4" />
          <span>{savedNotice}</span>
        </div>
      )}

      {/* LLM Gateway Config Card */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-blue-600" />
            <h2 className="text-sm font-bold text-slate-900">外部商业大模型 API 网关配置</h2>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {(settingsData?.presets || []).map((p) => (
              <button
                key={p.name}
                onClick={() =>
                  setForm((f) => ({
                    ...f,
                    llm_base_url: p.base_url,
                    llm_main_model: p.main_model,
                    llm_verifier_model: p.verifier_model,
                    llm_fast_model: p.fast_model,
                  }))
                }
                className="text-[11px] px-2.5 py-1 rounded-md bg-slate-100 hover:bg-blue-50 hover:text-blue-700 text-slate-700 font-medium"
              >
                套用：{p.name}
              </button>
            ))}
          </div>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block text-slate-600 mb-1">
              API Key（当前：{settingsData?.has_api_key ? settingsData.llm_api_key_masked : '未配置，使用本地演示模式'}）
            </label>
            <input
              type="password"
              value={form.llm_api_key}
              onChange={(e) => setForm({ ...form, llm_api_key: e.target.value })}
              placeholder="留空保持不变；输入新 sk-... 即可切换至真实外部模型"
              className="w-full rounded-lg border border-slate-300 px-3 py-2"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">OpenAI 兼容 Base URL</label>
            <input
              value={form.llm_base_url}
              onChange={(e) => setForm({ ...form, llm_base_url: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">主审查推理模型（Checklist & RAG）</label>
            <input
              value={form.llm_main_model}
              onChange={(e) => setForm({ ...form, llm_main_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">二次独立复核模型（Verifier）</label>
            <input
              value={form.llm_verifier_model}
              onChange={(e) => setForm({ ...form, llm_verifier_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">原件与脱敏映射表自动清理周期（天）</label>
            <input
              type="number"
              min={1}
              max={90}
              value={form.file_retention_days}
              onChange={(e) => setForm({ ...form, file_retention_days: Number(e.target.value) })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2"
            />
          </div>
        </div>

        <div className="flex items-center justify-between pt-2">
          <button
            onClick={async () => {
              const res = await api.purgeExpired();
              setSavedNotice(`清理完成：已销毁 ${res.removed_files} 份过期原件，清空 ${res.cleared_vaults} 份过期映射表`);
            }}
            className="text-xs text-slate-600 hover:text-rose-700 underline"
          >
            立即执行过期文件与映射表销毁
          </button>
          <button
            onClick={handleSaveSettings}
            className="px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
          >
            保存并热生效
          </button>
        </div>
      </div>

      {/* Custom Sensitive Dictionary & Whitelist */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <h2 className="text-sm font-bold text-slate-900">企业自定义敏感词库与脱敏白名单</h2>
        <div className="flex flex-wrap gap-2 text-xs">
          <input
            value={newTerm}
            onChange={(e) => setNewTerm(e.target.value)}
            placeholder="输入公司名、核心客户名、项目代号或白名单术语..."
            className="flex-1 min-w-[240px] rounded-lg border border-slate-300 px-3 py-2"
          />
          <select
            value={newTermType}
            onChange={(e) => setNewTermType(e.target.value)}
            className="rounded-lg border border-slate-300 px-2.5 py-2"
          >
            <option value="ORG">公司主体</option>
            <option value="PERSON">自然人</option>
            <option value="CUSTOM">项目代号/敏感词</option>
          </select>
          <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 bg-slate-50">
            <input
              type="checkbox"
              checked={newTermWhitelist}
              onChange={(e) => setNewTermWhitelist(e.target.checked)}
            />
            设为白名单（永不脱敏）
          </label>
          <button
            onClick={handleAddTerm}
            className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-slate-900 text-white font-medium"
          >
            <Plus className="w-3.5 h-3.5" />
            添加
          </button>
        </div>

        <div className="flex flex-wrap gap-2">
          {terms.map((t) => (
            <span
              key={t.id}
              className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border ${
                t.is_whitelist
                  ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                  : 'bg-indigo-50 text-indigo-800 border-indigo-200'
              }`}
            >
              <span>{t.term}</span>
              <span className="text-[10px] opacity-70">{t.is_whitelist ? '白名单' : t.entity_type}</span>
              <button
                onClick={async () => {
                  await api.deleteSensitiveTerm(t.id);
                  loadSettings();
                }}
                className="hover:text-rose-600"
              >
                <Trash2 className="w-3 h-3" />
              </button>
            </span>
          ))}
        </div>
      </div>
    </div>
  );
}
