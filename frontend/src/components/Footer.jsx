import React from 'react';

export const Footer = () => {
  return (
    <footer className="border-t border-slate-800/60 bg-slate-950 py-6 mt-auto">
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
        <div className="flex flex-col sm:flex-row items-center justify-between gap-4 text-xs text-slate-400">
          <div className="flex items-center gap-2">
            <span className="font-semibold text-slate-300">CodeCrew AI</span>
            <span>—</span>
            <span>Phase 1: Foundation Setup</span>
          </div>

          <div className="flex items-center gap-4 font-mono text-[11px]">
            <span className="text-slate-400">Frontend: React + Vite + Tailwind</span>
            <span className="text-slate-400">Backend: FastAPI + SQLAlchemy</span>
          </div>

          <div className="text-slate-400 text-[11px]">
            Ready for Multi-Agent Integration (Phase 2+)
          </div>
        </div>
      </div>
    </footer>
  );
};
