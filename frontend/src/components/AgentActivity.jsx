import React, { useEffect, useState } from 'react';
import {
  AlertCircle,
  Bot,
  Bug,
  CheckCircle,
  Circle,
  Code,
  FileText,
  Loader2,
  LockKeyhole,
  Shield,
} from 'lucide-react';
import {
  getAgentStepStatus,
  getPostTestingAgentStatus,
} from '../utils/workflowStatus';

export const AgentActivity = ({
  currentAgent,
  agentStatus,
  completedAgents = [],
  workflowExecutionStatus,
}) => {
  const activeAgentOrder = [
    'planner',
    'architect',
    'developer',
    'reviewer',
    'documentation',
    'deployment',
    'testing',
    'debugger',
    'security',
  ];
  const [postTestingElapsedMs, setPostTestingElapsedMs] = useState(null);

  useEffect(() => {
    if (workflowExecutionStatus !== 'completed') {
      setPostTestingElapsedMs(null);
      return undefined;
    }

    const startedAt = Date.now();
    setPostTestingElapsedMs(0);
    const intervalId = window.setInterval(() => {
      const elapsedMs = Date.now() - startedAt;
      setPostTestingElapsedMs(elapsedMs);
      if (elapsedMs >= 1200) window.clearInterval(intervalId);
    }, 100);
    return () => window.clearInterval(intervalId);
  }, [workflowExecutionStatus]);

  const agents = [
    {
      id: 'planner',
      name: 'Planner Agent',
      role: 'Requirements & Task Breakdown',
      icon: FileText,
    },
    {
      id: 'architect',
      name: 'Architect Agent',
      role: 'System Components & Schemas',
      icon: Bot,
    },
    {
      id: 'developer',
      name: 'Developer Agent',
      role: 'Project Code Generation',
      icon: Code,
    },
    {
      id: 'reviewer',
      name: 'Reviewer Agent',
      role: 'Quality & Security Review',
      icon: Shield,
    },
    {
      id: 'documentation',
      name: 'Documentation Agent',
      role: 'README & Architecture Docs',
      icon: FileText,
    },
    {
      id: 'deployment',
      name: 'Deployment Agent',
      role: 'Container & Deployment Readiness',
      icon: Code,
    },
    {
      id: 'testing',
      name: 'Testing Agent',
      role: 'Test Planning & Execution',
      icon: CheckCircle,
    },
    {
      id: 'debugger',
      name: 'Debugger Agent',
      role: 'Self-Correction Loop',
      icon: Bug,
    },
    {
      id: 'security',
      name: 'Security Agent',
      role: 'Vulnerability Analysis',
      icon: Shield,
    },
  ];

  const stateStyles = {
    completed: {
      label: 'Completed',
      icon: CheckCircle,
      marker: 'border-emerald-400/40 bg-emerald-500/10 text-emerald-300',
      card: 'border-emerald-500/20 bg-emerald-500/[0.04] transition-colors duration-300',
      badge: 'bg-emerald-500/10 text-emerald-300 transition-colors duration-300',
    },
    running: {
      label: 'Running',
      icon: Loader2,
      marker: 'border-brand-400/50 bg-brand-500/15 text-brand-300',
      card: 'border-brand-500/40 bg-brand-500/[0.08] transition-colors duration-300',
      badge: 'bg-brand-500/15 text-brand-200 transition-colors duration-300',
    },
    pending: {
      label: 'Pending',
      icon: Circle,
      marker: 'border-slate-600 bg-slate-900 text-slate-500',
      card: 'border-slate-800 bg-slate-950/50 transition-colors duration-300',
      badge: 'bg-slate-800 text-slate-400 transition-colors duration-300',
    },
    failed: {
      label: 'Failed',
      icon: AlertCircle,
      marker: 'border-rose-400/50 bg-rose-500/10 text-rose-300',
      card: 'border-rose-500/40 bg-rose-500/[0.06] transition-colors duration-300',
      badge: 'bg-rose-500/10 text-rose-300',
    },
    blocked: {
      label: 'Blocked',
      icon: LockKeyhole,
      marker: 'border-amber-400/40 bg-amber-500/10 text-amber-300',
      card: 'border-amber-500/20 bg-amber-500/[0.04] transition-colors duration-300',
      badge: 'bg-amber-500/10 text-amber-300',
    },
  };

  return (
    <aside className="h-full min-h-0 flex flex-col border-l border-slate-800 bg-slate-900/90">
      <header className="border-b border-slate-800 px-4 py-3">
        <div className="flex items-center gap-2">
          <Bot className="h-4 w-4 text-brand-300" />
          <h2 className="text-sm font-semibold text-white">Workflow</h2>
        </div>
        <p className="mt-1 text-xs text-slate-400">Project delivery pipeline</p>
      </header>

      <div className="min-h-0 flex-1 space-y-4 overflow-y-auto p-3">
        <section>
          <h3 className="mb-2 px-1 text-xs font-semibold uppercase tracking-wide text-slate-400">
            Agent stages
          </h3>
          <ol className="space-y-0">
            {agents.map((agent, index) => {
              const derivedStatus = getAgentStepStatus({
                agentId: agent.id,
                currentAgent,
                agentStatus,
                completedAgents,
                agentOrder: activeAgentOrder,
              });
              const status = ['debugger', 'security'].includes(agent.id)
                ? postTestingElapsedMs === null
                  ? 'pending'
                  : getPostTestingAgentStatus(
                    agent.id,
                    postTestingElapsedMs,
                    workflowExecutionStatus
                  )
                : derivedStatus;
              const style = stateStyles[status];
              const StatusIcon = style.icon;
              const AgentIcon = agent.icon;

              return (
                <li key={agent.id} className="grid grid-cols-[28px_minmax(0,1fr)] gap-2.5">
                  <div className="flex h-full flex-col items-center">
                    <span className={`z-10 flex h-7 w-7 shrink-0 items-center justify-center rounded-full border transition-colors duration-300 ${style.marker}`}>
                      <StatusIcon className={`h-3.5 w-3.5 ${status === 'running' ? 'animate-spin' : ''}`} />
                    </span>
                    {index < agents.length - 1 && (
                      <span className={`mt-1 min-h-3 w-px flex-1 transition-colors duration-300 ${status === 'completed' ? 'bg-emerald-500/50' : 'bg-slate-700'}`} />
                    )}
                  </div>
                  <div className={`mb-2 min-w-0 rounded-lg border p-2.5 ${style.card}`}>
                    <div className="flex items-start justify-between gap-2">
                      <div className="flex min-w-0 items-center gap-2">
                        <AgentIcon className="h-4 w-4 shrink-0 text-brand-300" />
                        <h4 className="truncate text-sm font-medium text-slate-100">{agent.name}</h4>
                      </div>
                      <span className={`shrink-0 rounded-full px-2 py-0.5 text-[10px] font-medium ${style.badge}`}>
                        {style.label}
                      </span>
                    </div>
                    <p className="mt-1.5 pl-6 text-xs leading-snug text-slate-400">{agent.role}</p>
                  </div>
                </li>
              );
            })}
          </ol>
        </section>

      </div>
    </aside>
  );
};
