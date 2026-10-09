import React from 'react';
import { Bot, Shield, Code, Bug, CheckCircle, Clock, FileText, Loader2, AlertCircle } from 'lucide-react';

export const AgentActivity = ({ currentAgent, agentStatus, agentMessages = [] }) => {
  const activeAgentOrder = ['planner', 'architect', 'developer', 'testing'];
  const currentAgentIndex = activeAgentOrder.indexOf(currentAgent);
  const agents = [
    {
      id: 'planner',
      name: 'Planner Agent',
      role: 'Requirements & Task Breakdown',
      icon: FileText,
      color: 'text-indigo-400',
      activeInPhase: true
    },
    {
      id: 'architect',
      name: 'Architect Agent',
      role: 'System Components & Schemas',
      icon: Bot,
      color: 'text-purple-400',
      activeInPhase: true
    },
    {
      id: 'developer',
      name: 'Developer Agent',
      role: 'Project Code Generation',
      icon: Code,
      color: 'text-blue-400',
      activeInPhase: true
    },
    {
      id: 'testing',
      name: 'Testing Agent',
      role: 'Test Planning & Execution',
      icon: CheckCircle,
      color: 'text-emerald-400',
      activeInPhase: true
    },
    {
      id: 'debugger',
      name: 'Debugger Agent',
      role: 'Self-Correction Loop',
      icon: Bug,
      color: 'text-rose-400',
      activeInPhase: false
    },
    {
      id: 'security',
      name: 'Security Agent',
      role: 'Vulnerability Analysis',
      icon: Shield,
      color: 'text-amber-400',
      activeInPhase: false
    },
    {
      id: 'documentation',
      name: 'Documentation Agent',
      role: 'System Architecture & Docs',
      icon: FileText,
      color: 'text-teal-400',
      activeInPhase: false
    },
  ];

  const getAgentStatePill = (agentId) => {
    if (agentStatus === 'running' && currentAgent === agentId) {
      return (
        <span className="inline-flex items-center gap-1 text-[10px] font-mono text-brand-400 bg-brand-500/10 px-2 py-0.5 rounded border border-brand-500/30 animate-pulse">
          <Loader2 className="w-2.5 h-2.5 animate-spin" />
          <span>Running...</span>
        </span>
      );
    }

    if (
      agentStatus === 'completed' &&
      activeAgentOrder.indexOf(agentId) !== -1 &&
      currentAgentIndex !== -1 &&
      activeAgentOrder.indexOf(agentId) <= currentAgentIndex
    ) {
      return (
        <span className="inline-flex items-center gap-1 text-[10px] font-mono text-emerald-400 bg-emerald-500/10 px-2 py-0.5 rounded border border-emerald-500/30">
          <CheckCircle className="w-2.5 h-2.5" />
          <span>Completed</span>
        </span>
      );
    }

    if (agentStatus === 'failed' && currentAgent === agentId) {
      return (
        <span className="inline-flex items-center gap-1 text-[10px] font-mono text-rose-400 bg-rose-500/10 px-2 py-0.5 rounded border border-rose-500/30">
          <AlertCircle className="w-2.5 h-2.5" />
          <span>Failed</span>
        </span>
      );
    }

    return (
      <span className="inline-flex items-center gap-1 text-[10px] font-mono text-slate-400 bg-slate-900 px-2 py-0.5 rounded border border-slate-800">
        <Clock className="w-2.5 h-2.5" />
        <span>Standby</span>
      </span>
    );
  };

  return (
    <div className="h-full min-h-0 flex flex-col bg-slate-900/90 border-l border-slate-800/80">
      
      {/* Header */}
      <div className="px-3 py-2.5 border-b border-slate-800 flex items-center justify-between">
        <div className="flex items-center gap-2">
          <Bot className="w-4 h-4 text-brand-400" />
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-400 font-mono">
            WORKFLOW
          </span>
        </div>

      </div>

      {/* Agents List */}
      <div className="p-3 flex-1 overflow-y-auto space-y-2">
        {agents.map((agent) => {
          const Icon = agent.icon;
          return (
            <div
              key={agent.id}
              className={`p-2.5 rounded-lg border transition-colors ${
                currentAgent === agent.id && agentStatus === 'running'
                  ? 'bg-brand-500/10 border-brand-500/40 shadow-sm'
                  : 'bg-slate-950/50 border-slate-800/60'
              }`}
            >
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-2.5">
                  <div className={`p-1.5 rounded bg-slate-900 ${agent.color}`}>
                    <Icon className="w-4 h-4" />
                  </div>
                  <div>
                    <h4 className="text-xs font-medium text-slate-200">{agent.name}</h4>
                    <p className="text-[10px] text-slate-400">{agent.role}</p>
                  </div>
                </div>

                {agent.activeInPhase ? (
                  getAgentStatePill(agent.id)
                ) : (
                  <span className="text-[10px] font-mono text-slate-400 bg-slate-900 px-2 py-0.5 rounded border border-slate-800">
                    {agent.id === 'debugger' ? 'Self-Correction' : agent.id === 'security' ? 'Security Analysis' : agent.id === 'documentation' ? 'Technical Documentation' : 'Later Phase'}
                  </span>
                )}
              </div>
            </div>
          );
        })}

        {/* Real-time Activity Messages Log */}
        {agentMessages.length > 0 && (
          <div className="mt-4 pt-3 border-t border-slate-800/80">
            <h4 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-2">
              Execution Log
            </h4>
            <div className="bg-slate-950 p-2.5 rounded-lg border border-slate-800 text-[11px] font-mono text-slate-300 space-y-1.5 max-h-40 overflow-y-auto">
              {agentMessages.map((msg, idx) => (
                <p key={idx} className="leading-tight text-slate-300">
                  {msg}
                </p>
              ))}
            </div>
          </div>
        )}
      </div>

    </div>
  );
};
