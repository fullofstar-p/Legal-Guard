import {
  BookOpenCheck,
  FileSearch,
  Lock,
  Settings,
  ShieldCheck,
  UserCheck,
} from 'lucide-react';
import type { UserInfo } from '../types';

export type NavKey = 'workbench' | 'kb' | 'audit-logs' | 'settings';

interface SidebarProps {
  activeNav: NavKey;
  onSelectNav: (nav: NavKey) => void;
  users: UserInfo[];
  currentUser: UserInfo | null;
  onSwitchUser: (username: string) => void;
  llmMode: 'LIVE' | 'DEMO';
}

const ROLE_LABELS: Record<string, string> = {
  ADMIN: '系统管理员',
  LEGAL: '法务审核员',
  BUSINESS: '业务经办人',
};

export function Sidebar({
  activeNav,
  onSelectNav,
  users,
  currentUser,
  onSwitchUser,
  llmMode,
}: SidebarProps) {
  const navItems: Array<{ key: NavKey; label: string; icon: typeof FileSearch; desc: string }> = [
    { key: 'workbench', label: '审查工作台', icon: FileSearch, desc: '上传解析与任务队列' },
    { key: 'kb', label: '合规知识库', icon: BookOpenCheck, desc: 'Checklist 清单与向量库' },
    { key: 'audit-logs', label: '出境审计日志', icon: Lock, desc: '脱敏出境文本留痕' },
    { key: 'settings', label: '系统与模型设置', icon: Settings, desc: '大模型网关与敏感词库' },
  ];

  return (
    <aside className="w-64 shrink-0 bg-slate-900 text-slate-200 flex flex-col border-r border-slate-800 select-none">
      {/* Brand Header */}
      <div className="px-5 py-5 border-b border-slate-800 flex items-center gap-3">
        <div className="w-9 h-9 rounded-lg bg-blue-600/20 border border-blue-500/40 flex items-center justify-center text-blue-400">
          <ShieldCheck className="w-5 h-5" />
        </div>
        <div>
          <div className="font-semibold text-white tracking-tight text-[15px]">法智合规 LegalGuard</div>
          <div className="text-[11px] text-slate-400">本地脱敏 · 双引擎合规审查</div>
        </div>
      </div>

      {/* Navigation */}
      <nav className="flex-1 px-3 py-4 space-y-1">
        {navItems.map((item) => {
          const Icon = item.icon;
          const active = activeNav === item.key;
          return (
            <button
              key={item.key}
              onClick={() => onSelectNav(item.key)}
              className={`w-full flex items-center gap-3 px-3 py-2.5 rounded-lg text-left transition-colors ${
                active
                  ? 'bg-blue-600 text-white shadow-sm'
                  : 'text-slate-300 hover:bg-slate-800/80 hover:text-white'
              }`}
            >
              <Icon className={`w-4 h-4 shrink-0 ${active ? 'text-white' : 'text-slate-400'}`} />
              <div className="min-w-0">
                <div className="text-sm font-medium leading-tight">{item.label}</div>
                <div className={`text-[11px] truncate mt-0.5 ${active ? 'text-blue-100' : 'text-slate-500'}`}>
                  {item.desc}
                </div>
              </div>
            </button>
          );
        })}
      </nav>

      {/* Engine Status Pill */}
      <div className="mx-3 mb-3 px-3 py-2.5 rounded-lg bg-slate-800/70 border border-slate-700/70 text-xs">
        <div className="flex items-center justify-between mb-1">
          <span className="text-slate-400">当前推理引擎</span>
          <span
            className={`px-1.5 py-0.5 rounded text-[10px] font-medium ${
              llmMode === 'LIVE'
                ? 'bg-emerald-500/20 text-emerald-300 border border-emerald-500/30'
                : 'bg-amber-500/20 text-amber-300 border border-amber-500/30'
            }`}
          >
            {llmMode === 'LIVE' ? '外部 API 已接通' : '本地演示模式'}
          </span>
        </div>
        <p className="text-[11px] text-slate-400 leading-relaxed">
          {llmMode === 'LIVE'
            ? '仅发送人工确认放行后的脱敏文本至外部模型网关。'
            : '未配置外部 API Key，使用本地确定性双引擎演示。'}
        </p>
      </div>

      {/* RBAC Role Switcher */}
      <div className="p-3 border-t border-slate-800 bg-slate-950/40">
        <div className="flex items-center gap-2 text-[11px] text-slate-400 mb-1.5 px-1">
          <UserCheck className="w-3.5 h-3.5 text-blue-400" />
          <span>当前身份（RBAC 切换演示）</span>
        </div>
        <select
          value={currentUser?.username || 'legal'}
          onChange={(e) => onSwitchUser(e.target.value)}
          className="w-full bg-slate-800 border border-slate-700 text-slate-100 text-xs rounded-md px-2.5 py-2 focus:outline-none focus:ring-1 focus:ring-blue-500"
        >
          {users.map((u) => (
            <option key={u.id} value={u.username}>
              {u.display_name} · {ROLE_LABELS[u.role] || u.role}
            </option>
          ))}
        </select>
      </div>
    </aside>
  );
}
