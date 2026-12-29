import { useCallback, useEffect, useState } from 'react';
import {
  KeyRound,
  Lock,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
} from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { Pagination } from '../components/Pagination';
import type { OutboundLogItem, SystemSettingsData, UserInfo } from '../types';

interface GovernancePageProps {
  mode: 'audit-logs' | 'settings';
  currentUser: UserInfo | null;
  onSettingsUpdated: () => void;
}

export function GovernancePage({ mode, currentUser, onSettingsUpdated }: GovernancePageProps) {
  const { notify, confirm } = useFeedback();

  // Outbound logs paginated state
  const [logs, setLogs] = useState<OutboundLogItem[]>([]);
  const [logPage, setLogPage] = useState(1);
  const [logPageSize, setLogPageSize] = useState(10);
  const [logTotal, setLogTotal] = useState(0);
  const [logTotalPages, setLogTotalPages] = useState(1);
  const [logKeyword, setLogKeyword] = useState('');
  const [logsError, setLogsError] = useState('');

  // Settings & Sensitive terms paginated state
  const [settingsData, setSettingsData] = useState<SystemSettingsData | null>(null);
  const [terms, setTerms] = useState<
    Array<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>
  >([]);
  const [termPage, setTermPage] = useState(1);
  const [termPageSize, setTermPageSize] = useState(15);
  const [termTotal, setTermTotal] = useState(0);
  const [termTotalPages, setTermTotalPages] = useState(1);
  const [termKeyword, setTermKeyword] = useState('');
  const [selectedTermIds, setSelectedTermIds] = useState<string[]>([]);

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

  const loadLogs = useCallback(async () => {
    setLogsError('');
    try {
      const res = await api.listOutboundLogs({
        page: logPage,
        page_size: logPageSize,
        keyword: logKeyword.trim() || undefined,
      });
      setLogs(res.items);
      setLogTotal(res.total);
      setLogTotalPages(res.total_pages);
      if (res.page !== logPage) setLogPage(res.page);
    } catch (err) {
      setLogsError(err instanceof Error ? err.message : '加载审计日志失败');
    }
  }, [logPage, logPageSize, logKeyword]);

  const loadSettingsOnly = useCallback(async () => {
    try {
      const st = await api.getSettings();
      setSettingsData(st);
      setForm({
        llm_api_key: '',
        llm_base_url: st.llm_base_url,
        llm_main_model: st.llm_main_model,
        llm_verifier_model: st.llm_verifier_model,
        llm_fast_model: st.llm_fast_model,
        file_retention_days: st.file_retention_days,
      });
    } catch (err) {
      notify('error', '加载系统设置失败', err instanceof Error ? err.message : undefined);
    }
  }, [notify]);

  const loadTerms = useCallback(async () => {
    try {
      const res = await api.listSensitiveTerms({
        page: termPage,
        page_size: termPageSize,
        keyword: termKeyword.trim() || undefined,
      });
      setTerms(res.items);
      setTermTotal(res.total);
      setTermTotalPages(res.total_pages);
      if (res.page !== termPage) setTermPage(res.page);
    } catch (err) {
      notify('error', '加载敏感词库失败', err instanceof Error ? err.message : undefined);
    }
  }, [termPage, termPageSize, termKeyword, notify]);

  useEffect(() => {
    if (mode === 'audit-logs') loadLogs();
  }, [mode, loadLogs, currentUser?.username]);

  useEffect(() => {
    if (mode === 'settings') loadSettingsOnly();
  }, [mode, loadSettingsOnly, currentUser?.username]);

  useEffect(() => {
    if (mode === 'settings') loadTerms();
  }, [mode, loadTerms, currentUser?.username]);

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
      notify('success', '系统与大模型网关配置已保存', '新模型配置已热更新生效，无需重启服务');
    } catch (err) {
      notify('error', '保存配置失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handlePurgeExpired = async () => {
    const ok = await confirm({
      title: '立即销毁过期敏感文件与映射库？',
      description: '将清理所有已超过保留周期的本地合同原件并清空对应的 AES 脱敏实体映射表，不可恢复。',
      confirmText: '确认立即清理',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.purgeExpired();
      notify(
        'success',
        '过期敏感数据清理完成',
        `已销毁 ${res.removed_files} 份过期原件，清空 ${res.cleared_vaults} 份过期映射表`
      );
    } catch (err) {
      notify('error', '清理失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleAddTerm = async () => {
    const val = newTerm.trim();
    if (!val) {
      notify('warning', '请输入词条内容');
      return;
    }
    try {
      await api.addSensitiveTerm(val, newTermType, newTermWhitelist);
      setNewTerm('');
      setTermPage(1);
      await loadTerms();
      notify(
        'success',
        newTermWhitelist ? `已添加到脱敏白名单：${val}` : `已添加到企业敏感词库：${val}`
      );
    } catch (err) {
      notify('error', '添加词条失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteTerm = async (t: { id: string; term: string; is_whitelist: boolean }) => {
    const ok = await confirm({
      title: `确认删除${t.is_whitelist ? '白名单' : '敏感词'}？`,
      description: `删除「${t.term}」后，后续文档脱敏将不再应用该自定义词条。`,
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteSensitiveTerm(t.id);
      setSelectedTermIds((prev) => prev.filter((id) => id !== t.id));
      await loadTerms();
      notify('success', '词条已删除', t.term);
    } catch (err) {
      notify('error', '删除词条失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleBatchDeleteTerms = async () => {
    if (selectedTermIds.length === 0) return;
    const ok = await confirm({
      title: `确认批量删除选中的 ${selectedTermIds.length} 个词条？`,
      description: '删除后，这些自定义敏感词或白名单将不再作用于后续本地脱敏。',
      confirmText: `确认删除 (${selectedTermIds.length})`,
      variant: 'danger',
    });
    if (!ok) return;
    try {
      const res = await api.batchDeleteSensitiveTerms(selectedTermIds);
      setSelectedTermIds([]);
      await loadTerms();
      notify('success', `已批量删除 ${res.deleted_count} 个词条`);
    } catch (err) {
      notify('error', '批量删除词条失败', err instanceof Error ? err.message : undefined);
    }
  };

  const allTermsOnPageSelected =
    terms.length > 0 && terms.every((t) => selectedTermIds.includes(t.id));
  const toggleAllTermsOnPage = () => {
    if (allTermsOnPageSelected) {
      const pageSet = new Set(terms.map((t) => t.id));
      setSelectedTermIds((prev) => prev.filter((id) => !pageSet.has(id)));
    } else {
      setSelectedTermIds((prev) => Array.from(new Set([...prev, ...terms.map((t) => t.id)])));
    }
  };

  if (mode === 'audit-logs') {
    return (
      <div className="p-6 max-w-7xl mx-auto space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h1 className="text-xl font-bold text-slate-900">出境脱敏文本审计日志</h1>
            <p className="text-sm text-slate-500 mt-0.5">
              完整留存每次调用外部大模型 API 时实际发送的脱敏文本快照、模型版本与 Token 消耗，满足企业信息安全内审抽查要求。
            </p>
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            <input
              value={logKeyword}
              onChange={(e) => {
                setLogKeyword(e.target.value);
                setLogPage(1);
              }}
              placeholder="搜索模型名、阶段或脱敏内容..."
              className="pl-8 pr-3 py-2 rounded-lg border border-slate-300 bg-white text-xs w-64 focus:outline-none focus:ring-2 focus:ring-blue-500"
            />
          </div>
        </div>

        {logsError ? (
          <div className="p-4 rounded-xl bg-rose-50 border border-rose-200 text-rose-700 text-sm flex items-center gap-2">
            <ShieldAlert className="w-5 h-5" />
            <span>{logsError}</span>
          </div>
        ) : logs.length === 0 ? (
          <div className="p-12 text-center bg-white rounded-xl border border-slate-200 text-sm text-slate-400">
            {logKeyword
              ? '未找到匹配的审计日志记录。'
              : '暂无出境调用记录。完成一次合同审查后，实际出境的脱敏载荷将记录于此。'}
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

            <div className="bg-white rounded-xl border border-slate-200 overflow-hidden shadow-sm">
              <Pagination
                page={logPage}
                pageSize={logPageSize}
                total={logTotal}
                totalPages={logTotalPages}
                pageSizeOptions={[5, 10, 20, 50]}
                onPageChange={setLogPage}
                onPageSizeChange={(sz) => {
                  setLogPageSize(sz);
                  setLogPage(1);
                }}
              />
            </div>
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
                onClick={() => {
                  setForm((f) => ({
                    ...f,
                    llm_base_url: p.base_url,
                    llm_main_model: p.main_model,
                    llm_verifier_model: p.verifier_model,
                    llm_fast_model: p.fast_model,
                  }));
                  notify('info', `已套用预设：${p.name}`, '填入 API Key 后点击「保存并热生效」即可启用');
                }}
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
            onClick={handlePurgeExpired}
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

      {/* Custom Sensitive Dictionary & Whitelist (Paginated) */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <h2 className="text-sm font-bold text-slate-900">企业自定义敏感词库与脱敏白名单</h2>
            <div className="flex flex-wrap items-center gap-2">
              {terms.length > 0 && (
                <label className="inline-flex items-center gap-1.5 text-xs text-slate-600 cursor-pointer mr-1">
                  <input
                    type="checkbox"
                    checked={allTermsOnPageSelected}
                    onChange={toggleAllTermsOnPage}
                    className="rounded border-slate-300 text-blue-600"
                  />
                  全选本页
                </label>
              )}
              {selectedTermIds.length > 0 && (
                <div className="inline-flex items-center gap-2 px-2.5 py-1 rounded-lg bg-rose-50 border border-rose-200 text-xs">
                  <span className="text-rose-800 font-medium">已选 {selectedTermIds.length} 项</span>
                  <button
                    onClick={handleBatchDeleteTerms}
                    className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-rose-600 hover:bg-rose-700 text-white font-medium"
                  >
                    <Trash2 className="w-3 h-3" />
                    批量删除
                  </button>
                  <button
                    onClick={() => setSelectedTermIds([])}
                    className="text-rose-700 hover:underline"
                  >
                    取消
                  </button>
                </div>
              )}
              <div className="relative">
                <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
                <input
                  value={termKeyword}
                  onChange={(e) => {
                    setTermKeyword(e.target.value);
                    setTermPage(1);
                  }}
                  placeholder="筛选词条..."
                  className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-44 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>
          </div>

          <div className="flex flex-wrap gap-2 text-xs">
            <input
              value={newTerm}
              onChange={(e) => setNewTerm(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && handleAddTerm()}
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
            <label className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-200 bg-slate-50 cursor-pointer">
              <input
                type="checkbox"
                checked={newTermWhitelist}
                onChange={(e) => setNewTermWhitelist(e.target.checked)}
              />
              设为白名单（永不脱敏）
            </label>
            <button
              onClick={handleAddTerm}
              className="inline-flex items-center gap-1 px-4 py-2 rounded-lg bg-slate-900 hover:bg-slate-800 text-white font-medium"
            >
              <Plus className="w-3.5 h-3.5" />
              添加
            </button>
          </div>

          {terms.length === 0 ? (
            <div className="py-6 text-center text-xs text-slate-400">暂无匹配词条</div>
          ) : (
            <div className="flex flex-wrap gap-2">
              {terms.map((t) => {
                const isChecked = selectedTermIds.includes(t.id);
                return (
                  <span
                    key={t.id}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full text-xs border transition-colors ${
                      isChecked
                        ? 'bg-rose-50 text-rose-900 border-rose-400 ring-1 ring-rose-200'
                        : t.is_whitelist
                        ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                        : 'bg-indigo-50 text-indigo-800 border-indigo-200'
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={isChecked}
                      onChange={() =>
                        setSelectedTermIds((prev) =>
                          prev.includes(t.id)
                            ? prev.filter((id) => id !== t.id)
                            : [...prev, t.id]
                        )
                      }
                      className="rounded border-slate-300 text-blue-600 cursor-pointer"
                    />
                    <span>{t.term}</span>
                    <span className="text-[10px] opacity-70">{t.is_whitelist ? '白名单' : t.entity_type}</span>
                    <button
                      onClick={() => handleDeleteTerm(t)}
                      className="hover:text-rose-600"
                      title="删除词条"
                    >
                      <Trash2 className="w-3 h-3" />
                    </button>
                  </span>
                );
              })}
            </div>
          )}
        </div>

        <Pagination
          page={termPage}
          pageSize={termPageSize}
          total={termTotal}
          totalPages={termTotalPages}
          pageSizeOptions={[10, 15, 30, 50]}
          onPageChange={setTermPage}
          onPageSizeChange={(sz) => {
            setTermPageSize(sz);
            setTermPage(1);
          }}
        />
      </div>
    </div>
  );
}
