import React, { useState } from 'react';
import { Link } from 'react-router-dom';
import { Plus, Search, FolderGit2, RefreshCw, AlertCircle, Activity, FileText, CheckCircle2 } from 'lucide-react';
import { useProjects } from '../hooks/useProjects';
import { ProjectCard } from '../components/ProjectCard';
import { LoadingSpinner } from '../components/LoadingSpinner';
import { getStatusConfig } from '../utils/formatters';

export const Dashboard = () => {
  const { projects, loading, error, fetchProjects, deleteProject } = useProjects();
  const [searchQuery, setSearchQuery] = useState('');
  const [filterStatus, setFilterStatus] = useState('all');
  const activeStatuses = new Set(['queued', 'planning', 'developing', 'in_progress']);

  const filteredProjects = projects.filter((project) => {
    const status = project.status?.toLowerCase() || '';
    const matchesSearch =
      project.name.toLowerCase().includes(searchQuery.toLowerCase()) ||
      (project.requirement || '').toLowerCase().includes(searchQuery.toLowerCase());
    
    const matchesStatus =
      filterStatus === 'all' || status === filterStatus;

    return matchesSearch && matchesStatus;
  });
  const statusFilters = Array.from(new Set(
    projects.map((project) => project.status?.toLowerCase()).filter(Boolean)
  )).sort();
  const metrics = [
    { label: 'Total Projects', value: projects.length, icon: FolderGit2, tone: 'neutral' },
    {
      label: 'Active Projects',
      value: projects.filter((project) => activeStatuses.has(project.status?.toLowerCase())).length,
      icon: Activity,
      tone: 'brand',
    },
    {
      label: 'Drafts',
      value: projects.filter((project) => project.status?.toLowerCase() === 'draft').length,
      icon: FileText,
      tone: 'amber',
    },
    {
      label: 'Completed',
      value: projects.filter((project) => project.status?.toLowerCase() === 'completed').length,
      icon: CheckCircle2,
      tone: 'emerald',
    },
  ];
  const metricTones = {
    neutral: { icon: 'bg-slate-800 text-slate-300', value: 'text-white' },
    brand: { icon: 'bg-brand-500/10 text-brand-300', value: 'text-brand-300' },
    amber: { icon: 'bg-amber-500/10 text-amber-300', value: 'text-amber-300' },
    emerald: { icon: 'bg-emerald-500/10 text-emerald-300', value: 'text-emerald-300' },
  };
  const hasFilters = searchQuery.length > 0 || filterStatus !== 'all';

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 space-y-8">
      
      {/* Header Banner */}
      <div className="flex flex-col md:flex-row md:items-center md:justify-between gap-4 bg-slate-900/80 border border-slate-800 rounded-2xl p-6 relative overflow-hidden">
        <div className="absolute right-0 top-0 w-64 h-full bg-gradient-to-l from-brand-500/10 to-transparent pointer-events-none" />

        <div>
          <h1 className="text-2xl font-bold text-white mb-1">Projects Dashboard</h1>
          <p className="text-xs text-slate-400">
            Manage your AI-engineered software projects and workspace environments.
          </p>
        </div>

        <div className="flex items-center gap-3">
          <button
            onClick={fetchProjects}
            className="p-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 text-xs flex items-center gap-2 border border-slate-700 transition-colors"
            title="Refresh list"
          >
            <RefreshCw className={`w-4 h-4 ${loading ? 'animate-spin' : ''}`} />
            <span className="hidden sm:inline">Refresh</span>
          </button>

          <Link
            to="/create"
            className="px-4 py-2.5 rounded-xl bg-brand-600 hover:bg-brand-500 text-white font-medium text-xs sm:text-sm flex items-center gap-2 shadow-lg shadow-brand-600/25 transition-all"
          >
            <Plus className="w-4 h-4" />
            <span>Create New Project</span>
          </Link>
        </div>
      </div>

      {/* Metrics Row */}
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-3">
        {metrics.map(({ label, value, icon: Icon, tone }) => (
          <div key={label} className="rounded-xl border border-slate-800 bg-slate-900/80 p-4 sm:p-5">
            <div className="flex items-center justify-between gap-3">
              <p className="text-sm font-medium text-slate-300">{label}</p>
              <span className={`flex h-9 w-9 shrink-0 items-center justify-center rounded-lg ${metricTones[tone].icon}`}>
                <Icon className="h-4 w-4" />
              </span>
            </div>
            <p className={`mt-3 text-3xl font-semibold tracking-tight ${metricTones[tone].value}`}>
              {value}
            </p>
          </div>
        ))}
      </div>

      {/* Filters & Search */}
      <div className="flex flex-col sm:flex-row items-center justify-between gap-4">
        <div className="relative w-full sm:w-80">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
          <input
            type="text"
            placeholder="Search projects..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full bg-slate-900/80 border border-slate-800 focus:border-brand-500/50 rounded-xl pl-9 pr-4 py-2 text-xs text-white placeholder-slate-400 focus:outline-none transition-colors"
          />
        </div>

        <div className="flex items-center gap-2 w-full sm:w-auto overflow-x-auto pb-1 sm:pb-0">
          {['all', ...statusFilters].map((status) => {
            const config = status === 'all' ? null : getStatusConfig(status);
            return (
              <button
                key={status}
                onClick={() => setFilterStatus(status)}
                className={`rounded-lg border px-3 py-1.5 text-xs font-medium transition-colors whitespace-nowrap ${
                  filterStatus === status
                    ? status === 'all'
                      ? 'border-brand-500/40 bg-brand-500/10 text-brand-200'
                      : `${config.bg} ${config.text} ${config.border}`
                    : 'border-transparent text-slate-400 hover:border-slate-800 hover:bg-slate-900 hover:text-slate-200'
                }`}
              >
                {config?.label || 'All projects'}
              </button>
            );
          })}
        </div>
      </div>

      {/* Error state alert */}
      {error && (
        <div className="bg-rose-500/10 border border-rose-500/30 rounded-xl p-4 text-rose-300 text-xs flex items-center gap-3">
          <AlertCircle className="w-5 h-5 shrink-0" />
          <div>
            <p className="font-semibold">Backend Communication Error</p>
            <p className="text-rose-400/90">{error}</p>
          </div>
        </div>
      )}

      {/* Projects Grid */}
      {loading ? (
        <LoadingSpinner label="Fetching projects..." />
      ) : filteredProjects.length > 0 ? (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
          {filteredProjects.map((project) => (
            <ProjectCard
              key={project.id}
              project={project}
              onDelete={deleteProject}
            />
          ))}
        </div>
      ) : (
        <div className="bg-slate-900/40 border border-dashed border-slate-800 rounded-2xl p-12 text-center">
          <div className="w-12 h-12 rounded-xl bg-slate-800/80 text-slate-400 flex items-center justify-center mx-auto mb-4">
            <FolderGit2 className="w-6 h-6" />
          </div>
          <h3 className="text-sm font-semibold text-white mb-1">
            {hasFilters ? 'No matching projects' : 'No projects yet'}
          </h3>
          <p className="text-xs text-slate-400 mb-6 max-w-sm mx-auto">
            {hasFilters
              ? 'Try another search or clear the selected status filter.'
              : 'Create your first project requirement to start building with CodeCrew AI.'}
          </p>
          <div className="flex items-center justify-center gap-3">
            {hasFilters && (
              <button
                type="button"
                onClick={() => {
                  setSearchQuery('');
                  setFilterStatus('all');
                }}
                className="rounded-lg border border-slate-700 px-4 py-2 text-xs font-medium text-slate-300 hover:bg-slate-800"
              >
                Clear filters
              </button>
            )}
            <Link
              to="/create"
              className="inline-flex items-center gap-2 rounded-lg bg-brand-500 px-4 py-2 text-xs font-medium text-white transition-colors hover:bg-brand-400"
            >
              <Plus className="w-4 h-4" />
              <span>Create New Project</span>
            </Link>
          </div>
        </div>
      )}

    </div>
  );
};
