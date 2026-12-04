import React, { useEffect, useState } from 'react';
import { Database, FileUp, Loader2, Search } from 'lucide-react';
import { agentService } from '../services/agentService';

export const KnowledgePanel = ({ projectId }) => {
  const [status, setStatus] = useState(null);
  const [query, setQuery] = useState('');
  const [results, setResults] = useState([]);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');

  const refresh = async () => {
    try {
      setStatus(await agentService.getKnowledgeStatus(projectId));
    } catch (error) {
      setMessage(error.message);
    }
  };

  useEffect(() => {
    refresh();
  }, [projectId]);

  const index = async () => {
    setBusy(true);
    setMessage('');
    try {
      await agentService.indexKnowledge(projectId);
      setMessage('Project knowledge indexed.');
      await refresh();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  const upload = async (event) => {
    const file = event.target.files?.[0];
    if (!file) return;
    setBusy(true);
    setMessage('');
    try {
      await agentService.uploadKnowledgeDocument(projectId, file);
      setMessage('Document indexed.');
      await refresh();
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
      event.target.value = '';
    }
  };

  const search = async (event) => {
    event.preventDefault();
    if (!query.trim()) return;
    setBusy(true);
    try {
      const response = await agentService.searchKnowledge(projectId, query);
      setResults(response.results || []);
    } catch (error) {
      setMessage(error.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="border-t border-slate-800 bg-slate-900 p-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h2 className="flex items-center gap-2 text-sm font-semibold text-white">
            <Database className="h-4 w-4 text-brand-300" /> Project Knowledge
          </h2>
          <p className="text-[11px] text-slate-400">
            {status?.chunk_count || 0} chunks from {status?.source_count || 0} sources
          </p>
        </div>
        <div className="flex gap-2">
          <button type="button" onClick={index} disabled={busy} className="rounded-lg bg-brand-500 px-3 py-1.5 text-xs text-white transition-colors hover:bg-brand-400 disabled:opacity-50">
            {busy ? <Loader2 className="h-3 w-3 animate-spin" /> : 'Index project'}
          </button>
          <label className="flex cursor-pointer items-center gap-1 rounded-lg bg-slate-800 px-3 py-1.5 text-xs text-slate-200">
            <FileUp className="h-3 w-3" /> Upload
            <input type="file" accept=".pdf,.txt,.md,.markdown" onChange={upload} className="hidden" />
          </label>
        </div>
      </div>
      <form onSubmit={search} className="mt-3 flex gap-2">
        <input value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search project knowledge..." className="min-w-0 flex-1 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-xs text-white" />
        <button type="submit" disabled={busy} className="rounded-lg bg-slate-800 px-3 text-slate-200"><Search className="h-4 w-4" /></button>
      </form>
      {message && <p className="mt-2 text-[11px] text-slate-400">{message}</p>}
      {results.length > 0 && (
        <div className="mt-3 max-h-52 space-y-2 overflow-y-auto">
          {results.map((result) => (
            <article key={`${result.source}-${result.chunk_index}`} className="rounded-lg border border-slate-800 bg-slate-950 p-2">
              <p className="text-[10px] text-brand-300">{result.path} · {(result.relevance * 100).toFixed(0)}%</p>
              <p className="mt-1 whitespace-pre-wrap text-[11px] text-slate-300">{result.content}</p>
            </article>
          ))}
        </div>
      )}
    </section>
  );
};
