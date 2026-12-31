import { useCallback, useEffect, useState } from 'react';
import { Calendar, Download, Lock, Search, ShieldAlert, X } from 'lucide-react';
import { api, downloadAuthedFile } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { Pagination } from '../components/Pagination';
import type { OutboundLogItem, SecurityAuditLogItem, UserInfo } from '../types';

interface AuditLogsPageProps {
  currentUser: UserInfo;
}

export function AuditLogsPage({ currentUser }: AuditLogsPageProps) {
  const { notify } = useFeedback();
  const canReadOutbound =
    currentUser.role === 'ADMIN' || Boolean(currentUser.permissions?.includes('audit_logs:read'));
  const canReadSecurity =
    currentUser.role === 'ADMIN' ||
    Boolean(currentUser.permissions?.includes('security_logs:read'));

  const [auditTab, setAuditTab] = useState<'outbound' | 'security'>(
    canReadOutbound ? 'outbound' : 'security'
  );

  // Outbound logs
  const [logs, setLogs] = useState<OutboundLogItem[]>([]);
  const [logPage, setLogPage] = useState(1);
  const [logPageSize, setLogPageSize] = useState(10);
  const [logTotal, setLogTotal] = useState(0);
  const [logTotalPages, setLogTotalPages] = useState(1);
  const [logKeyword, setLogKeyword] = useState('');
  const [logsError, setLogsError] = useState('');

  // Shared date range filter
  const [startDate, setStartDate] = useState('');
  const [endDate, setEndDate] = useState('');
  const [exportingCsv, setExportingCsv] = useState(false);

  // Security logs
  const [secLogs, setSecLogs] = useState<SecurityAuditLogItem[]>([]);
  const [secPage, setSecPage] = useState(1);
  const [secPageSize, setSecPageSize] = useState(15);
  const [secTotal, setSecTotal] = useState(0);
  const [secTotalPages, setSecTotalPages] = useState(1);
  const [secKeyword, setSecKeyword] = useState('');

  const loadLogs = useCallback(async () => {
    if (!canReadOutbound) return;
    setLogsError('');
    try {
      const res = await api.listOutboundLogs({
        page: logPage,
        page_size: logPageSize,
        keyword: logKeyword.trim() || undefined,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
      });
      setLogs(res.items);
      setLogTotal(res.total);
      setLogTotalPages(res.total_pages);
      if (res.page !== logPage) setLogPage(res.page);
    } catch (err) {
      setLogsError(err instanceof Error ? err.message : '加载出境审计日志失败');
    }
  }, [canReadOutbound, logPage, logPageSize, logKeyword, startDate, endDate]);

  const loadSecurityLogs = useCallback(async () => {
    if (!canReadSecurity) return;
    try {
      const res = await api.listSecurityLogs({
        page: secPage,
        page_size: secPageSize,
        keyword: secKeyword.trim() || undefined,
        start_date: startDate || undefined,
        end_date: endDate || undefined,
      });
      setSecLogs(res.items);
      setSecTotal(res.total);
      setSecTotalPages(res.total_pages);
      if (res.page !== secPage) setSecPage(res.page);
    } catch (err) {
      notify('error', '加载安全审计日志失败', err instanceof Error ? err.message : undefined);
    }
  }, [canReadSecurity, secPage, secPageSize, secKeyword, startDate, endDate, notify]);

  const handleExportCsv = async () => {
    setExportingCsv(true);
    try {
      const sp = new URLSearchParams();
      const kw = auditTab === 'outbound' ? logKeyword.trim() : secKeyword.trim();
      if (kw) sp.set('keyword', kw);
      if (startDate) sp.set('start_date', startDate);
      if (endDate) sp.set('end_date', endDate);
      const qs = sp.toString() ? `?${sp.toString()}` : '';
      const path =
        auditTab === 'outbound'
          ? `/api/governance/outbound-logs/export-csv${qs}`
          : `/api/governance/security-logs/export-csv${qs}`;
      const fallback =
        auditTab === 'outbound' ? '出境脱敏审计日志.csv' : '安全与权限审计日志.csv';
      await downloadAuthedFile(path, fallback);
      notify('success', '审计日志 CSV 已导出', '已按当前筛选条件与日期范围生成');
    } catch (err) {
      notify('error', '导出审计日志失败', err instanceof Error ? err.message : undefined);
    } finally {
      setExportingCsv(false);
    }
  };

  useEffect(() => {
    if (auditTab === 'outbound' && canReadOutbound) loadLogs();
  }, [auditTab, canReadOutbound, loadLogs]);

  useEffect(() => {
    if (auditTab === 'security' && canReadSecurity) loadSecurityLogs();
  }, [auditTab, canReadSecurity, loadSecurityLogs]);

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-bold text-slate-900">安全与出境审计日志</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            {auditTab === 'outbound'
              ? '完整留存每次调用外部大模型 API 时实际发送的脱敏文本快照、模型版本与 Token 消耗，满足信息安全内审抽查要求。'
              : '完整追踪登录认证、密码失败/锁定、密码修改、成员/角色/部门权限变更与系统配置修改事件。'}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2.5">
          {canReadOutbound && canReadSecurity && (
            <div className="flex bg-slate-200/70 p-1 rounded-lg text-xs font-medium">
              <button
                onClick={() => setAuditTab('outbound')}
                className={`px-3 py-1.5 rounded-md transition-colors ${
                  auditTab === 'outbound'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                出境脱敏日志
              </button>
              <button
                onClick={() => setAuditTab('security')}
                className={`px-3 py-1.5 rounded-md transition-colors ${
                  auditTab === 'security'
                    ? 'bg-white text-slate-900 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                安全与权限审计
              </button>
            </div>
          )}

          <div className="flex items-center gap-1.5 bg-white border border-slate-300 rounded-lg px-2.5 py-1.5 text-xs">
            <Calendar className="w-3.5 h-3.5 text-slate-400 shrink-0" />
            <input
              type="date"
              value={startDate}
              onChange={(e) => {
                setStartDate(e.target.value);
                setLogPage(1);
                setSecPage(1);
              }}
              title="开始日期"
              className="text-xs text-slate-700 focus:outline-none"
            />
            <span className="text-slate-400">至</span>
            <input
              type="date"
              value={endDate}
              onChange={(e) => {
                setEndDate(e.target.value);
                setLogPage(1);
                setSecPage(1);
              }}
              title="结束日期"
              className="text-xs text-slate-700 focus:outline-none"
            />
            {(startDate || endDate) && (
              <button
                type="button"
                onClick={() => {
                  setStartDate('');
                  setEndDate('');
                  setLogPage(1);
                  setSecPage(1);
                }}
                title="清空日期筛选"
                className="text-slate-400 hover:text-slate-700"
              >
                <X className="w-3.5 h-3.5" />
              </button>
            )}
          </div>

          <div className="relative">
            <Search className="w-3.5 h-3.5 text-slate-400 absolute left-2.5 top-1/2 -translate-y-1/2" />
            {auditTab === 'outbound' ? (
              <input
                value={logKeyword}
                onChange={(e) => {
                  setLogKeyword(e.target.value);
                  setLogPage(1);
                }}
                placeholder="搜索模型名、阶段或脱敏内容..."
                className="pl-8 pr-3 py-2 rounded-lg border border-slate-300 bg-white text-xs w-56 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            ) : (
              <input
                value={secKeyword}
                onChange={(e) => {
                  setSecKeyword(e.target.value);
                  setSecPage(1);
                }}
                placeholder="搜索账号、动作或详情..."
                className="pl-8 pr-3 py-2 rounded-lg border border-slate-300 bg-white text-xs w-56 focus:outline-none focus:ring-2 focus:ring-blue-500"
              />
            )}
          </div>

          <button
            type="button"
            disabled={exportingCsv}
            onClick={handleExportCsv}
            className="inline-flex items-center gap-1.5 px-3 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 text-slate-700 text-xs font-medium"
          >
            <Download className="w-3.5 h-3.5" />
            导出 CSV
          </button>
        </div>
      </div>

      {auditTab === 'security' && canReadSecurity ? (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          {secLogs.length === 0 ? (
            <div className="p-12 text-center text-sm text-slate-400">暂无安全审计事件记录</div>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-left border-collapse text-xs">
                <thead>
                  <tr className="bg-slate-50 border-b border-slate-200 text-slate-500">
                    <th className="py-3 px-4 font-medium">时间</th>
                    <th className="py-3 px-4 font-medium">操作账号</th>
                    <th className="py-3 px-4 font-medium">动作类型</th>
                    <th className="py-3 px-4 font-medium">结果</th>
                    <th className="py-3 px-4 font-medium">目标对象</th>
                    <th className="py-3 px-4 font-medium">事件明细</th>
                    <th className="py-3 px-4 font-medium">来源 IP</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-100">
                  {secLogs.map((sl) => (
                    <tr key={sl.id} className="hover:bg-slate-50/70">
                      <td className="py-2.5 px-4 text-slate-500 whitespace-nowrap font-mono text-[11px]">
                        {sl.created_at ? new Date(sl.created_at).toLocaleString('zh-CN') : '—'}
                      </td>
                      <td className="py-2.5 px-4 font-mono font-semibold text-slate-800 whitespace-nowrap">
                        {sl.actor_username}
                        {sl.actor_role && (
                          <span className="ml-1.5 text-[10px] font-normal text-slate-500">
                            ({sl.actor_role})
                          </span>
                        )}
                      </td>
                      <td className="py-2.5 px-4 font-mono text-[11px] text-blue-700 whitespace-nowrap">
                        {sl.action}
                      </td>
                      <td className="py-2.5 px-4 whitespace-nowrap">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                            sl.success
                              ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                              : 'bg-rose-50 text-rose-700 border border-rose-200'
                          }`}
                        >
                          {sl.success ? '成功' : '拦截/失败'}
                        </span>
                      </td>
                      <td className="py-2.5 px-4 font-mono text-slate-600">{sl.target || '—'}</td>
                      <td className="py-2.5 px-4 text-slate-700 max-w-md">{sl.detail}</td>
                      <td className="py-2.5 px-4 font-mono text-slate-400 whitespace-nowrap">
                        {sl.ip_address || '—'}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          <Pagination
            page={secPage}
            pageSize={secPageSize}
            total={secTotal}
            totalPages={secTotalPages}
            unitLabel="条事件"
            pageSizeOptions={[10, 15, 30, 50]}
            onPageChange={setSecPage}
            onPageSizeChange={(sz) => {
              setSecPageSize(sz);
              setSecPage(1);
            }}
          />
        </div>
      ) : logsError ? (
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
