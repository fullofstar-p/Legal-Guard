import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Cpu,
  KeyRound,
  Loader2,
  Lock,
  Plus,
  Search,
  ShieldAlert,
  Trash2,
  UserPlus,
  Users,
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

const ROLE_BADGE: Record<string, { label: string; cls: string }> = {
  ADMIN: { label: '系统管理员 (ADMIN)', cls: 'bg-purple-50 text-purple-700 border-purple-200' },
  LEGAL: { label: '法务审核员 (LEGAL)', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  BUSINESS: { label: '业务经办人 (BUSINESS)', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
};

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

  // Settings, OCR & Auto-purge state
  const [settingsData, setSettingsData] = useState<SystemSettingsData | null>(null);
  const [testingConn, setTestingConn] = useState(false);
  const [connResult, setConnResult] = useState<{
    ok: boolean;
    model: string;
    latency_ms: number;
    reply_preview: string;
    error: string;
  } | null>(null);

  // Sensitive terms paginated state
  const [terms, setTerms] = useState<
    Array<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>
  >([]);
  const [termPage, setTermPage] = useState(1);
  const [termPageSize, setTermPageSize] = useState(15);
  const [termTotal, setTermTotal] = useState(0);
  const [termTotalPages, setTermTotalPages] = useState(1);
  const [termKeyword, setTermKeyword] = useState('');
  const [selectedTermIds, setSelectedTermIds] = useState<string[]>([]);

  // RBAC team users state
  const [users, setUsers] = useState<UserInfo[]>([]);
  const [showAddUser, setShowAddUser] = useState(false);
  const [userForm, setUserForm] = useState({
    username: '',
    display_name: '',
    role: 'BUSINESS',
    department: '供应链采购部',
  });

  const [form, setForm] = useState({
    llm_api_key: '',
    llm_base_url: '',
    llm_main_model: '',
    llm_verifier_model: '',
    llm_fast_model: '',
    file_retention_days: 7,
    auto_purge_enabled: true,
  });
  const [newTerm, setNewTerm] = useState('');
  const [newTermType, setNewTermType] = useState('ORG');
  const [newTermWhitelist, setNewTermWhitelist] = useState(false);

  const isAdmin = currentUser?.role === 'ADMIN';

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
      const [st, uList] = await Promise.all([api.getSettings(), api.listUsers()]);
      setSettingsData(st);
      setUsers(uList);
      setForm({
        llm_api_key: '',
        llm_base_url: st.llm_base_url,
        llm_main_model: st.llm_main_model,
        llm_verifier_model: st.llm_verifier_model,
        llm_fast_model: st.llm_fast_model,
        file_retention_days: st.file_retention_days,
        auto_purge_enabled: st.auto_purge_enabled,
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
      auto_purge_enabled: form.auto_purge_enabled,
    };
    if (form.llm_api_key.trim()) {
      payload.llm_api_key = form.llm_api_key.trim();
    }
    try {
      const updated = await api.updateSettings(payload);
      setSettingsData(updated);
      setForm((f) => ({ ...f, llm_api_key: '' }));
      onSettingsUpdated();
      notify('success', '系统与大模型网关配置已保存', '新配置与定时清理策略已热更新生效');
    } catch (err) {
      notify('error', '保存配置失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleTestConnection = async () => {
    setTestingConn(true);
    setConnResult(null);
    try {
      const res = await api.testLLMConnection({
        llm_api_key: form.llm_api_key.trim() || undefined,
        llm_base_url: form.llm_base_url.trim() || undefined,
        llm_main_model: form.llm_main_model.trim() || undefined,
      });
      setConnResult(res);
      if (res.ok) {
        notify('success', `API 连通成功（${res.latency_ms}ms）`, `模型 ${res.model} 响应正常`);
      } else {
        notify('error', 'API 连通测试未通过', res.error);
      }
    } catch (err) {
      notify('error', '连通测试异常', err instanceof Error ? err.message : undefined);
    } finally {
      setTestingConn(false);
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
      await loadSettingsOnly();
      notify(
        'success',
        '过期敏感数据清理完成',
        `已销毁 ${res.removed_files} 份过期原件，清空 ${res.cleared_vaults} 份过期映射表`
      );
    } catch (err) {
      notify('error', '清理失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleCreateUser = async () => {
    if (!userForm.username.trim() || !userForm.display_name.trim()) {
      notify('warning', '请填写登录账号和成员姓名');
      return;
    }
    try {
      await api.createUser(userForm);
      setShowAddUser(false);
      setUserForm({ username: '', display_name: '', role: 'BUSINESS', department: '供应链采购部' });
      await loadSettingsOnly();
      onSettingsUpdated();
      notify('success', '团队成员已创建', '可在左下角身份切换器中验证对应 RBAC 权限');
    } catch (err) {
      notify('error', '创建成员失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleRoleChange = async (u: UserInfo, nextRole: string) => {
    try {
      await api.updateUser(u.id, { role: nextRole });
      await loadSettingsOnly();
      onSettingsUpdated();
      notify('success', `已更新 ${u.display_name} 的角色为 ${nextRole}`);
    } catch (err) {
      notify('error', '更新角色失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteUser = async (u: UserInfo) => {
    const ok = await confirm({
      title: '确认移除团队成员？',
      description: `将移除账号「${u.display_name} (${u.username})」，请确认该成员不再需要登录本系统。`,
      confirmText: '确认移除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteUser(u.id);
      await loadSettingsOnly();
      onSettingsUpdated();
      notify('success', '成员已移除', u.display_name);
    } catch (err) {
      notify('error', '移除成员失败', err instanceof Error ? err.message : undefined);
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
                unitLabel="条日志"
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
        <h1 className="text-xl font-bold text-slate-900">系统治理、外部模型网关与权限设置</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          配置 OpenAI 兼容外部大模型与连通探针、管理自动清理策略与本地 OCR 状态、维护自定义脱敏词库及团队 RBAC 角色。
        </p>
      </div>

      {/* Local Engine & Auto-Purge Status Strip */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
          <div className="w-9 h-9 rounded-lg bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600 shrink-0">
            <Cpu className="w-4 h-4" />
          </div>
          <div className="text-xs space-y-1">
            <div className="font-semibold text-slate-900">本地文档解析与扫描件 OCR 引擎</div>
            <div className="text-slate-600">
              {settingsData?.ocr_capabilities?.engine_label || '检测中...'}
            </div>
            <div className="text-[11px] text-slate-400">
              全格式支持：.docx / .pptx（含表格与备注）/ .pdf / .txt / .md
            </div>
          </div>
        </div>

        <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
          <div className="w-9 h-9 rounded-lg bg-emerald-50 border border-emerald-200 flex items-center justify-center text-emerald-600 shrink-0">
            <Activity className="w-4 h-4" />
          </div>
          <div className="text-xs space-y-1">
            <div className="font-semibold text-slate-900 flex items-center gap-2">
              <span>敏感原件与映射库定时自动销毁</span>
              <span
                className={`px-1.5 py-0.5 rounded text-[10px] ${
                  form.auto_purge_enabled
                    ? 'bg-emerald-100 text-emerald-800'
                    : 'bg-slate-200 text-slate-600'
                }`}
              >
                {form.auto_purge_enabled ? '已开启 (每6小时巡检)' : '已暂停'}
              </span>
            </div>
            <div className="text-slate-600">{settingsData?.last_purge_summary || '尚未执行定时清理'}</div>
            {settingsData?.last_purge_at && (
              <div className="text-[11px] text-slate-400">
                上次执行：{new Date(settingsData.last_purge_at).toLocaleString('zh-CN')}
              </div>
            )}
          </div>
        </div>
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
                  notify('info', `已套用预设：${p.name}`, '填入 API Key 后点击「测试连通性」或「保存并热生效」');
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
            <label className="block text-slate-600 mb-1">轻量提取模型（AI 提炼制度规则草稿）</label>
            <input
              value={form.llm_fast_model}
              onChange={(e) => setForm({ ...form, llm_fast_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
            />
          </div>
          <div className="flex items-end gap-4">
            <div className="flex-1">
              <label className="block text-slate-600 mb-1">敏感原件保留周期（天）</label>
              <input
                type="number"
                min={1}
                max={90}
                value={form.file_retention_days}
                onChange={(e) => setForm({ ...form, file_retention_days: Number(e.target.value) })}
                className="w-full rounded-lg border border-slate-300 px-3 py-2"
              />
            </div>
            <label className="inline-flex items-center gap-2 pb-2 text-xs text-slate-700 cursor-pointer shrink-0">
              <input
                type="checkbox"
                checked={form.auto_purge_enabled}
                onChange={(e) => setForm({ ...form, auto_purge_enabled: e.target.checked })}
                className="rounded border-slate-300 text-blue-600"
              />
              启用定时自动销毁
            </label>
          </div>
        </div>

        {connResult && (
          <div
            className={`p-3 rounded-lg border text-xs flex items-center justify-between gap-2 ${
              connResult.ok
                ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                : 'bg-rose-50 border-rose-200 text-rose-800'
            }`}
          >
            <div className="flex items-center gap-2">
              {connResult.ok ? (
                <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
              ) : (
                <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0" />
              )}
              <span>
                {connResult.ok
                  ? `连通成功 · 模型 ${connResult.model} · 延迟 ${connResult.latency_ms}ms · 响应「${connResult.reply_preview}」`
                  : `连通失败：${connResult.error}`}
              </span>
            </div>
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
          <button
            onClick={handlePurgeExpired}
            className="text-xs text-slate-600 hover:text-rose-700 underline"
          >
            立即执行过期文件与映射表销毁
          </button>
          <div className="flex items-center gap-2">
            <button
              disabled={testingConn}
              onClick={handleTestConnection}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 text-slate-700 text-xs font-medium"
            >
              {testingConn ? <Loader2 className="w-3.5 h-3.5 animate-spin" /> : <Activity className="w-3.5 h-3.5" />}
              测试 API 连通性
            </button>
            <button
              onClick={handleSaveSettings}
              className="px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
            >
              保存并热生效
            </button>
          </div>
        </div>
      </div>

      {/* RBAC Team Member Management */}
      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Users className="w-4 h-4 text-blue-600" />
            <div>
              <h2 className="text-sm font-bold text-slate-900">团队成员与 RBAC 权限管理</h2>
              <p className="text-[11px] text-slate-500">
                ADMIN：全权管理成员/模型/审计 · LEGAL：维护知识库规则与全局审查 · BUSINESS：仅上传与查看本人审查记录
              </p>
            </div>
          </div>
          {isAdmin ? (
            <button
              onClick={() => setShowAddUser(true)}
              className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
            >
              <UserPlus className="w-3.5 h-3.5" />
              新增成员
            </button>
          ) : (
            <span className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 px-2.5 py-1 rounded-full">
              仅 ADMIN 角色可增删改成员（可在左下角切换至系统管理员）
            </span>
          )}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-left border-collapse text-xs">
            <thead>
              <tr className="bg-slate-50 border-b border-slate-200 text-slate-500">
                <th className="py-2.5 px-5 font-medium">成员姓名</th>
                <th className="py-2.5 px-4 font-medium">登录账号</th>
                <th className="py-2.5 px-4 font-medium">所属部门</th>
                <th className="py-2.5 px-4 font-medium">RBAC 角色</th>
                {isAdmin && <th className="py-2.5 px-5 font-medium text-right">操作</th>}
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {users.map((u) => {
                const rb = ROLE_BADGE[u.role] || ROLE_BADGE.BUSINESS;
                return (
                  <tr key={u.id} className="hover:bg-slate-50/70">
                    <td className="py-3 px-5 font-semibold text-slate-900">{u.display_name}</td>
                    <td className="py-3 px-4 font-mono text-slate-600">{u.username}</td>
                    <td className="py-3 px-4 text-slate-600">{u.department}</td>
                    <td className="py-3 px-4">
                      {isAdmin && u.username !== 'admin' ? (
                        <select
                          value={u.role}
                          onChange={(e) => handleRoleChange(u, e.target.value)}
                          className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs"
                        >
                          <option value="ADMIN">系统管理员 (ADMIN)</option>
                          <option value="LEGAL">法务审核员 (LEGAL)</option>
                          <option value="BUSINESS">业务经办人 (BUSINESS)</option>
                        </select>
                      ) : (
                        <span className={`px-2 py-0.5 rounded-full border text-[11px] font-medium ${rb.cls}`}>
                          {rb.label}
                        </span>
                      )}
                    </td>
                    {isAdmin && (
                      <td className="py-3 px-5 text-right">
                        {u.username !== 'admin' && u.username !== 'legal' ? (
                          <button
                            onClick={() => handleDeleteUser(u)}
                            className="text-slate-400 hover:text-rose-600 p-1"
                            title="移除成员"
                          >
                            <Trash2 className="w-3.5 h-3.5" />
                          </button>
                        ) : (
                          <span className="text-[11px] text-slate-400">内置核心账号</span>
                        )}
                      </td>
                    )}
                  </tr>
                );
              })}
            </tbody>
          </table>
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
          unitLabel="个词条"
          pageSizeOptions={[10, 15, 30, 50]}
          onPageChange={setTermPage}
          onPageSizeChange={(sz) => {
            setTermPageSize(sz);
            setTermPage(1);
          }}
        />
      </div>

      {/* Add Team User Modal */}
      {showAddUser && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">新增团队成员账号</h3>
            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">登录账号（英文/数字）</label>
                <input
                  value={userForm.username}
                  onChange={(e) => setUserForm({ ...userForm, username: e.target.value })}
                  placeholder="例如：zhangsan"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">成员姓名与头衔</label>
                <input
                  value={userForm.display_name}
                  onChange={(e) => setUserForm({ ...userForm, display_name: e.target.value })}
                  placeholder="例如：张三（法务专员）"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 mb-1">RBAC 角色</label>
                  <select
                    value={userForm.role}
                    onChange={(e) => setUserForm({ ...userForm, role: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-2.5 py-2"
                  >
                    <option value="BUSINESS">业务经办人 (BUSINESS)</option>
                    <option value="LEGAL">法务审核员 (LEGAL)</option>
                    <option value="ADMIN">系统管理员 (ADMIN)</option>
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">所属部门</label>
                  <input
                    value={userForm.department}
                    onChange={(e) => setUserForm({ ...userForm, department: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowAddUser(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleCreateUser}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                创建成员
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
