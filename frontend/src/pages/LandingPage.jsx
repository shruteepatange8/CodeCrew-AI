import React from 'react';
import { Link } from 'react-router-dom';
import { Terminal, ArrowRight, Bot, Cpu, ShieldCheck, Code2, Sparkles, CheckCircle2 } from 'lucide-react';

export const LandingPage = () => {
  return (
    <div className="min-h-[calc(100vh-4rem)] flex flex-col justify-between">
      {/* Hero Section */}
      <section className="relative pt-12 pb-20 overflow-hidden">
        {/* Glow Effects */}
        <div className="absolute top-1/4 left-1/2 -translate-x-1/2 -translate-y-1/2 w-96 h-96 bg-brand-500/10 blur-[120px] rounded-full pointer-events-none" />
        <div className="absolute top-1/3 left-1/3 w-64 h-64 bg-indigo-500/10 blur-[100px] rounded-full pointer-events-none" />

        <div className="max-w-6xl mx-auto px-4 sm:px-6 lg:px-8 relative z-10 text-center">
          
          {/* Tagline Badge */}
          <div className="inline-flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-slate-900 border border-slate-800 text-xs text-brand-400 font-mono mb-8 shadow-sm">
            <Sparkles className="w-3.5 h-3.5" />
            <span>Generative AI Multi-Agent Software Engineering Platform</span>
          </div>

          {/* Main Title */}
          <h1 className="text-4xl sm:text-6xl lg:text-7xl font-extrabold tracking-tight text-white mb-6 leading-tight">
            CodeCrew <span className="text-transparent bg-clip-text bg-gradient-to-r from-brand-400 via-indigo-400 to-purple-400">AI</span>
          </h1>

          {/* Short Project Description */}
          <p className="max-w-2xl mx-auto text-base sm:text-lg text-slate-300 mb-10 leading-relaxed font-normal">
            Transform natural language software requirements into production-ready software codebases using a specialized crew of AI software agents.
          </p>

          {/* Primary CTA Buttons */}
          <div className="flex flex-col sm:flex-row items-center justify-center gap-4">
            <Link
              to="/create"
              className="w-full sm:w-auto px-8 py-3.5 rounded-xl bg-gradient-to-r from-brand-600 to-indigo-600 hover:from-brand-500 hover:to-indigo-500 text-white font-semibold text-sm shadow-xl shadow-brand-600/25 flex items-center justify-center gap-2 transition-all hover:scale-[1.02]"
            >
              <span>Create Project</span>
              <ArrowRight className="w-4 h-4" />
            </Link>

            <Link
              to="/dashboard"
              className="w-full sm:w-auto px-8 py-3.5 rounded-xl bg-slate-900 hover:bg-slate-800 text-slate-200 border border-slate-800 hover:border-slate-700 font-semibold text-sm flex items-center justify-center gap-2 transition-all"
            >
              <Terminal className="w-4 h-4 text-slate-400" />
              <span>Explore Dashboard</span>
            </Link>
          </div>

        </div>
      </section>

      {/* Feature Highlights Grid */}
      <section className="py-12 bg-slate-900/40 border-t border-slate-800/60">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8">
          <div className="text-center mb-10">
            <h2 className="text-xs font-mono font-semibold uppercase tracking-wider text-brand-400 mb-2">
              Platform Features
            </h2>
            <p className="text-2xl font-bold text-white">Engineered for Automated Engineering</p>
          </div>

          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-6">
            
            <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 hover:border-slate-700 transition-colors">
              <div className="w-10 h-10 rounded-lg bg-purple-500/10 border border-purple-500/20 text-purple-400 flex items-center justify-center mb-4">
                <Bot className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-semibold text-white mb-2">Multi-Agent Crew</h3>
              <p className="text-xs text-slate-400 leading-relaxed">
                Specialized Architect, Developer, Tester, Debugger, and Security agents collaborating seamlessly.
              </p>
            </div>

            <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 hover:border-slate-700 transition-colors">
              <div className="w-10 h-10 rounded-lg bg-blue-500/10 border border-blue-500/20 text-blue-400 flex items-center justify-center mb-4">
                <Code2 className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-semibold text-white mb-2">Full-Stack Generation</h3>
              <p className="text-xs text-slate-400 leading-relaxed">
                Generates complete, multi-file web app structures with React, FastAPI, database models & tests.
              </p>
            </div>

            <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 hover:border-slate-700 transition-colors">
              <div className="w-10 h-10 rounded-lg bg-emerald-500/10 border border-emerald-500/20 text-emerald-400 flex items-center justify-center mb-4">
                <CheckCircle2 className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-semibold text-white mb-2">Automated Testing</h3>
              <p className="text-xs text-slate-400 leading-relaxed">
                Self-validating code generation pipeline with automated unit testing and synthetic validation.
              </p>
            </div>

            <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-6 hover:border-slate-700 transition-colors">
              <div className="w-10 h-10 rounded-lg bg-amber-500/10 border border-amber-500/20 text-amber-400 flex items-center justify-center mb-4">
                <ShieldCheck className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-semibold text-white mb-2">Security Auditing</h3>
              <p className="text-xs text-slate-400 leading-relaxed">
                Built-in security analysis scanning generated code for common vulnerabilities before deployment.
              </p>
            </div>

          </div>
        </div>
      </section>

    </div>
  );
};
