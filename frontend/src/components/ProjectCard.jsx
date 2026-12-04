import React from 'react';
import { Link } from 'react-router-dom';
import { FolderGit2, ArrowRight, Layers, Clock, Trash2 } from 'lucide-react';
import { StatusBadge } from './StatusBadge';
import { formatDate } from '../utils/formatters';

export const ProjectCard = ({ project, onDelete }) => {
  return (
    <article className="group relative flex min-h-64 flex-col justify-between rounded-xl border border-slate-800 bg-slate-900/80 p-5 transition-all duration-200 hover:border-brand-500/50 hover:bg-slate-900 hover:shadow-lg hover:shadow-brand-500/5">
      <div>
        <div className="mb-4 flex items-start justify-between gap-3">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-lg border border-slate-700 bg-slate-800 text-brand-300 transition-colors group-hover:border-brand-500/40">
              <FolderGit2 className="h-5 w-5" />
            </div>
            <div className="min-w-0">
              <h3 className="line-clamp-1 text-base font-semibold text-white transition-colors group-hover:text-brand-200">
                {project.name}
              </h3>
              <p className="mt-1 truncate font-mono text-[11px] text-slate-500">ID {project.id.slice(0, 8)}</p>
            </div>
          </div>
          <StatusBadge status={project.status} />
        </div>

        <p className="mb-5 line-clamp-2 text-sm leading-relaxed text-slate-300">
          {project.description || project.requirement}
        </p>

        <div className="mb-4 flex items-center gap-2 text-xs text-slate-400">
          <Layers className="h-3.5 w-3.5 shrink-0 text-brand-300" />
          <span className="truncate rounded-md border border-slate-800 bg-slate-950 px-2.5 py-1.5 font-mono text-xs text-slate-300">
            {project.technology_stack || 'React, FastAPI, PostgreSQL'}
          </span>
        </div>
      </div>

      <div className="flex items-center justify-between gap-2 border-t border-slate-800 pt-3 text-xs">
        <div className="flex min-w-0 items-center gap-1.5 font-mono text-[11px] text-slate-400">
          <Clock className="h-3 w-3 shrink-0 text-slate-500" />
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
              className="rounded-lg p-2 text-slate-400 transition-colors hover:bg-rose-500/10 hover:text-rose-300"
              title="Delete Project"
              aria-label={`Delete ${project.name}`}
            >
              <Trash2 className="h-4 w-4" />
            </button>
          )}

          <Link
            to={`/workspace/${project.id}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-brand-500/30 bg-brand-500/10 px-3 py-2 text-xs font-medium text-brand-200 transition-colors hover:bg-brand-500/20"
          >
            <span>Open workspace</span>
            <ArrowRight className="h-3.5 w-3.5 transition-transform group-hover:translate-x-0.5" />
          </Link>
        </div>
      </div>
    </article>
  );
};
