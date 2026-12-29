import { useCallback, useEffect, useState } from 'react';
import { api, setCurrentUsername } from './api/client';
import { FeedbackProvider, useFeedback } from './components/FeedbackProvider';
import { Sidebar, type NavKey } from './components/Sidebar';
import { DesensitizationPage } from './pages/DesensitizationPage';
import { GovernancePage } from './pages/GovernancePage';
import { KnowledgeBasePage } from './pages/KnowledgeBasePage';
import { ReviewPage } from './pages/ReviewPage';
import { WorkbenchPage } from './pages/WorkbenchPage';
import type { DashboardData, RuleSet, UserInfo } from './types';

type ViewState =
  | { type: 'nav'; nav: NavKey }
  | { type: 'desensitization'; taskId: string }
  | { type: 'review'; taskId: string };

function AppContent() {
  const [view, setView] = useState<ViewState>({ type: 'nav', nav: 'workbench' });
  const [users, setUsers] = useState<UserInfo[]>([]);
  const [dashboard, setDashboard] = useState<DashboardData | null>(null);
  const [ruleSets, setRuleSets] = useState<RuleSet[]>([]);
  const { notify } = useFeedback();

  const loadGlobalData = useCallback(async () => {
    try {
      const [uList, dash, sets] = await Promise.all([
        api.listUsers(),
        api.getDashboard(),
        api.listRuleSets(),
      ]);
      setUsers(uList);
      setDashboard(dash);
      setRuleSets(sets);
    } catch (err) {
      console.error('Failed to initialize LegalGuard:', err);
    }
  }, []);

  useEffect(() => {
    loadGlobalData();
  }, [loadGlobalData]);

  const handleSwitchUser = async (username: string) => {
    setCurrentUsername(username);
    await loadGlobalData();
    const target = users.find((u) => u.username === username);
    if (target) {
      notify('info', `已切换身份：${target.display_name}`, `当前权限角色：${target.role}`);
    }
  };

  const activeNav: NavKey = view.type === 'nav' ? view.nav : 'workbench';

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-slate-50 text-slate-900">
      <Sidebar
        activeNav={activeNav}
        onSelectNav={(nav) => setView({ type: 'nav', nav })}
        users={users}
        currentUser={dashboard?.user || null}
        onSwitchUser={handleSwitchUser}
        llmMode={dashboard?.llm_mode || 'DEMO'}
      />

      <main className="flex-1 min-w-0 h-full overflow-y-auto">
        {view.type === 'nav' && view.nav === 'workbench' && (
          <WorkbenchPage
            dashboard={dashboard}
            ruleSets={ruleSets}
            onRefresh={loadGlobalData}
            onOpenDesensitization={(taskId) => setView({ type: 'desensitization', taskId })}
            onOpenReview={(taskId) => setView({ type: 'review', taskId })}
          />
        )}

        {view.type === 'nav' && view.nav === 'kb' && (
          <KnowledgeBasePage
            ruleSets={ruleSets}
            currentUser={dashboard?.user || null}
            onRuleSetsChanged={loadGlobalData}
          />
        )}

        {view.type === 'nav' && (view.nav === 'audit-logs' || view.nav === 'settings') && (
          <GovernancePage
            mode={view.nav}
            currentUser={dashboard?.user || null}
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
