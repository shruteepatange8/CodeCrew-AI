import React from 'react';
import { ListTodo, CheckSquare, Layers, Cpu, AlertCircle, ArrowRight } from 'lucide-react';

export const ProjectPlanView = ({ plan }) => {
  if (!plan) {
    return (
      <div className="h-full flex items-center justify-center p-8 text-center text-slate-400">
        <div>
          <ListTodo className="w-10 h-10 text-slate-400 mx-auto mb-3" />
          <p className="text-sm font-semibold text-slate-300">No Project Plan Generated Yet</p>
          <p className="text-xs text-slate-400 mt-1 max-w-sm">
            Click "Run AI Analysis" to trigger the Planner Agent to break down requirements into development tasks.
          </p>
        </div>
      </div>
    );
  }

  const getPriorityBadge = (priority) => {
    switch (priority?.toLowerCase()) {
      case 'high':
        return 'bg-rose-500/10 text-rose-400 border-rose-500/30';
      case 'medium':
        return 'bg-amber-500/10 text-amber-400 border-amber-500/30';
      default:
        return 'bg-slate-500/10 text-slate-400 border-slate-500/30';
    }
  };

  return (
    <div className="h-full overflow-y-auto p-6 space-y-6 bg-slate-950 font-sans">
      
      {/* Executive Summary Header */}
      <div className="bg-slate-900/90 border border-slate-800 rounded-xl p-5">
        <div className="flex items-center gap-2 mb-2">
          <ListTodo className="w-4 h-4 text-brand-400" />
          <h2 className="text-xs font-mono font-semibold uppercase tracking-wider text-brand-400">
            Project Overview & Plan
          </h2>
        </div>
        <p className="text-xs sm:text-sm text-slate-200 leading-relaxed">
          {plan.project_summary}
        </p>
      </div>

      {/* Functional Modules Section */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <Layers className="w-4 h-4 text-indigo-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Functional Modules ({plan.functional_modules?.length || 0})
          </h3>
        </div>
        <div className="flex flex-wrap gap-2">
          {plan.functional_modules?.map((module, idx) => (
            <span
              key={idx}
              className="inline-flex items-center gap-1.5 px-3 py-1 rounded-lg bg-indigo-500/10 border border-indigo-500/20 text-indigo-300 text-xs font-medium"
            >
              <span className="w-1.5 h-1.5 rounded-full bg-indigo-400" />
              {module}
            </span>
          ))}
        </div>
      </div>

      {/* Development Tasks Grid/Table */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <CheckSquare className="w-4 h-4 text-emerald-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Development Tasks ({plan.development_tasks?.length || 0})
          </h3>
        </div>

        <div className="space-y-3">
          {plan.development_tasks?.map((task) => (
            <div
              key={task.id}
              className="bg-slate-900/60 hover:bg-slate-900 border border-slate-800 rounded-xl p-4 transition-colors"
            >
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 mb-2">
                <div className="flex items-center gap-2.5">
                  <span className="font-mono text-xs font-bold text-brand-400 bg-slate-950 px-2 py-0.5 rounded border border-slate-800">
                    {task.id}
                  </span>
                  <h4 className="text-xs sm:text-sm font-semibold text-white">{task.title}</h4>
                </div>

                <span className={`self-start sm:self-auto text-[11px] font-mono px-2.5 py-0.5 rounded-full border uppercase tracking-wider ${getPriorityBadge(task.priority)}`}>
                  {task.priority} Priority
                </span>
              </div>

              <p className="text-xs text-slate-300 mb-3 leading-relaxed">
                {task.description}
              </p>

              {task.dependencies && task.dependencies.length > 0 && (
                <div className="flex items-center gap-2 pt-2 border-t border-slate-800/60 text-[11px] text-slate-400 font-mono">
                  <span className="text-slate-400">Depends on:</span>
                  <div className="flex flex-wrap gap-1">
                    {task.dependencies.map((dep, idx) => (
                      <span key={idx} className="bg-slate-950 px-1.5 py-0.5 rounded text-amber-400 border border-slate-800">
                        {dep}
                      </span>
                    ))}
                  </div>
                </div>
              )}
            </div>
          ))}
        </div>
      </div>

      {/* Technical Requirements List */}
      <div>
        <div className="flex items-center gap-2 mb-3">
          <Cpu className="w-4 h-4 text-amber-400" />
          <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
            Technical Constraints & Requirements
          </h3>
        </div>

        <div className="bg-slate-900/60 border border-slate-800 rounded-xl p-4">
          <ul className="space-y-2">
            {plan.technical_requirements?.map((req, idx) => (
              <li key={idx} className="flex items-start gap-2 text-xs text-slate-300">
                <ArrowRight className="w-3.5 h-3.5 text-amber-400 mt-0.5 shrink-0" />
                <span>{req}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>

    </div>
  );
};
