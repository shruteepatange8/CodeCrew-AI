import React from 'react';
import { Link } from 'react-router-dom';
import { FolderGit2, ArrowRight, Layers, Clock, Trash2 } from 'lucide-react';
import { StatusBadge } from './StatusBadge';
import { formatDate } from '../utils/formatters';

export const ProjectCard = ({ project, onDelete }) => {
  return (
    <div className="group relative bg-slate-900/60 hover:bg-slate-900 border border-slate-800 hover:border-brand-500/50 rounded-xl p-5 transition-all duration-200 flex flex-col justify-between hover:shadow-lg hover:shadow-brand-500/5">
      <div>
        {/* Top Header */}
        <div className="flex items-start justify-between gap-3 mb-3">
          <div className="flex items-center gap-3">
            <div className="w-10 h-10 rounded-lg bg-slate-800 border border-slate-700/80 flex items-center justify-center text-brand-400 group-hover:text-brand-300 group-hover:border-brand-500/40 transition-colors">
              <FolderGit2 className="w-5 h-5" />
            </div>
            <div>
              <h3 className="font-semibold text-white text-base group-hover:text-brand-300 transition-colors line-clamp-1">
                {project.name}
              </h3>
              <p className="text-xs text-slate-400 font-mono">ID: {project.id.slice(0, 8)}...</p>
            </div>
          </div>
          <StatusBadge status={project.status} />
        </div>

        {/* Description */}
        <p className="text-xs text-slate-300 mb-4 line-clamp-2 leading-relaxed">
          {project.description || project.requirement}
        </p>

        {/* Tech Stack */}
        <div className="flex items-center gap-1.5 mb-4 text-xs text-slate-400">
          <Layers className="w-3.5 h-3.5 text-slate-400 shrink-0" />
          <span className="font-mono text-[11px] truncate bg-slate-950 px-2 py-1 rounded border border-slate-800/80 text-slate-300">
            {project.technology_stack || 'React, FastAPI, PostgreSQL'}
          </span>
        </div>
      </div>

      {/* Footer / Actions */}
      <div className="pt-3 border-t border-slate-800/80 flex items-center justify-between text-xs">
        <div className="flex items-center gap-1.5 text-slate-400 font-mono text-[11px]">
          <Clock className="w-3 h-3 text-slate-400" />
          <span>{formatDate(project.created_at)}</span>
        </div>

        <div className="flex items-center gap-2">
          {onDelete && (
            <button
              onClick={(e) => {
                e.preventDefault();
                e.stopPropagation();
                if (window.confirm(`Are you sure you want to delete '${project.name}'?`)) {
                  onDelete(project.id);
                }
              }}
              className="p-1.5 rounded text-slate-400 hover:text-rose-400 hover:bg-rose-500/10 transition-colors"
              title="Delete Project"
            >
              <Trash2 className="w-3.5 h-3.5" />
            </button>
          )}

          <Link
            to={`/workspace/${project.id}`}
            className="flex items-center gap-1 font-medium text-brand-400 hover:text-brand-300 transition-colors text-xs"
          >
            <span>Open Workspace</span>
            <ArrowRight className="w-3.5 h-3.5 group-hover:translate-x-1 transition-transform" />
          </Link>
        </div>
      </div>
    </div>
  );
};
