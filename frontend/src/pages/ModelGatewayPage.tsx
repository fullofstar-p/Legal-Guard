import { useCallback, useEffect, useState } from 'react';
import {
  Activity,
  CheckCircle2,
  Database,
  KeyRound,
  Loader2,
  RefreshCw,
  ShieldAlert,
} from 'lucide-react';
import { api } from '../api/client';
import { useFeedback } from '../components/FeedbackProvider';
import type { SystemSettingsData, UserInfo } from '../types';

interface ModelGatewayPageProps {
  currentUser: UserInfo;
  onSettingsUpdated: () => void;
}

export function ModelGatewayPage({ currentUser, onSettingsUpdated }: ModelGatewayPageProps) {
  const { notify } = useFeedback();
  const canWrite =
    currentUser.role === 'ADMIN' || Boolean(currentUser.permissions?.includes('settings:write'));

  const [settingsData, setSettingsData] = useState<SystemSettingsData | null>(null);

  const [llmForm, setLlmForm] = useState({
    llm_api_key: '',
    llm_base_url: '',
    llm_main_model: '',
    llm_verifier_model: '',
    llm_fast_model: '',
  });
  const [testingConn, setTestingConn] = useState(false);
  const [connResult, setConnResult] = useState<{
    ok: boolean;
    model: string;
    latency_ms: number;
    reply_preview: string;
    error: string;
  } | null>(null);

  const [embForm, setEmbForm] = useState({
    embedding_provider: 'LOCAL_HASH' as 'LOCAL_HASH' | 'OLLAMA' | 'OPENAI_COMPAT',
    embedding_base_url: 'http://127.0.0.1:11434',
    embedding_api_key: '',
    embedding_model: 'bge-m3',
  });
  const [testingEmb, setTestingEmb] = useState(false);
  const [reindexingEmb, setReindexingEmb] = useState(false);
  const [embResult, setEmbResult] = useState<{
    ok: boolean;
    provider: string;
    model: string;
    dim: number;
    latency_ms: number;
    error: string;
    hint?: string;
  } | null>(null);

  const loadSettings = useCallback(async () => {
    try {
      const st = await api.getSettings();
      setSettingsData(st);
      setLlmForm({
        llm_api_key: '',
        llm_base_url: st.llm_base_url,
        llm_main_model: st.llm_main_model,
        llm_verifier_model: st.llm_verifier_model,
        llm_fast_model: st.llm_fast_model,
      });
      setEmbForm({
        embedding_provider: st.embedding_provider || 'LOCAL_HASH',
        embedding_base_url: st.embedding_base_url || 'http://127.0.0.1:11434',
        embedding_api_key: '',
        embedding_model: st.embedding_model || 'bge-m3',
      });
    } catch (err) {
      notify('error', '加载模型网关配置失败', err instanceof Error ? err.message : undefined);
    }
  }, [notify]);

  useEffect(() => {
    loadSettings();
  }, [loadSettings]);

  const handleSaveLLM = async () => {
    const payload: Record<string, unknown> = {
      llm_base_url: llmForm.llm_base_url,
      llm_main_model: llmForm.llm_main_model,
      llm_verifier_model: llmForm.llm_verifier_model,
      llm_fast_model: llmForm.llm_fast_model,
    };
    if (llmForm.llm_api_key.trim()) {
      payload.llm_api_key = llmForm.llm_api_key.trim();
    }
    try {
      const updated = await api.updateSettings(payload);
      setSettingsData(updated);
      setLlmForm((prev) => ({ ...prev, llm_api_key: '' }));
      onSettingsUpdated();
      notify('success', '外部大模型网关配置已保存并热生效');
    } catch (err) {
      notify('error', '保存大模型配置失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleTestLLM = async () => {
    setTestingConn(true);
    setConnResult(null);
    try {
      const res = await api.testLLMConnection({
        llm_api_key: llmForm.llm_api_key.trim() || undefined,
        llm_base_url: llmForm.llm_base_url.trim() || undefined,
        llm_main_model: llmForm.llm_main_model.trim() || undefined,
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

  const handleSaveEmbedding = async () => {
    const payload: Record<string, unknown> = {
      embedding_provider: embForm.embedding_provider,
      embedding_base_url: embForm.embedding_base_url.trim(),
      embedding_model: embForm.embedding_model.trim() || 'bge-m3',
    };
    if (embForm.embedding_api_key.trim()) {
      payload.embedding_api_key = embForm.embedding_api_key.trim();
    }
    try {
      const updated = await api.updateSettings(payload);
      setSettingsData(updated);
      setEmbForm((prev) => ({ ...prev, embedding_api_key: '' }));
      onSettingsUpdated();
      notify(
        'success',
        '语义向量引擎配置已保存',
        '建议点击「一键重建全库向量索引」以刷新已有切片与规则向量'
      );
    } catch (err) {
      notify('error', '保存向量配置失败', err instanceof Error ? err.message : undefined);
    }
  };

  const handleTestEmbedding = async () => {
    setTestingEmb(true);
    setEmbResult(null);
    try {
      const res = await api.testEmbeddingConnection({
        embedding_provider: embForm.embedding_provider,
        embedding_base_url: embForm.embedding_base_url.trim() || undefined,
        embedding_api_key: embForm.embedding_api_key.trim() || undefined,
        embedding_model: embForm.embedding_model.trim() || undefined,
      });
      setEmbResult(res);
      if (res.ok) {
        notify(
          'success',
          `向量引擎连通成功（${res.dim} 维 · ${res.latency_ms}ms）`,
          `模型 ${res.model} 已就绪`
        );
      } else {
        notify('error', '向量引擎连通失败', res.error);
      }
    } catch (err) {
      notify('error', '向量测试异常', err instanceof Error ? err.message : undefined);
    } finally {
      setTestingEmb(false);
    }
  };

  const handleReindexEmbeddings = async () => {
    setReindexingEmb(true);
    try {
      const res = await api.reindexEmbeddings();
      notify(
        'success',
        `全库语义向量重建完成（${res.dim} 维）`,
        `已使用 ${res.model} 重算 ${res.reindexed_chunks} 个切片与 ${res.reindexed_rules} 条规则向量`
      );
    } catch (err) {
      notify('error', '重建全库向量失败', err instanceof Error ? err.message : undefined);
    } finally {
      setReindexingEmb(false);
    }
  };

  return (
    <div className="p-6 max-w-6xl mx-auto space-y-6">
      <div>
        <h1 className="text-xl font-bold text-slate-900">模型与向量网关配置</h1>
        <p className="text-sm text-slate-500 mt-0.5">
          独立配置合规推理大模型网关（支持智谱免费 / 硅基流动 / DeepSeek / 本地离线 Ollama）与语义向量 Embedding 引擎。
        </p>
      </div>

      {/* 1. External LLM Gateway */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <KeyRound className="w-4 h-4 text-blue-600" />
            <h2 className="text-sm font-bold text-slate-900">合规审查大模型网关（OpenAI 兼容）</h2>
          </div>
          {canWrite && (
            <div className="flex flex-wrap gap-1.5">
              {(settingsData?.presets || []).map((p) => (
                <button
                  key={p.name}
                  onClick={() => {
                    setLlmForm((f) => ({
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
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block text-slate-600 mb-1">
              API Key（当前：{settingsData?.has_api_key ? settingsData.llm_api_key_masked : '未配置，使用本地演示模式'}）
            </label>
            <input
              type="password"
              disabled={!canWrite}
              value={llmForm.llm_api_key}
              onChange={(e) => setLlmForm({ ...llmForm, llm_api_key: e.target.value })}
              placeholder="留空保持不变；输入新 sk-... 即可切换至真实外部模型"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 disabled:bg-slate-50"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">OpenAI 兼容 Base URL</label>
            <input
              disabled={!canWrite}
              value={llmForm.llm_base_url}
              onChange={(e) => setLlmForm({ ...llmForm, llm_base_url: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">主审查推理模型（Checklist & RAG）</label>
            <input
              disabled={!canWrite}
              value={llmForm.llm_main_model}
              onChange={(e) => setLlmForm({ ...llmForm, llm_main_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50"
            />
          </div>
          <div>
            <label className="block text-slate-600 mb-1">二次独立复核模型（Verifier）</label>
            <input
              disabled={!canWrite}
              value={llmForm.llm_verifier_model}
              onChange={(e) => setLlmForm({ ...llmForm, llm_verifier_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50"
            />
          </div>
          <div className="md:col-span-2">
            <label className="block text-slate-600 mb-1">轻量提取模型（AI 提炼制度规则草稿）</label>
            <input
              disabled={!canWrite}
              value={llmForm.llm_fast_model}
              onChange={(e) => setLlmForm({ ...llmForm, llm_fast_model: e.target.value })}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50"
            />
          </div>
        </div>

        {connResult && (
          <div
            className={`p-3 rounded-lg border text-xs flex items-center gap-2 ${
              connResult.ok
                ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                : 'bg-rose-50 border-rose-200 text-rose-800'
            }`}
          >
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
        )}

        {canWrite && (
          <div className="flex justify-end gap-2 pt-2 border-t border-slate-100">
            <button
              disabled={testingConn}
              onClick={handleTestLLM}
              className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 text-slate-700 text-xs font-medium"
            >
              {testingConn ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Activity className="w-3.5 h-3.5" />
              )}
              测试 API 连通性
            </button>
            <button
              onClick={handleSaveLLM}
              className="px-5 py-2 rounded-lg bg-blue-600 hover:bg-blue-700 text-white text-xs font-semibold"
            >
              保存并热生效
            </button>
          </div>
        )}
      </div>

      {/* 2. Semantic Embedding Engine */}
      <div className="bg-white rounded-xl border border-slate-200 p-5 shadow-sm space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Database className="w-4 h-4 text-emerald-600" />
            <div>
              <h2 className="text-sm font-bold text-slate-900">
                语义向量引擎配置（Embedding · 高安全数据不出内网）
              </h2>
              <p className="text-[11px] text-slate-500">
                数据安全要求高时强烈推荐本地离线 <strong>Ollama + bge-m3</strong>，多 Sheet Excel 合规库 100% 不出内网。
              </p>
            </div>
          </div>
          {canWrite && (
            <div className="flex flex-wrap gap-1.5">
              {(settingsData?.embedding_presets || []).map((p) => (
                <button
                  key={p.name}
                  onClick={() => {
                    setEmbForm((prev) => ({
                      ...prev,
                      embedding_provider: p.provider,
                      embedding_base_url: p.base_url,
                      embedding_model: p.model,
                    }));
                    notify('info', `已套用向量预设：${p.name}`, '点击「测试向量连通性」验证后保存并重建全库向量');
                  }}
                  className="text-[11px] px-2.5 py-1 rounded-md bg-emerald-50 hover:bg-emerald-100 text-emerald-800 border border-emerald-200 font-medium"
                >
                  {p.name}
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 text-xs">
          <div>
            <label className="block text-slate-600 mb-1">向量引擎模式</label>
            <select
              disabled={!canWrite}
              value={embForm.embedding_provider}
              onChange={(e) =>
                setEmbForm({
                  ...embForm,
                  embedding_provider: e.target.value as 'LOCAL_HASH' | 'OLLAMA' | 'OPENAI_COMPAT',
                })
              }
              className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 disabled:bg-slate-50"
            >
              <option value="OLLAMA">本地 Ollama 离线引擎（最高数据安全 · 免费推荐）</option>
              <option value="OPENAI_COMPAT">OpenAI 兼容 Embedding API（如硅基流动免费 BAAI/bge-m3）</option>
              <option value="LOCAL_HASH">内置轻量字词哈希（零依赖兜底 · 仅128维）</option>
            </select>
          </div>

          <div>
            <label className="block text-slate-600 mb-1">向量模型名称</label>
            <input
              disabled={!canWrite || embForm.embedding_provider === 'LOCAL_HASH'}
              value={embForm.embedding_model}
              onChange={(e) => setEmbForm({ ...embForm, embedding_model: e.target.value })}
              placeholder="例如 bge-m3 或 BAAI/bge-m3"
              className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50 disabled:text-slate-400"
            />
          </div>

          {embForm.embedding_provider !== 'LOCAL_HASH' && (
            <div>
              <label className="block text-slate-600 mb-1">
                {embForm.embedding_provider === 'OLLAMA' ? 'Ollama 服务地址' : 'Embedding API Base URL'}
              </label>
              <input
                disabled={!canWrite}
                value={embForm.embedding_base_url}
                onChange={(e) => setEmbForm({ ...embForm, embedding_base_url: e.target.value })}
                className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono disabled:bg-slate-50"
              />
            </div>
          )}

          {embForm.embedding_provider === 'OPENAI_COMPAT' && (
            <div>
              <label className="block text-slate-600 mb-1">
                Embedding API Key（当前：
                {settingsData?.has_embedding_api_key ? settingsData.embedding_api_key_masked : '未配置'}）
              </label>
              <input
                type="password"
                disabled={!canWrite}
                value={embForm.embedding_api_key}
                onChange={(e) => setEmbForm({ ...embForm, embedding_api_key: e.target.value })}
                placeholder="留空保持不变；硅基流动等可免费申请"
                className="w-full rounded-lg border border-slate-300 px-3 py-2 disabled:bg-slate-50"
              />
            </div>
          )}
        </div>

        {embForm.embedding_provider === 'OLLAMA' && (
          <div className="p-3 rounded-lg bg-slate-50 border border-slate-200 text-[11px] text-slate-600 space-y-1">
            <div className="font-semibold text-slate-800">本机 Ollama 零成本纯离线部署命令（仅需执行一次）：</div>
            <div className="font-mono text-slate-700">
              1) 下载安装 Ollama 后在终端执行：<code className="px-1.5 py-0.5 bg-white border border-slate-200 rounded">ollama pull bge-m3</code>（语义向量模型，约 1.2GB）
            </div>
            <div className="font-mono text-slate-700">
              2) 若推理也需 100% 离线，可执行：<code className="px-1.5 py-0.5 bg-white border border-slate-200 rounded">ollama pull qwen3:8b</code>（或 <code className="px-1.5 py-0.5 bg-white border border-slate-200 rounded">qwen3:14b</code>），并在上方大模型预设点选「本地 Ollama」
            </div>
          </div>
        )}

        {embResult && (
          <div
            className={`p-3 rounded-lg border text-xs flex items-center gap-2 ${
              embResult.ok
                ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
                : 'bg-rose-50 border-rose-200 text-rose-800'
            }`}
          >
            {embResult.ok ? (
              <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
            ) : (
              <ShieldAlert className="w-4 h-4 text-rose-600 shrink-0" />
            )}
            <span>
              {embResult.ok
                ? `向量引擎正常 · ${embResult.model} · 向量维度 ${embResult.dim}d · 延迟 ${embResult.latency_ms}ms${
                    embResult.hint ? `（${embResult.hint}）` : ''
                  }`
                : `连通失败：${embResult.error}`}
            </span>
          </div>
        )}

        {canWrite && (
          <div className="flex flex-wrap items-center justify-between gap-3 pt-2 border-t border-slate-100">
            <button
              disabled={reindexingEmb}
              onClick={handleReindexEmbeddings}
              className="inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg border border-emerald-300 bg-emerald-50 hover:bg-emerald-100 disabled:opacity-50 text-emerald-800 text-xs font-medium"
            >
              {reindexingEmb ? (
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <RefreshCw className="w-3.5 h-3.5" />
              )}
              {reindexingEmb ? '正在重算全库向量...' : '一键重建全库向量索引'}
            </button>
            <div className="flex items-center gap-2">
              <button
                disabled={testingEmb}
                onClick={handleTestEmbedding}
                className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg border border-slate-300 bg-white hover:bg-slate-50 disabled:opacity-50 text-slate-700 text-xs font-medium"
              >
                {testingEmb ? (
                  <Loader2 className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Activity className="w-3.5 h-3.5" />
                )}
                测试向量连通性
              </button>
              <button
                onClick={handleSaveEmbedding}
                className="px-5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-700 text-white text-xs font-semibold"
              >
                保存向量配置
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
