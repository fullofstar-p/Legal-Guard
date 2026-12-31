import { useCallback, useEffect, useState } from 'react';
import { Plus, Search, ShieldCheck, Trash2 } from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import { Pagination } from '../components/Pagination';
import type { UserInfo } from '../types';

interface SensitiveDictPageProps {
  currentUser: UserInfo;
}

const ENTITY_TYPE_LABEL: Record<string, string> = {
  BRAND: '品牌核心词',
  ORG: '公司主体',
  PERSON: '自然人',
  CUSTOM: '自定义敏感词',
};

export function SensitiveDictPage({ currentUser }: SensitiveDictPageProps) {
  const { notify, confirm } = useFeedback();
  const canWrite =
    currentUser.role === 'ADMIN' ||
    Boolean(currentUser.permissions?.includes('sensitive_terms:write'));

  const [terms, setTerms] = useState<
    Array<{ id: string; term: string; entity_type: string; is_whitelist: boolean }>
  >([]);
  const [termPage, setTermPage] = useState(1);
  const [termPageSize, setTermPageSize] = useState(15);
  const [termTotal, setTermTotal] = useState(0);
  const [termTotalPages, setTermTotalPages] = useState(1);
  const [termKeyword, setTermKeyword] = useState('');
  const [selectedTermIds, setSelectedTermIds] = useState<string[]>([]);

  const [newTerm, setNewTerm] = useState('');
  const [newTermType, setNewTermType] = useState('ORG');
  const [newTermWhitelist, setNewTermWhitelist] = useState(false);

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
    loadTerms();
  }, [loadTerms]);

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

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-5">
      <div>
        <h1 className="text-xl font-bold text-slate-900">脱敏敏感词库与白名单</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          集中维护企业<strong>品牌核心词</strong>（智能分词扩展集团/子公司/园区且不误伤财务部等部门）、商业机密代号以及法规术语白名单（永不误脱敏）。
        </p>
      </div>

      <div className="bg-white rounded-xl border border-slate-200 shadow-sm overflow-hidden">
        <div className="p-5 space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <ShieldCheck className="w-4 h-4 text-blue-600" />
              <h2 className="text-sm font-bold text-slate-900">全局自定义脱敏词条（共 {termTotal} 条）</h2>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {canWrite && terms.length > 0 && (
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
              {canWrite && selectedTermIds.length > 0 && (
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
                  className="pl-8 pr-3 py-1.5 rounded-lg border border-slate-300 text-xs w-48 focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
              </div>
            </div>
          </div>

          {canWrite && (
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
                <option value="BRAND">品牌核心词（智能分词扩展）</option>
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
          )}

          {terms.length === 0 ? (
            <div className="py-10 text-center text-xs text-slate-400">暂无匹配词条</div>
          ) : (
            <div className="flex flex-wrap gap-2 pt-1">
              {terms.map((t) => {
                const isChecked = selectedTermIds.includes(t.id);
                return (
                  <span
                    key={t.id}
                    className={`inline-flex items-center gap-1.5 px-2.5 py-1.5 rounded-full text-xs border transition-colors ${
                      isChecked
                        ? 'bg-rose-50 text-rose-900 border-rose-400 ring-1 ring-rose-200'
                        : t.is_whitelist
                        ? 'bg-emerald-50 text-emerald-800 border-emerald-200'
                        : t.entity_type === 'BRAND'
                        ? 'bg-purple-50 text-purple-900 border-purple-200'
                        : 'bg-indigo-50 text-indigo-800 border-indigo-200'
                    }`}
                  >
                    {canWrite && (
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
                    )}
                    <span className="font-medium">{t.term}</span>
                    <span className="text-[10px] opacity-75">
                      {t.is_whitelist ? '白名单' : ENTITY_TYPE_LABEL[t.entity_type] || t.entity_type}
                    </span>
                    {canWrite && (
                      <button
                        onClick={() => handleDeleteTerm(t)}
                        className="hover:text-rose-600"
                        title="删除词条"
                      >
                        <Trash2 className="w-3 h-3" />
                      </button>
                    )}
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
    </div>
  );
}
