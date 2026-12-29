import { useState, type FormEvent } from 'react';
import { Eye, EyeOff, KeyRound, Loader2, Lock, ShieldCheck, User } from 'lucide-react';
import { api } from '../api/client';
import { BrandLogo } from '../components/BrandLogo';
import type { UserInfo } from '../types';

interface LoginPageProps {
  onLoginSuccess: (user: UserInfo) => void;
}

export function LoginPage({ onLoginSuccess }: LoginPageProps) {
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [showPwd, setShowPwd] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState('');
  const [showInitHint, setShowInitHint] = useState(false);

  const handleSubmit = async (e: FormEvent) => {
    e.preventDefault();
    if (!username.trim() || !password) {
      setError('请输入登录账号和密码');
      return;
    }
    setError('');
    setLoading(true);
    try {
      const res = await api.login(username.trim(), password);
      onLoginSuccess(res.user);
    } catch (err) {
      setError(err instanceof Error ? err.message : '登录失败，请检查账号或密码');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen w-screen bg-slate-950 flex items-center justify-center p-4 relative overflow-hidden">
      {/* Subtle ambient background accents */}
      <div className="pointer-events-none absolute -top-32 -left-32 w-96 h-96 rounded-full bg-blue-600/20 blur-3xl" />
      <div className="pointer-events-none absolute -bottom-32 -right-32 w-96 h-96 rounded-full bg-emerald-500/15 blur-3xl" />

      <div className="w-full max-w-md relative z-10">
        <div className="bg-white rounded-2xl shadow-2xl border border-slate-200/80 overflow-hidden">
          {/* Top Brand Header */}
          <div className="bg-slate-900 px-7 py-6 text-white">
            <div className="flex items-center gap-3.5">
              <BrandLogo className="w-11 h-11 shrink-0 drop-shadow" />
              <div>
                <h1 className="text-lg font-bold tracking-tight">法智合规 LegalGuard</h1>
                <p className="text-xs text-slate-400 mt-0.5">
                  企业合同与方案 AI 合规审查系统 · 安全认证网关
                </p>
              </div>
            </div>
          </div>

          {/* Login Form */}
          <form onSubmit={handleSubmit} className="p-7 space-y-4">
            {error && (
              <div className="p-3 rounded-lg bg-rose-50 border border-rose-200 text-rose-700 text-xs flex items-start gap-2">
                <Lock className="w-4 h-4 shrink-0 mt-0.5" />
                <span>{error}</span>
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">登录账号</label>
              <div className="relative">
                <User className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type="text"
                  autoFocus
                  autoComplete="username"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  placeholder="请输入企业账号（如 admin / legal / business）"
                  className="w-full pl-9 pr-3 py-2.5 rounded-lg border border-slate-300 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
              </div>
            </div>

            <div>
              <label className="block text-xs font-semibold text-slate-700 mb-1.5">登录密码</label>
              <div className="relative">
                <KeyRound className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                <input
                  type={showPwd ? 'text' : 'password'}
                  autoComplete="current-password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder="请输入登录密码"
                  className="w-full pl-9 pr-10 py-2.5 rounded-lg border border-slate-300 text-sm text-slate-900 focus:outline-none focus:ring-2 focus:ring-blue-500 focus:border-blue-500"
                />
                <button
                  type="button"
                  onClick={() => setShowPwd((v) => !v)}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 p-1 text-slate-400 hover:text-slate-600"
                  tabIndex={-1}
                >
                  {showPwd ? <EyeOff className="w-4 h-4" /> : <Eye className="w-4 h-4" />}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="w-full py-2.5 rounded-lg bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-sm font-semibold shadow-sm flex items-center justify-center gap-2 transition-colors"
            >
              {loading ? (
                <>
                  <Loader2 className="w-4 h-4 animate-spin" />
                  正在验证身份...
                </>
              ) : (
                <>
                  <ShieldCheck className="w-4 h-4" />
                  安全登录
                </>
              )}
            </button>

            <div className="pt-2 border-t border-slate-100 text-[11px] text-slate-500 space-y-2">
              <div className="flex items-center justify-between">
                <span>PBKDF2 密码加盐 · JWT + HttpOnly 会话 · 防爆破锁定</span>
                <button
                  type="button"
                  onClick={() => setShowInitHint((v) => !v)}
                  className="text-blue-600 hover:underline font-medium shrink-0 ml-2"
                >
                  {showInitHint ? '收起初始账号' : '首次部署账号说明'}
                </button>
              </div>

              {showInitHint && (
                <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 space-y-1.5 text-slate-600">
                  <div className="font-semibold text-slate-800">
                    系统初始化默认账号（生产上线后请立即修改密码）：
                  </div>
                  <div className="grid grid-cols-3 gap-1.5 font-mono text-[11px]">
                    <div className="p-1.5 bg-white rounded border border-slate-200">
                      <div className="text-purple-700 font-semibold">ADMIN 管理员</div>
                      <div>admin / Admin@123</div>
                    </div>
                    <div className="p-1.5 bg-white rounded border border-slate-200">
                      <div className="text-blue-700 font-semibold">LEGAL 法务</div>
                      <div>legal / Legal@123</div>
                    </div>
                    <div className="p-1.5 bg-white rounded border border-slate-200">
                      <div className="text-slate-700 font-semibold">BUSINESS 业务</div>
                      <div>business / Biz@123</div>
                    </div>
                  </div>
                </div>
              )}
            </div>
          </form>
        </div>
      </div>
    </div>
  );
}
