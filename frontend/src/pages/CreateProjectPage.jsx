import React, { useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sparkles, ArrowRight, Layers, FileText, CheckCircle2, AlertCircle, HelpCircle } from 'lucide-react';
import { useProjects } from '../hooks/useProjects';

const EXAMPLE_REQUIREMENT = "Create a Student Management System with authentication, student CRUD, attendance tracking and an admin dashboard.";

export const CreateProjectPage = () => {
  const navigate = useNavigate();
  const { createProject } = useProjects();

  const [formData, setFormData] = useState({
    name: '',
    description: '',
    requirement: '',
    technology_stack: 'React, FastAPI, PostgreSQL',
  });

  const [submitting, setSubmitting] = useState(false);
  const [successMessage, setSuccessMessage] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);

  const handleChange = (e) => {
    const { name, value } = e.target;
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const handleFillExample = () => {
    setFormData({
      name: 'Student Management System',
      description: 'Full-stack platform for school administration, attendance, and student performance tracking.',
      requirement: EXAMPLE_REQUIREMENT,
      technology_stack: 'React, FastAPI, PostgreSQL',
    });
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    setSubmitting(true);
    setSuccessMessage(null);
    setErrorMessage(null);

    try {
      const created = await createProject(formData);
      console.log('Project created response:', created);
      setSuccessMessage(`Project '${created.name}' created successfully! Redirecting to Workspace...`);
      setTimeout(() => {
        console.log('Navigating to workspace with id:', created.id);
        navigate(`/workspace/${created.id}`);
      }, 1200);
    } catch (err) {
      setErrorMessage(err.message || 'Failed to submit requirement to backend API.');
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="max-w-4xl mx-auto px-4 sm:px-6 lg:px-8 py-8">
      
      {/* Header */}
      <div className="mb-8">
        <div className="flex items-center gap-2 text-xs font-mono text-brand-400 mb-2">
          <Sparkles className="w-3.5 h-3.5" />
          <span>New Project Requirements</span>
        </div>
        <h1 className="text-3xl font-bold text-white mb-2">Create Software Project</h1>
        <p className="text-xs sm:text-sm text-slate-400">
          Enter your software requirements in natural language. CodeCrew AI will store your project specifications ready for agent orchestration.
        </p>
      </div>

      {/* Success Notification */}
      {successMessage && (
        <div className="mb-6 p-4 rounded-xl bg-emerald-500/10 border border-emerald-500/30 text-emerald-300 text-xs flex items-center gap-3 animate-fade-in">
          <CheckCircle2 className="w-5 h-5 text-emerald-400 shrink-0" />
          <span className="font-medium">{successMessage}</span>
        </div>
      )}

      {/* Error Notification */}
      {errorMessage && (
        <div className="mb-6 p-4 rounded-xl bg-rose-500/10 border border-rose-500/30 text-rose-300 text-xs flex items-center gap-3">
          <AlertCircle className="w-5 h-5 text-rose-400 shrink-0" />
          <span className="font-medium">{errorMessage}</span>
        </div>
      )}

      {/* Main Form */}
      <form onSubmit={handleSubmit} className="bg-slate-900/80 border border-slate-800 rounded-2xl p-6 sm:p-8 space-y-6 shadow-xl">
        
        {/* Project Name */}
        <div>
          <label className="block text-xs font-medium text-slate-200 mb-2">
            Project Name <span className="text-rose-400">*</span>
          </label>
          <input
            type="text"
            name="name"
            required
            value={formData.name}
            onChange={handleChange}
            placeholder="e.g. Student Management System"
            className="w-full bg-slate-950 border border-slate-800 focus:border-brand-500 rounded-xl px-4 py-2.5 text-xs sm:text-sm text-white placeholder-slate-400 focus:outline-none transition-colors"
          />
        </div>

        {/* Short Description */}
        <div>
          <label className="block text-xs font-medium text-slate-200 mb-2">
            Project Description (Optional)
          </label>
          <input
            type="text"
            name="description"
            value={formData.description}
            onChange={handleChange}
            placeholder="Brief overview of the project objectives"
            className="w-full bg-slate-950 border border-slate-800 focus:border-brand-500 rounded-xl px-4 py-2.5 text-xs sm:text-sm text-white placeholder-slate-400 focus:outline-none transition-colors"
          />
        </div>

        {/* Software Requirement TextArea */}
        <div>
          <div className="flex items-center justify-between mb-2">
            <label className="block text-xs font-medium text-slate-200">
              Software Requirement Prompt <span className="text-rose-400">*</span>
            </label>
            <button
              type="button"
              onClick={handleFillExample}
              className="text-[11px] font-mono text-brand-400 hover:text-brand-300 flex items-center gap-1 bg-brand-500/10 px-2.5 py-1 rounded-md border border-brand-500/20 transition-colors"
            >
              <FileText className="w-3 h-3" />
              <span>Fill Example Requirement</span>
            </button>
          </div>
          <textarea
            name="requirement"
            required
            rows={5}
            value={formData.requirement}
            onChange={handleChange}
            placeholder="Describe your functional specifications, user roles, API requirements, and key features..."
            className="w-full bg-slate-950 border border-slate-800 focus:border-brand-500 rounded-xl p-4 text-xs sm:text-sm text-white placeholder-slate-400 focus:outline-none transition-colors leading-relaxed font-mono"
          />
          <p className="mt-1.5 text-[11px] text-slate-400 flex items-center gap-1">
            <HelpCircle className="w-3 h-3" />
            <span>Be as descriptive as possible. Future AI agent crews will parse this prompt to generate code.</span>
          </p>
        </div>

        {/* Technology Stack Selection */}
        <div>
          <label className="block text-xs font-medium text-slate-200 mb-2">
            Technology Stack
          </label>
          <div className="relative">
            <Layers className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              type="text"
              name="technology_stack"
              value={formData.technology_stack}
              onChange={handleChange}
              placeholder="e.g. React, FastAPI, PostgreSQL"
              className="w-full bg-slate-950 border border-slate-800 focus:border-brand-500 rounded-xl pl-10 pr-4 py-2.5 text-xs sm:text-sm text-white placeholder-slate-400 focus:outline-none transition-colors font-mono"
            />
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            {['React, FastAPI, PostgreSQL', 'Next.js, Express, MongoDB', 'Vue.js, Django, Postgres'].map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setFormData((prev) => ({ ...prev, technology_stack: preset }))}
                className="text-[11px] font-mono bg-slate-800 hover:bg-slate-700 text-slate-300 px-2.5 py-1 rounded border border-slate-700 transition-colors"
              >
                {preset}
              </button>
            ))}
          </div>
        </div>

        {/* Submit Actions */}
        <div className="pt-4 border-t border-slate-800/80 flex items-center justify-between">
          <button
            type="button"
            onClick={() => navigate('/dashboard')}
            className="px-4 py-2.5 rounded-xl bg-slate-800 hover:bg-slate-700 text-slate-300 font-medium text-xs sm:text-sm transition-colors"
          >
            Cancel
          </button>

          <button
            type="submit"
            disabled={submitting}
            className="px-6 py-2.5 rounded-xl bg-gradient-to-r from-brand-600 to-indigo-600 hover:from-brand-500 hover:to-indigo-500 text-white font-semibold text-xs sm:text-sm flex items-center gap-2 shadow-lg shadow-brand-600/25 transition-all disabled:opacity-50"
          >
            {submitting ? (
              <span>Saving to Database...</span>
            ) : (
              <>
                <span>Create Project Specs</span>
                <ArrowRight className="w-4 h-4" />
              </>
            )}
          </button>
        </div>

      </form>
    </div>
  );
};
