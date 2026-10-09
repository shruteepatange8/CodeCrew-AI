import React from 'react';
import { Network, Database, Globe, FolderTree, Cpu, CheckCircle2 } from 'lucide-react';

export const ArchitectureView = ({ architecture }) => {
  if (!architecture) {
    return (
      <div className="h-full flex items-center justify-center p-8 text-center text-slate-400">
        <div>
          <Network className="w-10 h-10 text-slate-400 mx-auto mb-3" />
          <p className="text-sm font-semibold text-slate-300">No Architecture Design Generated Yet</p>
          <p className="text-xs text-slate-400 mt-1 max-w-sm">
            Run AI Analysis to allow the Architect Agent to design components, database schemas, and REST endpoints.
          </p>
        </div>
      </div>
    );
  }

  const getMethodBadge = (method) => {
    switch (method?.toUpperCase()) {
      case 'GET':
        return 'bg-emerald-500/10 text-emerald-400 border-emerald-500/30';
      case 'POST':
        return 'bg-blue-500/10 text-blue-400 border-blue-500/30';
      case 'PUT':
        return 'bg-amber-500/10 text-amber-400 border-amber-500/30';
      case 'DELETE':
        return 'bg-rose-500/10 text-rose-400 border-rose-500/30';
      default:
        return 'bg-slate-500/10 text-slate-400 border-slate-500/30';
    }
  };

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-slate-950 font-sans">
      
      {/* Architecture Executive Summary */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5">
        <div className="flex items-center gap-2 mb-2">
          <Network className="w-4 h-4 text-purple-400" />
          <h2 className="text-xs font-mono font-semibold uppercase tracking-wider text-purple-400">
            System Architecture Overview
          </h2>
        </div>
        <p className="text-xs sm:text-sm text-slate-200 leading-relaxed">
          {architecture.architecture_summary}
        </p>
      </div>

      {/* System Components */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <Cpu className="w-4 h-4 text-blue-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            System Components ({architecture.components?.length || 0})
          </h3>
        </div>

        <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
          {architecture.components?.map((comp, idx) => (
            <div key={idx} className="bg-slate-900/60 border border-slate-800 rounded-xl p-4">
              <div className="flex items-center justify-between gap-2 mb-2">
                <h4 className="text-xs font-bold text-white font-mono">{comp.name}</h4>
                <span className="text-[10px] font-mono bg-blue-500/10 text-blue-400 px-2 py-0.5 rounded border border-blue-500/20">
                  {comp.technology}
                </span>
              </div>
              <p className="text-xs text-slate-300 leading-relaxed">{comp.description}</p>
            </div>
          ))}
        </div>
      </div>

      {/* Database Schema Models */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <Database className="w-4 h-4 text-amber-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Database Models & Schema ({architecture.data_models?.length || 0})
          </h3>
        </div>

        <div className="space-y-4">
          {architecture.data_models?.map((entity, idx) => (
            <div key={idx} className="bg-slate-900/60 border border-slate-800 rounded-xl p-4">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                  <span className="w-2 h-2 rounded-full bg-amber-400" />
                  <h4 className="text-xs font-bold text-white font-mono">{entity.name}</h4>
                </div>
                <p className="text-[11px] text-slate-400 italic">{entity.description}</p>
              </div>

              {/* Fields Table */}
              <div className="overflow-x-auto my-3">
                <table className="w-full text-left text-[11px] font-mono">
                  <thead className="bg-slate-950 text-slate-400 border-b border-slate-800">
                    <tr>
                      <th className="py-1.5 px-3">Field Name</th>
                      <th className="py-1.5 px-3">Data Type</th>
                      <th className="py-1.5 px-3">Constraints</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-800/60 text-slate-300">
                    {entity.fields?.map((field, fIdx) => (
                      <tr key={fIdx} className="hover:bg-slate-900/40">
                        <td className="py-1.5 px-3 font-semibold text-brand-300">{field.name}</td>
                        <td className="py-1.5 px-3 text-slate-300">{field.type}</td>
                        <td className="py-1.5 px-3 text-slate-400">{field.constraints}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              {/* Relationships */}
              {entity.relationships && entity.relationships.length > 0 && (
                <div className="text-[11px] text-slate-400 font-mono pt-2 border-t border-slate-800/60">
                  <span className="text-slate-400 font-semibold">Relationships: </span>
                  {entity.relationships.join(', ')}
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* REST API Endpoints */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <Globe className="w-4 h-4 text-emerald-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            REST API Endpoint Specifications ({architecture.api_endpoints?.length || 0})
          </h3>
        </div>

        <div className="overflow-x-auto bg-slate-900/60 border border-slate-800 rounded-xl">
          <table className="w-full text-left text-xs font-mono">
            <thead className="bg-slate-950 text-slate-400 border-b border-slate-800">
              <tr>
                <th className="py-2.5 px-4">Method</th>
                <th className="py-2.5 px-4">Endpoint Path</th>
                <th className="py-2.5 px-4">Summary</th>
                <th className="py-2.5 px-4">Response</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-800/60 text-slate-300">
              {architecture.api_endpoints?.map((api, idx) => (
                <tr key={idx} className="hover:bg-slate-900/40">
                  <td className="py-2.5 px-4">
                    <span className={`px-2 py-0.5 rounded text-[10px] font-bold border ${getMethodBadge(api.method)}`}>
                      {api.method}
                    </span>
                  </td>
                  <td className="py-2.5 px-4 text-brand-300 font-semibold">{api.path}</td>
                  <td className="py-2.5 px-4 text-slate-300 text-[11px]">{api.summary}</td>
                  <td className="py-2.5 px-4 text-slate-400 text-[11px]">{api.response_model}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      {/* Proposed Project Structure Tree */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <FolderTree className="w-4 h-4 text-indigo-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Proposed Directory Structure Tree
          </h3>
        </div>

        <div className="bg-slate-950 border border-slate-800 rounded-xl p-4 font-mono text-xs text-slate-300 leading-relaxed overflow-x-auto">
          {architecture.project_structure?.map((item, idx) => (
            <div key={idx} className="whitespace-pre">
              {item}
            </div>
          ))}
        </div>
      </div>

      {/* Technology Rationale */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <CheckCircle2 className="w-4 h-4 text-emerald-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Technology Stack Rationale
          </h3>
        </div>

        <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4 space-y-2">
          {architecture.technology_decisions?.map((decision, idx) => (
            <div key={idx} className="flex items-start gap-2 text-xs text-slate-300">
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400 mt-1.5 shrink-0" />
              <span>{decision}</span>
            </div>
          ))}
        </div>
      </div>

    </div>
  );
};
