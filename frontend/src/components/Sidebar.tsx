import {
  BookOpenCheck,
  Cpu,
  FileSearch,
  HardDrive,
  KeyRound,
  Lock,
  LogOut,
  ShieldCheck,
  SlidersHorizontal,
  Users,
} from 'lucide-react';
import type { UserInfo } from '../types';
import { BrandLogo } from './BrandLogo';

export type NavKey =
  | 'workbench'
  | 'kb'
  | 'sensitive-dict'
  | 'audit-logs'
  | 'rbac'
  | 'model-gateway'
  | 'system-security';

interface SidebarProps {
  activeNav: NavKey;
  onSelectNav: (nav: NavKey) => void;
  currentUser: UserInfo;
  onOpenChangePassword: () => void;
  onLogout: () => void;
  llmMode: 'LIVE' | 'DEMO';
}

interface NavItemDef {
  key: NavKey;
  label: string;
  desc: string;
  icon: typeof FileSearch;
  anyPerms?: string[]; // Omit -> visible to all authenticated users
}

export function Sidebar({
  activeNav,
  onSelectNav,
  currentUser,
  onOpenChangePassword,
  onLogout,
  llmMode,
}: SidebarProps) {
  const isAdmin = currentUser.role === 'ADMIN';
  const permSet = new Set(currentUser.permissions || []);
  const hasAny = (list?: string[]) => {
    if (!list || list.length === 0) return true;
    if (isAdmin) return true;
    return list.some((p) => permSet.has(p));
  };

  const canWriteKB = isAdmin || permSet.has('kb:write');

  const sections: Array<{ title: string; items: NavItemDef[] }> = [
    {
      title: '合规业务',
      items: [
        {
          key: 'workbench',
          label: '审查工作台',
          desc: '上传解析与任务队列',
          icon: FileSearch,
        },
        {
          key: 'kb',
          label: '合规知识库',
          desc: canWriteKB ? 'Checklist 清单与向量库' : '只读浏览规则与制度',
          icon: BookOpenCheck,
        },
      ],
    },
    {
      title: '安全与审计',
      items: [
        {
          key: 'sensitive-dict',
          label: '脱敏敏感词库',
          desc: '自定义敏感词与白名单',
          icon: SlidersHorizontal,
          anyPerms: ['sensitive_terms:read', 'sensitive_terms:write'],
        },
        {
          key: 'audit-logs',
          label: '安全与出境审计',
          desc: '出境脱敏与权限日志',
          icon: Lock,
          anyPerms: ['audit_logs:read', 'security_logs:read'],
        },
      ],
    },
    {
      title: '系统与权限',
      items: [
        {
          key: 'rbac',
          label: '组织与权限中心',
          desc: '成员 · 角色矩阵 · 部门',
          icon: Users,
          anyPerms: ['users:read', 'roles:read', 'departments:read'],
        },
        {
          key: 'model-gateway',
          label: '模型与向量网关',
          desc: '大模型 API 与 Embedding',
          icon: Cpu,
          anyPerms: ['settings:read', 'settings:write'],
        },
        {
          key: 'system-security',
          label: '存储与引擎治理',
          desc: 'OCR 状态与自动销毁',
          icon: HardDrive,
          anyPerms: ['settings:read', 'purge:execute'],
        },
      ],
    },
  ];

  const visibleSections = sections
    .map((sec) => ({
      ...sec,
      items: sec.items.filter((item) => hasAny(item.anyPerms)),
    }))
    .filter((sec) => sec.items.length > 0);

  const initials = (currentUser.display_name || currentUser.username).slice(0, 1).toUpperCase();
  const roleBadgeCls =
    currentUser.role === 'ADMIN'
      ? 'bg-purple-500/20 text-purple-200 border-purple-400/30'
      : currentUser.role === 'LEGAL'
      ? 'bg-blue-500/20 text-blue-200 border-blue-400/30'
      : 'bg-slate-700 text-slate-200 border-slate-600';

  return (
    <aside className="w-64 shrink-0 bg-slate-900 text-slate-200 flex flex-col border-r border-slate-800 select-none">
      {/* Brand Header */}
      <div className="px-5 py-4 border-b border-slate-800 flex items-center gap-3 shrink-0">
        <BrandLogo className="w-9 h-9 shrink-0 drop-shadow-sm" />
        <div>
          <div className="font-semibold text-white tracking-tight text-[15px]">法智合规 LegalGuard</div>
          <div className="text-[11px] text-slate-400">本地脱敏 · 双引擎合规审查</div>
        </div>
      </div>

      {/* Categorized Permission-Driven Navigation */}
      <nav className="flex-1 overflow-y-auto px-3 py-3 space-y-4">
        {visibleSections.map((sec) => (
          <div key={sec.title} className="space-y-1">
            <div className="px-3 text-[10px] font-semibold uppercase tracking-wider text-slate-500">
              {sec.title}
            </div>
            {sec.items.map((item) => {
              const Icon = item.icon;
              const active = activeNav === item.key;
              return (
                <button
                  key={item.key}
                  onClick={() => onSelectNav(item.key)}
                  className={`w-full flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors ${
                    active
                      ? 'bg-blue-600 text-white shadow-sm'
                      : 'text-slate-300 hover:bg-slate-800/80 hover:text-white'
                  }`}
                >
                  <Icon className={`w-4 h-4 shrink-0 ${active ? 'text-white' : 'text-slate-400'}`} />
                  <div className="min-w-0">
                    <div className="text-[13px] font-medium leading-tight">{item.label}</div>
                    <div
                      className={`text-[10px] truncate mt-0.5 ${
                        active ? 'text-blue-100' : 'text-slate-500'
                      }`}
                    >
                      {item.desc}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        ))}
      </nav>

      {/* Engine Status Pill */}
      <div className="mx-3 mb-2.5 px-3 py-2 rounded-lg bg-slate-800/70 border border-slate-700/70 text-xs shrink-0">
        <div className="flex items-center justify-between">
          <span className="text-slate-400 text-[11px]">推理引擎</span>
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
      </div>

      {/* Authenticated User Profile & Session Controls */}
      <div className="p-3 border-t border-slate-800 bg-slate-950/50 space-y-2.5 shrink-0">
        <div className="flex items-center gap-2.5 px-1">
          <div className="w-8 h-8 rounded-lg bg-blue-600/25 border border-blue-400/30 text-blue-200 flex items-center justify-center text-xs font-bold shrink-0">
            {initials}
          </div>
          <div className="min-w-0 flex-1">
            <div className="text-xs font-semibold text-white truncate">{currentUser.display_name}</div>
            <div className="flex items-center gap-1.5 mt-0.5">
              <span className={`px-1.5 py-0.2 rounded border text-[10px] font-medium shrink-0 ${roleBadgeCls}`}>
                {currentUser.role_name || currentUser.role}
              </span>
              <span className="text-[10px] text-slate-500 truncate">{currentUser.department}</span>
            </div>
          </div>
        </div>

        <div className="grid grid-cols-2 gap-1.5">
          <button
            onClick={onOpenChangePassword}
            className="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-md bg-slate-800 hover:bg-slate-700 text-slate-200 text-[11px] font-medium transition-colors"
          >
            <KeyRound className="w-3 h-3" />
            修改密码
          </button>
          <button
            onClick={onLogout}
            className="inline-flex items-center justify-center gap-1 py-1.5 px-2 rounded-md bg-slate-800 hover:bg-rose-600/80 text-slate-200 hover:text-white text-[11px] font-medium transition-colors"
          >
            <LogOut className="w-3 h-3" />
            退出登录
          </button>
        </div>

        <div className="flex items-center gap-1 text-[10px] text-slate-500 px-1">
          <ShieldCheck className="w-3 h-3 text-emerald-500 shrink-0" />
          <span className="truncate">动态 RBAC 权限隔离已启用</span>
        </div>
      </div>
    </aside>
  );
}
