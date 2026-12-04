import React, { useMemo } from 'react';
import { Code2, Info } from 'lucide-react';

export const CodeEditor = ({
  activeFile,
  fileContent,
  fileName,
  loading = false,
  error = null,
  hasFile = Boolean(activeFile)
}) => {
  const resolvedContent = typeof fileContent === 'string' ? fileContent : '';

  const lines = useMemo(() => resolvedContent.split('\n'), [resolvedContent]);
  const displayName = fileName || activeFile || 'generated-file';

  return (
    <div className="h-full flex flex-col bg-slate-950">
      <div className="px-4 py-2 bg-slate-900 border-b border-slate-800 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <div className="flex items-center gap-1.5 px-3 py-1 bg-slate-950 border border-slate-800 rounded-t text-xs font-mono text-brand-400">
            <Code2 className="w-3.5 h-3.5" />
            <span>{displayName}</span>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <span className="text-[11px] font-mono text-slate-400 flex items-center gap-1 bg-amber-500/10 text-amber-400 px-2 py-0.5 rounded border border-amber-500/20">
            <Info className="w-3 h-3" />
            <span>Generated Code</span>
          </span>
        </div>
      </div>

      <div className="flex-1 overflow-auto p-4 font-mono text-xs leading-relaxed text-slate-300">
        {loading ? (
          <div role="status" className="text-slate-400">Loading file content...</div>
        ) : error ? (
          <div role="alert" className="text-rose-300">{error}</div>
        ) : !hasFile ? (
          <div className="text-slate-500">No generated files are available yet.</div>
        ) : resolvedContent.length === 0 ? (
          <div className="text-slate-500">This file is empty.</div>
        ) : (
          <table className="w-full border-collapse">
            <tbody>
              {lines.map((line, idx) => (
                <tr key={idx} className="hover:bg-slate-900/50">
                  <td className="w-10 text-right pr-4 select-none text-slate-400 border-r border-slate-800/60 font-mono text-[11px]">
                    {idx + 1}
                  </td>
                  <td className="pl-4 whitespace-pre">
                    <span className={line.startsWith('#') || line.startsWith('//') ? 'text-slate-400 italic' : ''}>
                      {line}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
};
