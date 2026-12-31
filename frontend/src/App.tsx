import { useCallback, useEffect, useState } from 'react';
import { KeyRound, Loader2, ShieldAlert } from 'lucide-react';
import { api, setAuthToken, setUnauthorizedHandler } from './api/client';
import { FeedbackProvider, useFeedback } from './components/FeedbackProvider';
import { Sidebar, type NavKey } from './components/Sidebar';
import { AuditLogsPage } from './pages/AuditLogsPage';
import { DesensitizationPage } from './pages/DesensitizationPage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { LoginPage } from './pages/LoginPage';
import { ModelGatewayPage } from './pages/ModelGatewayPage';
import { RbacManagementPage } from './pages/RbacManagementPage';
import { ReviewPage } from './pages/ReviewPage';
import { SensitiveDictPage } from './pages/SensitiveDictPage';
import { SystemSecurityPage } from './pages/SystemSecurityPage';
import { WorkbenchPage } from './pages/WorkbenchPage';
import type { DashboardData, DocTypeItem, RuleSet, UserInfo } from './types';

type ViewState =
  | { type: 'nav'; nav: NavKey }
  | { type: 'desensitization'; taskId: string }
  | { type: 'review'; taskId: string };

function AppContent() {
  const [authChecking, setAuthChecking] = useState(true);
  const [authUser, setAuthUser] = useState<UserInfo | null>(null);
  const [view, setView] = useState<ViewState>({ type: 'nav', nav: 'workbench' });
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [ruleSets, setRuleSets] = useState<RuleSet[]>([]);
  const [docTypes, setDocTypes] = useState<DocTypeItem[]>([]);

  // Change Password Modal state
  const [showPwdModal, setShowPwdModal] = useState(false);
  const [pwdForm, setPwdForm] = useState({ current: '', next: '', confirm: '' });
  const [pwdSaving, setPwdSaving] = useState(false);
  const [pwdError, setPwdError] = useState('');

  const { notify } = useFeedback();

  const handleSessionExpired = useCallback(() => {
    setAuthUser(null);
    setDashboard(null);
    setRuleSets([]);
    setView({ type: 'nav', nav: 'workbench' });
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      handleSessionExpired();
      notify('warning', '会话已失效，请重新登录');
    });
    return () => setUnauthorizedHandler(null);
  }, [handleSessionExpired, notify]);

  const loadGlobalData = useCallback(async () => {
    try {
      const [dash, sets, dTypes] = await Promise.all([
        api.getDashboard(),
        api.listRuleSets(),
        api.listDocTypes(),
      ]);
      setDashboard(dash);
      setRuleSets(sets);
      setDocTypes(dTypes);
      setAuthUser(dash.user);
    } catch (err) {
      console.error('Failed to load workspace data:', err);
    }
  }, []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const me = await api.getMe();
        if (!active) return;
        setAuthUser(me);
        if (me.must_change_password) {
          setShowPwdModal(true);
        }
        await loadGlobalData();
      } catch {
        if (!active) return;
        setAuthToken(null);
        setAuthUser(null);
      } finally {
        if (active) setAuthChecking(false);
      }
    })();
    return () => {
      active = false;
    };
  }, [loadGlobalData]);

  const handleLoginSuccess = async (user: UserInfo) => {
    setAuthUser(user);
    setView({ type: 'nav', nav: 'workbench' });
    if (user.must_change_password) {
      setShowPwdModal(true);
    }
    notify('success', `欢迎回来，${user.display_name}`, `当前角色：${user.role_name || user.role}`);
    await loadGlobalData();
  };

  const handleLogout = async () => {
    await api.logout();
    handleSessionExpired();
    notify('info', '已安全退出登录', '当前会话令牌已立即吊销');
  };

  const handleSubmitPasswordChange = async () => {
    setPwdError('');
    if (!pwdForm.current || !pwdForm.next) {
      setPwdError('请填写原密码与新密码');
      return;
    }
    if (pwdForm.next !== pwdForm.confirm) {
      setPwdError('两次输入的新密码不一致');
      return;
    }
    setPwdSaving(true);
    try {
      const res = await api.changePassword(pwdForm.current, pwdForm.next);
      setAuthUser(res.user);
      setPwdForm({ current: '', next: '', confirm: '' });
      setShowPwdModal(false);
      notify('success', '密码修改成功', '历史其他设备的会话令牌已自动失效');
    } catch (err) {
      setPwdError(err instanceof Error ? err.message : '修改密码失败');
    } finally {
      setPwdSaving(false);
    }
  };

  if (authChecking) {
    return (
      <div className="h-screen w-screen bg-slate-950 flex flex-col items-center justify-center text-slate-300 gap-3">
        <Loader2 className="w-6 h-6 animate-spin text-blue-500" />
        <span className="text-xs">正在校验安全会话...</span>
      </div>
    );
  }

  if (!authUser) {
    return <LoginPage onLoginSuccess={handleLoginSuccess} />;
  }

  const activeNav: NavKey = view.type === 'nav' ? view.nav : 'workbench';
  const mustChangePwd = Boolean(authUser.must_change_password);

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-slate-50 text-slate-900">
      <Sidebar
        activeNav={activeNav}
        onSelectNav={(nav) => setView({ type: 'nav', nav })}
        currentUser={authUser}
        onOpenChangePassword={() => {
          setPwdError('');
          setPwdForm({ current: '', next: '', confirm: '' });
          setShowPwdModal(true);
        }}
        onLogout={handleLogout}
        llmMode={dashboard?.llm_mode || 'DEMO'}
      />

      <main className="flex-1 min-w-0 h-full overflow-y-auto">
        {view.type === 'nav' && view.nav === 'workbench' && (
          <WorkbenchPage
            dashboard={dashboard}
            ruleSets={ruleSets}
            docTypes={docTypes}
            onRefresh={loadGlobalData}
            onOpenDesensitization={(taskId) => setView({ type: 'desensitization', taskId })}
            onOpenReview={(taskId) => setView({ type: 'review', taskId })}
          />
        )}

        {view.type === 'nav' && view.nav === 'kb' && (
          <KnowledgeBasePage
            ruleSets={ruleSets}
            docTypes={docTypes}
            currentUser={authUser}
            onRuleSetsChanged={loadGlobalData}
          />
        )}

        {view.type === 'nav' && view.nav === 'sensitive-dict' && (
          <SensitiveDictPage currentUser={authUser} />
        )}

        {view.type === 'nav' && view.nav === 'audit-logs' && (
          <AuditLogsPage currentUser={authUser} />
        )}

        {view.type === 'nav' && view.nav === 'rbac' && (
          <RbacManagementPage
            currentUser={authUser}
            onUserProfileMaybeChanged={loadGlobalData}
          />
        )}

        {view.type === 'nav' && view.nav === 'model-gateway' && (
          <ModelGatewayPage
            currentUser={authUser}
            onSettingsUpdated={loadGlobalData}
          />
        )}

        {view.type === 'nav' && view.nav === 'system-security' && (
          <SystemSecurityPage
            currentUser={authUser}
            onSettingsUpdated={loadGlobalData}
          />
        )}

        {view.type === 'desensitization' && (
          <DesensitizationPage
            taskId={view.taskId}
            onBack={() => {
              loadGlobalData();
              setView({ type: 'nav', nav: 'workbench' });
            }}
            onAuditCompleted={(taskId) => {
              loadGlobalData();
              setView({ type: 'review', taskId });
            }}
          />
        )}

        {view.type === 'review' && (
          <ReviewPage
            taskId={view.taskId}
            ruleSets={ruleSets}
            docTypes={docTypes}
            onBack={() => {
              loadGlobalData();
              setView({ type: 'nav', nav: 'workbench' });
            }}
            onReAuditStarted={(tid) => {
              loadGlobalData();
              setView({ type: 'desensitization', taskId: tid });
            }}
          />
        )}
      </main>

      {/* Change Password Modal */}
      {(showPwdModal || mustChangePwd) && (
        <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-2xl max-w-md w-full p-5 space-y-4">
            <div className="flex items-start gap-3">
              <div className="w-9 h-9 rounded-lg bg-blue-50 border border-blue-200 flex items-center justify-center text-blue-600 shrink-0">
                <KeyRound className="w-4 h-4" />
              </div>
              <div>
                <h3 className="text-base font-bold text-slate-900">
                  {mustChangePwd ? '首次登录请修改初始密码' : '修改当前账号登录密码'}
                </h3>
                <p className="text-xs text-slate-500 mt-0.5">
                  密码至少 8 位且须同时包含字母和数字；修改后其他设备的登录会话将立即失效。
                </p>
              </div>
            </div>

            {pwdError && (
              <div className="p-2.5 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-center gap-1.5">
                <ShieldAlert className="w-4 h-4 shrink-0" />
                <span>{pwdError}</span>
              </div>
            )}

            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">当前原密码</label>
                <input
                  type="password"
                  value={pwdForm.current}
                  onChange={(e) => setPwdForm({ ...pwdForm, current: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">新密码（≥8位，含字母和数字）</label>
                <input
                  type="password"
                  value={pwdForm.next}
                  onChange={(e) => setPwdForm({ ...pwdForm, next: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div>
                <label className="block text-slate-600 mb-1">确认新密码</label>
                <input
                  type="password"
                  value={pwdForm.confirm}
                  onChange={(e) => setPwdForm({ ...pwdForm, confirm: e.target.value })}
                  onKeyDown={(e) => e.key === 'Enter' && handleSubmitPasswordChange()}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
            </div>

            <div className="flex justify-end gap-2 pt-1">
              {!mustChangePwd && (
                <button
                  disabled={pwdSaving}
                  onClick={() => setShowPwdModal(false)}
                  className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
                >
                  取消
                </button>
              )}
              <button
                disabled={pwdSaving}
                onClick={handleSubmitPasswordChange}
                className="inline-flex items-center gap-1.5 px-4 py-1.5 rounded-lg text-xs font-semibold bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white"
              >
                {pwdSaving && <Loader2 className="w-3.5 h-3.5 animate-spin" />}
                确认修改密码
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}

export default function App() {
  return (
    <FeedbackProvider>
      <AppContent />
    </FeedbackProvider>
  );
}
