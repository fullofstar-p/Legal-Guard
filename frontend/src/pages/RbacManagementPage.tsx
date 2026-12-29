import { useCallback, useEffect, useState } from 'react';
import {
  Building2,
  Check,
  Edit3,
  KeyRound,
  Plus,
  Shield,
  Trash2,
  UserPlus,
  Users,
  X,
} from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import type { DepartmentItem, PermissionGroup, RoleItem, UserInfo } from '../types';

interface RbacManagementPageProps {
  currentUser: UserInfo;
  onUserProfileMaybeChanged: () => void;
}

const SCOPE_META: Record<string, { label: string; cls: string }> = {
  ALL: { label: '全公司数据', cls: 'bg-purple-50 text-purple-700 border-purple-200' },
  DEPARTMENT: { label: '本部门数据', cls: 'bg-blue-50 text-blue-700 border-blue-200' },
  OWN: { label: '仅本人数据', cls: 'bg-slate-100 text-slate-700 border-slate-200' },
};

export function RbacManagementPage({
  currentUser,
  onUserProfileMaybeChanged,
}: RbacManagementPageProps) {
  const { notify, confirm } = useFeedback();
  const perms = new Set(currentUser.permissions || []);
  const isAdmin = currentUser.role === 'ADMIN';
  const canReadUsers = isAdmin || perms.has('users:read');
  const canWriteUsers = isAdmin || perms.has('users:write');
  const canReadRoles = isAdmin || perms.has('roles:read');
  const canWriteRoles = isAdmin || perms.has('roles:write');
  const canReadDepts = isAdmin || perms.has('departments:read');
  const canWriteDepts = isAdmin || perms.has('departments:write');

  const defaultTab = canReadUsers ? 'users' : canReadRoles ? 'roles' : 'departments';
  const [tab, setTab] = useState<'users' | 'roles' | 'departments'>(defaultTab);

  // Data collections
  const [users, setUsers] = useState<UserInfo[]>([]);
  const [roles, setRoles] = useState<RoleItem[]>([]);
  const [departments, setDepartments] = useState<DepartmentItem[]>([]);
  const [permCatalog, setPermCatalog] = useState<PermissionGroup[]>([]);

  // User Modals
  const [showAddUser, setShowAddUser] = useState(false);
  const [userForm, setUserForm] = useState({
    username: '',
    display_name: '',
    role: 'BUSINESS',
    department_id: '',
    password: '',
    must_change_password: true,
  });
  const [editingUser, setEditingUser] = useState<UserInfo | null>(null);
  const [editUserForm, setEditUserForm] = useState({
    display_name: '',
    role: 'BUSINESS',
    department_id: '',
    is_active: true,
  });
  const [resetPwdUser, setResetPwdUser] = useState<UserInfo | null>(null);
  const [resetPwdValue, setResetPwdValue] = useState('');
  const [resetPwdMustChange, setResetPwdMustChange] = useState(true);

  // Role Create / Edit Modal
  const [showRoleModal, setShowRoleModal] = useState(false);
  const [editingRole, setEditingRole] = useState<RoleItem | null>(null);
  const [roleForm, setRoleForm] = useState({
    code: '',
    name: '',
    description: '',
    data_scope: 'OWN' as 'ALL' | 'DEPARTMENT' | 'OWN',
    permissions: [] as string[],
  });

  // Department Create / Edit Modal
  const [showDeptModal, setShowDeptModal] = useState(false);
  const [editingDept, setEditingDept] = useState<DepartmentItem | null>(null);
  const [deptForm, setDeptForm] = useState({
    code: '',
    name: '',
    parent_id: '',
    manager_name: '',
    description: '',
    sort_order: 0,
    is_active: true,
  });

  const loadAll = useCallback(async () => {
    try {
      const jobs: Array<Promise<unknown>> = [];
      if (canReadUsers) jobs.push(api.listUsers().then(setUsers));
      if (canReadRoles) {
        jobs.push(api.listRoles().then(setRoles));
        jobs.push(api.getPermissionCatalog().then(setPermCatalog));
      }
      if (canReadDepts) jobs.push(api.listDepartments().then(setDepartments));
      await Promise.all(jobs);
    } catch (err) {
      notify('error', '加载组织与权限数据失败', err instanceof Error ? err.message : undefined);
    }
  }, [canReadUsers, canReadRoles, canReadDepts, notify]);

  useEffect(() => {
    loadAll();
  }, [loadAll]);

  // ==================== USER HANDLERS ====================
  const handleCreateUser = async () => {
    if (!userForm.username.trim() || !userForm.display_name.trim() || !userForm.password) {
      notify('warning', '请填写登录账号、姓名及初始密码（≥8位含字母和数字）');
      return;
    }
    const chosenDeptId = userForm.department_id || departments[0]?.id || '';
    if (!chosenDeptId) {
      notify('warning', '请先在「部门架构」中创建至少一个部门后再新增成员');
      return;
    }
    try {
      await api.createUser({
        username: userForm.username.trim(),
        display_name: userForm.display_name.trim(),
        role: userForm.role,
        department_id: chosenDeptId,
        password: userForm.password,
        must_change_password: userForm.must_change_password,
      });
      setShowAddUser(false);
      setUserForm({
        username: '',
        display_name: '',
        role: 'BUSINESS',
        department_id: departments[0]?.id || '',
        password: '',
        must_change_password: true,
      });
      await loadAll();
      notify('success', '团队成员账号创建成功');
    } catch (err) {
      notify('error', '创建成员失败', err instanceof Error ? err.message : undefined);
    }
  };

  const openEditUserModal = (u: UserInfo) => {
    setEditingUser(u);
    const matchedDeptId =
      u.department_id ||
      departments.find((d) => d.name === u.department)?.id ||
      departments[0]?.id ||
      '';
    setEditUserForm({
      display_name: u.display_name || '',
      role: u.role,
      department_id: matchedDeptId,
      is_active: u.is_active !== false,
    });
  };

  const handleSubmitEditUser = async () => {
    if (!editingUser) return;
    if (!editUserForm.display_name.trim()) {
      notify('warning', '成员姓名不能为空');
      return;
    }
    if (!editUserForm.department_id) {
      notify('warning', '请选择所属部门');
      return;
    }
    const isProtected = editingUser.id === currentUser.id || editingUser.username === 'admin';
    const payload: {
      display_name: string;
      department_id: string;
      role?: string;
      is_active?: boolean;
    } = {
      display_name: editUserForm.display_name.trim(),
      department_id: editUserForm.department_id,
    };
    if (!isProtected) {
      payload.role = editUserForm.role;
      payload.is_active = editUserForm.is_active;
    }
    try {
      await api.updateUser(editingUser.id, payload);
      const changedRoleOrDisabled =
        !isProtected &&
        (editUserForm.role !== editingUser.role ||
          editUserForm.is_active !== (editingUser.is_active !== false));
      setEditingUser(null);
      await loadAll();
      onUserProfileMaybeChanged();
      notify(
        'success',
        `已更新成员「${editUserForm.display_name.trim()}」`,
        changedRoleOrDisabled ? '角色或状态已变更，其历史会话令牌已自动吊销' : undefined
      );
    } catch (err) {
      notify('error', '修改成员信息失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleToggleUserActive = async (u: UserInfo) => {
    const nextActive = u.is_active === false;
    const ok = await confirm({
      title: nextActive ? `确认启用账号「${u.username}」？` : `确认停用账号「${u.username}」？`,
      description: nextActive
        ? `启用后 ${u.display_name} 将恢复登录并清除登录锁定状态。`
        : `停用后 ${u.display_name} 的在线令牌将立即吊销且无法登录。`,
      confirmText: nextActive ? '确认启用' : '确认停用',
      variant: nextActive ? 'primary' : 'danger',
    });
    if (!ok) return;
    try {
      await api.updateUser(u.id, { is_active: nextActive });
      await loadAll();
      notify('success', nextActive ? `已启用 ${u.username}` : `已停用 ${u.username}`);
    } catch (err) {
      notify('error', '更新状态失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleResetPassword = async () => {
    if (!resetPwdUser || !resetPwdValue) {
      notify('warning', '请输入新密码（≥8位含字母和数字）');
      return;
    }
    try {
      await api.resetUserPassword(resetPwdUser.id, {
        new_password: resetPwdValue,
        must_change_password: resetPwdMustChange,
      });
      setResetPwdUser(null);
      setResetPwdValue('');
      notify('success', `已重置 ${resetPwdUser.display_name} 的密码并吊销历史会话`);
    } catch (err) {
      notify('error', '重置密码失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteUser = async (u: UserInfo) => {
    const ok = await confirm({
      title: `确认删除成员「${u.display_name}」？`,
      description: `删除账号 ${u.username} 后不可恢复，请确认该成员已交接完毕。`,
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteUser(u.id);
      await loadAll();
      notify('success', '成员已删除', u.display_name);
    } catch (err) {
      notify('error', '删除成员失败', err instanceof Error ? err.message : undefined);
    }
  };

  // ==================== ROLE HANDLERS ====================
  const openCreateRoleModal = () => {
    setEditingRole(null);
    setRoleForm({
      code: '',
      name: '',
      description: '',
      data_scope: 'DEPARTMENT',
      permissions: ['tasks:read_own', 'tasks:read_dept', 'tasks:write_own', 'kb:read'],
    });
    setShowRoleModal(true);
  };

  const openEditRoleModal = (r: RoleItem) => {
    setEditingRole(r);
    setRoleForm({
      code: r.code,
      name: r.name,
      description: r.description,
      data_scope: r.data_scope,
      permissions: [...r.permissions],
    });
    setShowRoleModal(true);
  };

  const toggleRolePerm = (code: string) => {
    if (editingRole?.code === 'ADMIN') return;
    setRoleForm((prev) => ({
      ...prev,
      permissions: prev.permissions.includes(code)
        ? prev.permissions.filter((p) => p !== code)
        : [...prev.permissions, code],
    }));
  };

  const handleSubmitRole = async () => {
    if (!roleForm.name.trim() || (!editingRole && !roleForm.code.trim())) {
      notify('warning', '请填写角色编码与角色名称');
      return;
    }
    try {
      if (editingRole) {
        await api.updateRole(editingRole.id, {
          name: roleForm.name.trim(),
          description: roleForm.description.trim(),
          data_scope: roleForm.data_scope,
          permissions: roleForm.permissions,
        });
        notify('success', `角色「${roleForm.name}」已更新`, '新权限矩阵已实时生效');
      } else {
        await api.createRole({
          code: roleForm.code.trim(),
          name: roleForm.name.trim(),
          description: roleForm.description.trim(),
          data_scope: roleForm.data_scope,
          permissions: roleForm.permissions,
        });
        notify('success', `自定义角色「${roleForm.name}」已创建`);
      }
      setShowRoleModal(false);
      await loadAll();
      onUserProfileMaybeChanged();
    } catch (err) {
      notify('error', editingRole ? '更新角色失败' : '创建角色失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteRole = async (r: RoleItem) => {
    const ok = await confirm({
      title: `确认删除自定义角色「${r.name} (${r.code})」？`,
      description: '删除后该角色将从权限体系中移除（若该角色下仍有成员，需先调整成员角色）。',
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteRole(r.id);
      await loadAll();
      notify('success', `已删除角色 ${r.name}`);
    } catch (err) {
      notify('error', '删除角色失败', err instanceof Error ? err.message : undefined);
    }
  };

  // ==================== DEPARTMENT HANDLERS ====================
  const openCreateDeptModal = () => {
    setEditingDept(null);
    setDeptForm({
      code: '',
      name: '',
      parent_id: '',
      manager_name: '',
      description: '',
      sort_order: departments.length + 1,
      is_active: true,
    });
    setShowDeptModal(true);
  };

  const openEditDeptModal = (d: DepartmentItem) => {
    setEditingDept(d);
    setDeptForm({
      code: d.code,
      name: d.name,
      parent_id: d.parent_id || '',
      manager_name: d.manager_name || '',
      description: d.description || '',
      sort_order: d.sort_order || 0,
      is_active: d.is_active,
    });
    setShowDeptModal(true);
  };

  const handleSubmitDept = async () => {
    if (!deptForm.code.trim() || !deptForm.name.trim()) {
      notify('warning', '请填写部门编码与部门名称');
      return;
    }
    try {
      if (editingDept) {
        await api.updateDepartment(editingDept.id, {
          code: deptForm.code.trim(),
          name: deptForm.name.trim(),
          parent_id: deptForm.parent_id || '',
          manager_name: deptForm.manager_name.trim(),
          description: deptForm.description.trim(),
          sort_order: Number(deptForm.sort_order) || 0,
          is_active: deptForm.is_active,
        });
        notify('success', `部门「${deptForm.name}」已更新`, '关联成员的部门名称已自动同步');
      } else {
        await api.createDepartment({
          code: deptForm.code.trim(),
          name: deptForm.name.trim(),
          parent_id: deptForm.parent_id || null,
          manager_name: deptForm.manager_name.trim(),
          description: deptForm.description.trim(),
          sort_order: Number(deptForm.sort_order) || 0,
          is_active: deptForm.is_active,
        });
        notify('success', `部门「${deptForm.name}」已创建`);
      }
      setShowDeptModal(false);
      await loadAll();
      onUserProfileMaybeChanged();
    } catch (err) {
      notify('error', editingDept ? '更新部门失败' : '创建部门失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleDeleteDept = async (d: DepartmentItem) => {
    const ok = await confirm({
      title: `确认删除部门「${d.name}」？`,
      description: '若该部门下存在成员或子部门，需先完成迁移调整后再删除。',
      confirmText: '确认删除',
      variant: 'danger',
    });
    if (!ok) return;
    try {
      await api.deleteDepartment(d.id);
      await loadAll();
      notify('success', `已删除部门「${d.name}」`);
    } catch (err) {
      notify('error', '删除部门失败', err instanceof Error ? err.message : undefined);
    }
  };

  return (
    <div className="p-6 max-w-7xl mx-auto space-y-5">
      {/* Header + 3 Sub-Tabs */}
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-xl font-bold text-slate-900">组织与权限中心（RBAC）</h1>
          <p className="text-sm text-slate-500 mt-0.5">
            企业级成员账号、自定义角色权限矩阵、数据隔离范围（全公司 / 本部门 / 仅本人）及部门组织架构管理。
          </p>
        </div>

        <div className="flex bg-slate-200/70 p-1 rounded-lg text-xs font-medium">
          {canReadUsers && (
            <button
              onClick={() => setTab('users')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md transition-colors ${
                tab === 'users' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Users className="w-3.5 h-3.5" />
              成员管理 ({users.length})
            </button>
          )}
          {canReadRoles && (
            <button
              onClick={() => setTab('roles')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md transition-colors ${
                tab === 'roles' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Shield className="w-3.5 h-3.5" />
              角色与权限 ({roles.length})
            </button>
          )}
          {canReadDepts && (
            <button
              onClick={() => setTab('departments')}
              className={`inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-md transition-colors ${
                tab === 'departments' ? 'bg-white text-slate-900 shadow-sm' : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              <Building2 className="w-3.5 h-3.5" />
              部门架构 ({departments.length})
            </button>
          )}
        </div>
      </div>

      {/* ==================== TAB 1: USERS ==================== */}
      {tab === 'users' && canReadUsers && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-slate-900">企业成员账号与角色分配</h2>
              <p className="text-[11px] text-slate-500 mt-0.5">
                变更角色、停用账号或重置密码后，该成员的历史 JWT 令牌将立即失效。
              </p>
            </div>
            {canWriteUsers && (
              <button
                onClick={() => {
                  setUserForm({
                    username: '',
                    display_name: '',
                    role: roles.find((r) => r.code === 'BUSINESS')?.code || roles[0]?.code || 'BUSINESS',
                    department_id: departments[0]?.id || '',
                    password: '',
                    must_change_password: true,
                  });
                  setShowAddUser(true);
                }}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
              >
                <UserPlus className="w-3.5 h-3.5" />
                新增成员
              </button>
            )}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-500">
                  <th className="py-2.5 px-5 font-medium">成员姓名</th>
                  <th className="py-2.5 px-4 font-medium">登录账号</th>
                  <th className="py-2.5 px-4 font-medium">所属部门</th>
                  <th className="py-2.5 px-4 font-medium">分配角色</th>
                  <th className="py-2.5 px-4 font-medium">状态与上次登录</th>
                  {canWriteUsers && <th className="py-2.5 px-5 font-medium text-right">操作</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {users.map((u) => {
                  const active = u.is_active !== false;
                  const isSelf = u.id === currentUser.id;
                  return (
                    <tr key={u.id} className={`hover:bg-slate-50/70 ${!active ? 'opacity-60 bg-slate-50/50' : ''}`}>
                      <td className="py-3 px-5 font-semibold text-slate-900">
                        {u.display_name}
                        {isSelf && (
                          <span className="ml-1.5 px-1.5 py-0.2 rounded bg-blue-50 text-blue-700 text-[10px] font-normal">
                            当前登录
                          </span>
                        )}
                      </td>
                      <td className="py-3 px-4 font-mono text-slate-600">{u.username}</td>
                      <td className="py-3 px-4 text-slate-700">
                        {u.department ? (
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                            {u.department}
                          </span>
                        ) : (
                          <span className="text-slate-400">未分配</span>
                        )}
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`px-2 py-0.5 rounded-full border text-[11px] font-medium ${
                            u.role === 'ADMIN'
                              ? 'bg-purple-50 text-purple-700 border-purple-200'
                              : u.role === 'LEGAL'
                              ? 'bg-blue-50 text-blue-700 border-blue-200'
                              : 'bg-slate-100 text-slate-700 border-slate-200'
                          }`}
                        >
                          {u.role_name || u.role} ({u.role})
                        </span>
                      </td>
                      <td className="py-3 px-4">
                        <div className="flex items-center gap-1.5">
                          <span
                            className={`px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${
                              active
                                ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                                : 'bg-rose-50 text-rose-700 border border-rose-200'
                            }`}
                          >
                            {active ? '正常' : '已停用'}
                          </span>
                          <span className="text-[11px] text-slate-400">
                            {u.last_login_at
                              ? new Date(u.last_login_at).toLocaleString('zh-CN')
                              : '从未登录'}
                          </span>
                        </div>
                      </td>
                      {canWriteUsers && (
                        <td className="py-3 px-5 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1.5">
                            <button
                              onClick={() => openEditUserModal(u)}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded border border-blue-200 bg-blue-50 hover:bg-blue-100 text-blue-700 text-[11px] font-medium"
                            >
                              <Edit3 className="w-3 h-3" />
                              修改
                            </button>
                            <button
                              onClick={() => {
                                setResetPwdUser(u);
                                setResetPwdValue('');
                                setResetPwdMustChange(true);
                              }}
                              className="inline-flex items-center gap-1 px-2 py-1 rounded border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 text-[11px] font-medium"
                            >
                              <KeyRound className="w-3 h-3" />
                              重置密码
                            </button>
                            {!isSelf && u.username !== 'admin' && (
                              <>
                                <button
                                  onClick={() => handleToggleUserActive(u)}
                                  className={`px-2 py-1 rounded border text-[11px] font-medium ${
                                    active
                                      ? 'border-amber-200 bg-amber-50 hover:bg-amber-100 text-amber-800'
                                      : 'border-emerald-200 bg-emerald-50 hover:bg-emerald-100 text-emerald-800'
                                  }`}
                                >
                                  {active ? '停用' : '启用'}
                                </button>
                                <button
                                  onClick={() => handleDeleteUser(u)}
                                  className="text-slate-400 hover:text-rose-600 p-1"
                                  title="移除成员"
                                >
                                  <Trash2 className="w-3.5 h-3.5" />
                                </button>
                              </>
                            )}
                          </div>
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ==================== TAB 2: ROLES & PERMISSION MATRIX ==================== */}
      {tab === 'roles' && canReadRoles && (
        <div className="space-y-4">
          <div className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-slate-900">角色列表与细粒度权限矩阵</h2>
              <p className="text-[11px] text-slate-500 mt-0.5">
                支持新增自定义角色（如「部门合规负责人」「内审只读员」「财务复核员」），精细配置接口权限与数据可见范围并实时生效。
              </p>
            </div>
            {canWriteRoles && (
              <button
                onClick={openCreateRoleModal}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
              >
                <Plus className="w-3.5 h-3.5" />
                新增自定义角色
              </button>
            )}
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
            {roles.map((r) => {
              const scopeMeta = SCOPE_META[r.data_scope] || SCOPE_META.OWN;
              return (
                <div
                  key={r.id}
                  className="bg-white rounded-xl border border-slate-200 p-4 shadow-sm flex flex-col justify-between gap-3"
                >
                  <div className="space-y-2">
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-2">
                          <span className="font-bold text-sm text-slate-900">{r.name}</span>
                          <span className="px-1.5 py-0.5 rounded bg-slate-100 text-slate-700 font-mono text-[10px]">
                            {r.code}
                          </span>
                        </div>
                        <div className="flex flex-wrap items-center gap-1.5 mt-1.5">
                          {r.is_system && (
                            <span className="px-1.5 py-0.5 rounded text-[10px] bg-indigo-50 text-indigo-700 border border-indigo-200 font-medium">
                              系统内置
                            </span>
                          )}
                          <span className={`px-1.5 py-0.5 rounded border text-[10px] font-medium ${scopeMeta.cls}`}>
                            数据范围：{scopeMeta.label}
                          </span>
                          <span className="text-[11px] text-slate-500">成员 {r.user_count} 人</span>
                        </div>
                      </div>
                      {canWriteRoles && (
                        <div className="flex items-center gap-1 shrink-0">
                          <button
                            onClick={() => openEditRoleModal(r)}
                            className="p-1.5 rounded-lg text-slate-400 hover:text-blue-600 hover:bg-blue-50"
                            title="编辑角色权限"
                          >
                            <Edit3 className="w-3.5 h-3.5" />
                          </button>
                          {!r.is_system && (
                            <button
                              onClick={() => handleDeleteRole(r)}
                              className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                              title="删除角色"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          )}
                        </div>
                      )}
                    </div>

                    <p className="text-xs text-slate-600 leading-relaxed">
                      {r.description || '暂无角色说明'}
                    </p>
                  </div>

                  <div className="pt-2.5 border-t border-slate-100">
                    <div className="text-[11px] text-slate-400 mb-1.5">
                      已授予权限（{r.permissions.length} 项）：
                    </div>
                    <div className="flex flex-wrap gap-1 max-h-20 overflow-y-auto">
                      {r.permissions.map((p) => (
                        <span
                          key={p}
                          className="px-1.5 py-0.5 rounded bg-slate-50 border border-slate-200 text-slate-600 font-mono text-[10px]"
                        >
                          {p}
                        </span>
                      ))}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* ==================== TAB 3: DEPARTMENTS ==================== */}
      {tab === 'departments' && canReadDepts && (
        <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
          <div className="px-5 py-4 border-b border-slate-200 flex flex-wrap items-center justify-between gap-3">
            <div>
              <h2 className="text-sm font-bold text-slate-900">企业组织部门架构</h2>
              <p className="text-[11px] text-slate-500 mt-0.5">
                支持多级上下级部门维护；与角色「本部门数据（DEPARTMENT）」范围联动，重命名部门时自动同步关联成员。
              </p>
            </div>
            {canWriteDepts && (
              <button
                onClick={openCreateDeptModal}
                className="inline-flex items-center gap-1.5 px-3.5 py-1.5 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-medium"
              >
                <Plus className="w-3.5 h-3.5" />
                新增部门
              </button>
            )}
          </div>

          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse text-xs">
              <thead>
                <tr className="bg-slate-50 border-b border-slate-200 text-slate-500">
                  <th className="py-2.5 px-5 font-medium">部门编码</th>
                  <th className="py-2.5 px-4 font-medium">部门名称</th>
                  <th className="py-2.5 px-4 font-medium">上级部门</th>
                  <th className="py-2.5 px-4 font-medium">部门负责人</th>
                  <th className="py-2.5 px-4 font-medium">成员 / 子部门</th>
                  <th className="py-2.5 px-4 font-medium">状态</th>
                  {canWriteDepts && <th className="py-2.5 px-5 font-medium text-right">操作</th>}
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {departments.length === 0 ? (
                  <tr>
                    <td colSpan={canWriteDepts ? 7 : 6} className="py-10 text-center text-slate-400">
                      暂无部门记录
                    </td>
                  </tr>
                ) : (
                  departments.map((d) => (
                    <tr key={d.id} className="hover:bg-slate-50/70">
                      <td className="py-3 px-5 font-mono font-semibold text-slate-700">{d.code}</td>
                      <td className="py-3 px-4">
                        <div className="font-semibold text-slate-900">{d.name}</div>
                        {d.description && (
                          <div className="text-[11px] text-slate-400 line-clamp-1 mt-0.5">
                            {d.description}
                          </div>
                        )}
                      </td>
                      <td className="py-3 px-4 text-slate-600">
                        {d.parent_name ? (
                          <span className="px-2 py-0.5 rounded bg-slate-100 text-slate-700">
                            {d.parent_name}
                          </span>
                        ) : (
                          <span className="text-slate-400">顶级部门</span>
                        )}
                      </td>
                      <td className="py-3 px-4 text-slate-700">{d.manager_name || '—'}</td>
                      <td className="py-3 px-4 text-slate-600">
                        {d.user_count} 人 / {d.child_count} 子部门
                      </td>
                      <td className="py-3 px-4">
                        <span
                          className={`px-2 py-0.5 rounded-full text-[10px] font-semibold ${
                            d.is_active
                              ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                              : 'bg-slate-100 text-slate-500 border border-slate-200'
                          }`}
                        >
                          {d.is_active ? '启用' : '停用'}
                        </span>
                      </td>
                      {canWriteDepts && (
                        <td className="py-3 px-5 text-right whitespace-nowrap">
                          <div className="inline-flex items-center gap-1">
                            <button
                              onClick={() => openEditDeptModal(d)}
                              className="p-1.5 rounded-lg text-slate-400 hover:text-blue-600 hover:bg-blue-50"
                              title="编辑部门"
                            >
                              <Edit3 className="w-3.5 h-3.5" />
                            </button>
                            <button
                              onClick={() => handleDeleteDept(d)}
                              className="p-1.5 rounded-lg text-slate-400 hover:text-rose-600 hover:bg-rose-50"
                              title="删除部门"
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </td>
                      )}
                    </tr>
                  ))
                )}
              </tbody>
            </table>
          </div>
        </div>
      )}

      {/* ==================== MODAL: ADD USER ==================== */}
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
                  <label className="block text-slate-600 mb-1">分配角色</label>
                  <select
                    value={userForm.role}
                    onChange={(e) => setUserForm({ ...userForm, role: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2"
                  >
                    {roles.map((r) => (
                      <option key={r.id} value={r.code}>
                        {r.name} ({r.code})
                      </option>
                    ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">所属部门</label>
                  <select
                    value={userForm.department_id}
                    onChange={(e) => setUserForm({ ...userForm, department_id: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2"
                  >
                    {departments.map((d) => (
                      <option key={d.id} value={d.id}>
                        {d.parent_name ? `${d.parent_name} / ` : ''}
                        {d.name}
                      </option>
                    ))}
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">初始登录密码（≥8位，须含字母与数字）</label>
                <input
                  type="password"
                  value={userForm.password}
                  onChange={(e) => setUserForm({ ...userForm, password: e.target.value })}
                  placeholder="例如：User@2026"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={userForm.must_change_password}
                  onChange={(e) => setUserForm({ ...userForm, must_change_password: e.target.checked })}
                  className="rounded border-slate-300 text-blue-600"
                />
                要求该成员首次登录时强制修改初始密码
              </label>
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

      {/* ==================== MODAL: EDIT USER ==================== */}
      {editingUser && (() => {
        const isProtected = editingUser.id === currentUser.id || editingUser.username === 'admin';
        return (
          <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
            <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-3.5">
              <div className="flex items-center justify-between">
                <h3 className="text-base font-bold text-slate-900">
                  修改成员信息 · {editingUser.username}
                </h3>
                <button
                  onClick={() => setEditingUser(null)}
                  className="p-1 rounded-lg text-slate-400 hover:bg-slate-100 hover:text-slate-600"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>
              <div className="space-y-3 text-xs">
                <div>
                  <label className="block text-slate-600 mb-1">登录账号（不可修改）</label>
                  <input
                    disabled
                    value={editingUser.username}
                    className="w-full rounded-lg border border-slate-200 bg-slate-100 px-3 py-2 font-mono text-slate-500"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">成员姓名与头衔</label>
                  <input
                    value={editUserForm.display_name}
                    onChange={(e) =>
                      setEditUserForm({ ...editUserForm, display_name: e.target.value })
                    }
                    placeholder="例如：林清源（法务审核员）"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 focus:outline-none focus:ring-2 focus:ring-blue-500"
                  />
                </div>
                <div className="grid grid-cols-2 gap-3">
                  <div>
                    <label className="block text-slate-600 mb-1">所属部门</label>
                    <select
                      value={editUserForm.department_id}
                      onChange={(e) =>
                        setEditUserForm({ ...editUserForm, department_id: e.target.value })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2"
                    >
                      {departments.map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.parent_name ? `${d.parent_name} / ` : ''}
                          {d.name}
                        </option>
                      ))}
                    </select>
                  </div>
                  <div>
                    <label className="block text-slate-600 mb-1">分配角色</label>
                    <select
                      disabled={isProtected}
                      value={editUserForm.role}
                      onChange={(e) =>
                        setEditUserForm({ ...editUserForm, role: e.target.value })
                      }
                      className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 disabled:bg-slate-100 disabled:text-slate-500"
                    >
                      {roles.map((r) => (
                        <option key={r.id} value={r.code}>
                          {r.name} ({r.code})
                        </option>
                      ))}
                    </select>
                  </div>
                </div>
                {isProtected ? (
                  <p className="text-[11px] text-amber-700 bg-amber-50 border border-amber-200 rounded-lg px-2.5 py-1.5">
                    当前登录账号或系统主管理员仅可修改姓名与所属部门，不可降级角色或停用。
                  </p>
                ) : (
                  <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={editUserForm.is_active}
                      onChange={(e) =>
                        setEditUserForm({ ...editUserForm, is_active: e.target.checked })
                      }
                      className="rounded border-slate-300 text-blue-600"
                    />
                    账号处于启用状态（取消勾选将立即停用并吊销其会话）
                  </label>
                )}
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  onClick={() => setEditingUser(null)}
                  className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
                >
                  取消
                </button>
                <button
                  onClick={handleSubmitEditUser}
                  className="inline-flex items-center gap-1 px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
                >
                  <Check className="w-3.5 h-3.5" />
                  保存修改
                </button>
              </div>
            </div>
          </div>
        );
      })()}

      {/* ==================== MODAL: RESET PASSWORD ==================== */}
      {resetPwdUser && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">
              重置密码 · {resetPwdUser.display_name} ({resetPwdUser.username})
            </h3>
            <p className="text-xs text-slate-500">
              重置后自动解除登录锁定，并立即吊销该账号的所有在线会话。
            </p>
            <div className="space-y-3 text-xs">
              <div>
                <label className="block text-slate-600 mb-1">新密码（≥8位，须含字母与数字）</label>
                <input
                  type="password"
                  value={resetPwdValue}
                  onChange={(e) => setResetPwdValue(e.target.value)}
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={resetPwdMustChange}
                  onChange={(e) => setResetPwdMustChange(e.target.checked)}
                  className="rounded border-slate-300 text-blue-600"
                />
                要求下次登录强制修改密码
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setResetPwdUser(null)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleResetPassword}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                确认重置
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== MODAL: CREATE / EDIT ROLE ==================== */}
      {showRoleModal && (
        <div className="fixed inset-0 bg-slate-900/50 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-2xl border border-slate-200 shadow-2xl max-w-3xl w-full max-h-[88vh] flex flex-col overflow-hidden">
            <div className="px-6 py-4 border-b border-slate-200 bg-slate-50 flex items-center justify-between shrink-0">
              <h3 className="text-base font-bold text-slate-900">
                {editingRole ? `编辑角色与权限 · ${editingRole.name} (${editingRole.code})` : '新增自定义 RBAC 角色'}
              </h3>
              <button
                onClick={() => setShowRoleModal(false)}
                className="p-1.5 rounded-lg hover:bg-slate-200 text-slate-500"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="flex-1 overflow-y-auto p-6 space-y-5 text-xs">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-slate-600 font-medium mb-1">角色编码（英文大写）</label>
                  <input
                    disabled={Boolean(editingRole)}
                    value={roleForm.code}
                    onChange={(e) => setRoleForm({ ...roleForm, code: e.target.value.toUpperCase() })}
                    placeholder="如 DEPT_MANAGER"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-100"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">角色显示名称</label>
                  <input
                    value={roleForm.name}
                    onChange={(e) => setRoleForm({ ...roleForm, name: e.target.value })}
                    placeholder="如 部门合规负责人"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 font-medium mb-1">审查任务数据范围</label>
                  <select
                    disabled={editingRole?.code === 'ADMIN'}
                    value={roleForm.data_scope}
                    onChange={(e) =>
                      setRoleForm({
                        ...roleForm,
                        data_scope: e.target.value as 'ALL' | 'DEPARTMENT' | 'OWN',
                      })
                    }
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2 disabled:bg-slate-100"
                  >
                    <option value="OWN">仅本人数据 (OWN)</option>
                    <option value="DEPARTMENT">本部门数据 (DEPARTMENT)</option>
                    <option value="ALL">全公司数据 (ALL)</option>
                  </select>
                </div>
                <div className="sm:col-span-3">
                  <label className="block text-slate-600 font-medium mb-1">角色职责描述</label>
                  <input
                    value={roleForm.description}
                    onChange={(e) => setRoleForm({ ...roleForm, description: e.target.value })}
                    placeholder="简述该角色的业务职责与权限边界"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>

              <div className="space-y-3">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-slate-800">
                    细粒度功能权限勾选（已选 {roleForm.permissions.length} 项）
                  </span>
                  {editingRole?.code === 'ADMIN' && (
                    <span className="text-[11px] text-amber-700">
                      内置系统管理员（ADMIN）始终保有全量权限以防自锁
                    </span>
                  )}
                </div>

                {permCatalog.map((grp) => (
                  <div key={grp.group} className="rounded-xl border border-slate-200 overflow-hidden">
                    <div className="px-3.5 py-2 bg-slate-50 border-b border-slate-200 font-semibold text-slate-800">
                      {grp.group}
                    </div>
                    <div className="p-3 grid grid-cols-1 sm:grid-cols-2 gap-2.5">
                      {grp.items.map((item) => {
                        const checked = roleForm.permissions.includes(item.code);
                        return (
                          <label
                            key={item.code}
                            className={`flex items-start gap-2.5 p-2.5 rounded-lg border cursor-pointer transition-colors ${
                              checked
                                ? 'bg-blue-50/70 border-blue-300'
                                : 'bg-white border-slate-200 hover:border-slate-300'
                            }`}
                          >
                            <input
                              type="checkbox"
                              disabled={editingRole?.code === 'ADMIN'}
                              checked={checked}
                              onChange={() => toggleRolePerm(item.code)}
                              className="mt-0.5 rounded border-slate-300 text-blue-600"
                            />
                            <div className="min-w-0">
                              <div className="font-semibold text-slate-800 flex items-center gap-1.5">
                                <span>{item.label}</span>
                                <span className="font-mono text-[10px] text-slate-400 font-normal">
                                  {item.code}
                                </span>
                              </div>
                              <div className="text-[11px] text-slate-500 mt-0.5">{item.desc}</div>
                            </div>
                          </label>
                        );
                      })}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="px-6 py-3.5 border-t border-slate-200 bg-slate-50 flex justify-end gap-2 shrink-0">
              <button
                onClick={() => setShowRoleModal(false)}
                className="px-4 py-2 rounded-lg text-xs text-slate-600 hover:bg-slate-200/70"
              >
                取消
              </button>
              <button
                onClick={handleSubmitRole}
                className="inline-flex items-center gap-1.5 px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
              >
                <Check className="w-3.5 h-3.5" />
                {editingRole ? '保存角色权限' : '创建角色'}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* ==================== MODAL: CREATE / EDIT DEPARTMENT ==================== */}
      {showDeptModal && (
        <div className="fixed inset-0 bg-slate-900/40 flex items-center justify-center z-50 p-4">
          <div className="bg-white rounded-xl border border-slate-200 shadow-xl max-w-md w-full p-5 space-y-3.5">
            <h3 className="text-base font-bold text-slate-900">
              {editingDept ? `编辑部门 · ${editingDept.name}` : '新增组织部门'}
            </h3>
            <div className="space-y-3 text-xs">
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 mb-1">部门编码</label>
                  <input
                    value={deptForm.code}
                    onChange={(e) => setDeptForm({ ...deptForm, code: e.target.value.toUpperCase() })}
                    placeholder="如 FINANCE"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  />
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">排序号</label>
                  <input
                    type="number"
                    value={deptForm.sort_order}
                    onChange={(e) => setDeptForm({ ...deptForm, sort_order: Number(e.target.value) })}
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">部门名称</label>
                <input
                  value={deptForm.name}
                  onChange={(e) => setDeptForm({ ...deptForm, name: e.target.value })}
                  placeholder="例如：财务审计部"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-slate-600 mb-1">上级部门（可选）</label>
                  <select
                    value={deptForm.parent_id}
                    onChange={(e) => setDeptForm({ ...deptForm, parent_id: e.target.value })}
                    className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-2"
                  >
                    <option value="">（顶级部门）</option>
                    {departments
                      .filter((d) => d.id !== editingDept?.id)
                      .map((d) => (
                        <option key={d.id} value={d.id}>
                          {d.name}
                        </option>
                      ))}
                  </select>
                </div>
                <div>
                  <label className="block text-slate-600 mb-1">部门负责人</label>
                  <input
                    value={deptForm.manager_name}
                    onChange={(e) => setDeptForm({ ...deptForm, manager_name: e.target.value })}
                    placeholder="负责人姓名"
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
              </div>
              <div>
                <label className="block text-slate-600 mb-1">部门职能描述</label>
                <textarea
                  rows={2}
                  value={deptForm.description}
                  onChange={(e) => setDeptForm({ ...deptForm, description: e.target.value })}
                  className="w-full rounded-lg border border-slate-300 p-2"
                />
              </div>
              <label className="inline-flex items-center gap-2 text-xs text-slate-700 cursor-pointer">
                <input
                  type="checkbox"
                  checked={deptForm.is_active}
                  onChange={(e) => setDeptForm({ ...deptForm, is_active: e.target.checked })}
                  className="rounded border-slate-300 text-blue-600"
                />
                启用该部门
              </label>
            </div>
            <div className="flex justify-end gap-2 pt-2">
              <button
                onClick={() => setShowDeptModal(false)}
                className="px-3.5 py-1.5 rounded-lg text-xs text-slate-600 hover:bg-slate-100"
              >
                取消
              </button>
              <button
                onClick={handleSubmitDept}
                className="px-4 py-1.5 rounded-lg text-xs font-medium bg-blue-600 hover:bg-blue-700 text-white"
              >
                {editingDept ? '保存部门修改' : '创建部门'}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
