import React, { useRef, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import { Sparkles, ArrowRight, Layers, FileText, CheckCircle2, AlertCircle, HelpCircle, Loader2 } from 'lucide-react';
import { useProjects } from '../hooks/useProjects';
import { agentService } from '../services/agentService';
import { runProjectCreationOnce } from '../utils/projectSubmission';

const EXAMPLE_REQUIREMENT = "Create a Student Management System with authentication, student CRUD, attendance tracking and an admin dashboard.";

export const CreateProjectPage = () => {
  const navigate = useNavigate();
  const { createProject } = useProjects();
  const submissionInFlightRef = useRef(null);
  const creationRequestIdRef = useRef(null);
  if (!creationRequestIdRef.current) {
    creationRequestIdRef.current = window.crypto.randomUUID();
  }

  const [formData, setFormData] = useState({
    name: '',
    description: '',
    requirement: '',
    technology_stack: '',
  });

  const [submitting, setSubmitting] = useState(false);
  const [successMessage, setSuccessMessage] = useState(null);
  const [errorMessage, setErrorMessage] = useState(null);

  const handleChange = (e) => {
    if (submissionInFlightRef.current) return;
    const { name, value } = e.target;
    creationRequestIdRef.current = window.crypto.randomUUID();
    setFormData((prev) => ({ ...prev, [name]: value }));
  };

  const handleFillExample = () => {
    if (submissionInFlightRef.current) return;
    creationRequestIdRef.current = window.crypto.randomUUID();
    setFormData({
      name: 'Student Management System',
      description: 'Full-stack platform for school administration, attendance, and student performance tracking.',
      requirement: EXAMPLE_REQUIREMENT,
      technology_stack: 'React, FastAPI, PostgreSQL',
    });
  };

  const handleTechnologyStackPreset = (technologyStack) => {
    if (submissionInFlightRef.current) return;
    creationRequestIdRef.current = window.crypto.randomUUID();
    setFormData((prev) => ({ ...prev, technology_stack: technologyStack }));
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const requestId = creationRequestIdRef.current;
    const submittedFormData = formData;
    const request = runProjectCreationOnce(
      submissionInFlightRef,
      () => createProject(submittedFormData, requestId)
    );
    if (!request) return;

    setSubmitting(true);
    setSuccessMessage(null);
    setErrorMessage(null);

    try {
      const created = await request;
      if (typeof created?.id !== 'string' || !created.id.trim()) {
        throw new Error('The project was saved, but the server did not return a valid project ID.');
      }
      setSuccessMessage(`Project '${created.name}' saved successfully. Opening its workspace...`);
      let workflowSubmissionError = null;
      try {
        await agentService.analyzeProject(created.id, false);
      } catch (workflowError) {
        workflowSubmissionError = (
          `The project was saved, but workflow submission could not be confirmed: `
          + `${workflowError.message || 'Please check the workspace status before retrying.'}`
        );
        setErrorMessage(workflowSubmissionError);
      }
      navigate(`/workspace/${encodeURIComponent(created.id)}`, {
        state: workflowSubmissionError ? { workflowSubmissionError } : null,
      });
    } catch (err) {
      setErrorMessage(err.message || 'Project could not be saved. You can safely retry.');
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
          <span>Project setup</span>
        </div>
        <h1 className="text-3xl font-bold text-white mb-2">Start a new project</h1>
        <p className="text-xs sm:text-sm text-slate-400">
          Share the product brief your engineering crew will use to plan, build, review, and test.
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
        
        <section>
          <div className="mb-4 flex items-start gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-500/10 text-xs font-semibold text-brand-300">01</span>
            <div>
              <h2 className="text-base font-semibold text-white">Project basics</h2>
              <p className="mt-1 text-xs text-slate-400">Give this workspace a name and a short description.</p>
            </div>
          </div>
          <div className="grid gap-5 md:grid-cols-2">
            <div>
              <label htmlFor="project-name" className="mb-2 block text-sm font-medium text-slate-200">
                Project name <span className="text-rose-400">*</span>
              </label>
              <input
                id="project-name"
                type="text"
                name="name"
                required
                value={formData.name}
                onChange={handleChange}
                disabled={submitting}
                placeholder="e.g. Student Management System"
                className="w-full rounded-xl border border-slate-800 bg-slate-950 px-4 py-3 text-sm text-white placeholder-slate-500 transition-colors focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
              />
            </div>

            <div>
              <label htmlFor="project-description" className="mb-2 block text-sm font-medium text-slate-200">
                Short description <span className="text-xs font-normal text-slate-500">(optional)</span>
              </label>
              <input
                id="project-description"
                type="text"
                name="description"
                value={formData.description}
                onChange={handleChange}
                disabled={submitting}
                placeholder="Who is it for, and what problem does it solve?"
                className="w-full rounded-xl border border-slate-800 bg-slate-950 px-4 py-3 text-sm text-white placeholder-slate-500 transition-colors focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
              />
            </div>
          </div>
        </section>

        <section className="border-t border-slate-800 pt-6">
          <div className="mb-4 flex items-start gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-500/10 text-xs font-semibold text-brand-300">02</span>
            <div>
              <h2 className="text-base font-semibold text-white">Requirements brief</h2>
              <p className="mt-1 text-xs text-slate-400">Describe the workflows and capabilities your crew should deliver.</p>
            </div>
          </div>
          <div className="flex items-center justify-between mb-2">
            <label htmlFor="project-requirement" className="block text-sm font-medium text-slate-200">
              Product requirements <span className="text-rose-400">*</span>
            </label>
            <button
              type="button"
              onClick={handleFillExample}
              disabled={submitting}
              className="text-[11px] font-mono text-brand-400 hover:text-brand-300 flex items-center gap-1 bg-brand-500/10 px-2.5 py-1 rounded-md border border-brand-500/20 transition-colors"
            >
              <FileText className="w-3 h-3" />
              <span>Use complete example</span>
            </button>
          </div>
          <textarea
            id="project-requirement"
            name="requirement"
            required
            rows={6}
            value={formData.requirement}
            onChange={handleChange}
            disabled={submitting}
            aria-describedby="requirement-help"
            placeholder="Describe the users, main workflows, data to manage, and any technical constraints."
            className="w-full rounded-xl border border-slate-800 bg-slate-950 p-4 text-sm leading-relaxed text-white placeholder-slate-500 transition-colors focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
          />
          <p id="requirement-help" className="mt-2 flex items-start gap-2 text-xs text-slate-400">
            <HelpCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
            <span>Include the key features and user roles you need. More detail helps the agents create a more useful plan.</span>
          </p>
        </section>

        <section className="border-t border-slate-800 pt-6">
          <div className="mb-4 flex items-start gap-3">
            <span className="flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-brand-500/10 text-xs font-semibold text-brand-300">03</span>
            <div>
              <h2 className="text-base font-semibold text-white">Technology preferences</h2>
              <p className="mt-1 text-xs text-slate-400">Choose a stack or leave the field blank to use the project default.</p>
            </div>
          </div>
          <label htmlFor="technology-stack" className="mb-2 block text-sm font-medium text-slate-200">
            Preferred stack <span className="text-xs font-normal text-slate-500">(optional)</span>
          </label>
          <div className="relative">
            <Layers className="w-4 h-4 text-slate-400 absolute left-3.5 top-1/2 -translate-y-1/2" />
            <input
              id="technology-stack"
              type="text"
              name="technology_stack"
              value={formData.technology_stack}
              onChange={handleChange}
              disabled={submitting}
              placeholder="e.g. React, FastAPI, PostgreSQL"
              className="w-full rounded-xl border border-slate-800 bg-slate-950 py-3 pl-10 pr-4 font-mono text-sm text-white placeholder-slate-500 transition-colors focus:border-brand-400 focus:outline-none focus:ring-2 focus:ring-brand-500/20"
            />
          </div>
          <div className="mt-2 flex flex-wrap gap-2">
            {['React, FastAPI, PostgreSQL', 'Next.js, Express, MongoDB', 'Vue.js, Django, Postgres'].map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => handleTechnologyStackPreset(preset)}
                disabled={submitting}
                className="rounded-md border border-slate-700 bg-slate-800 px-2.5 py-1.5 font-mono text-xs text-slate-300 transition-colors hover:border-brand-500/50 hover:bg-slate-700"
              >
                {preset}
              </button>
            ))}
          </div>
          <p className="mt-2 text-xs text-slate-400">
            Choose a preset or enter your preferred frameworks and database. Leave blank to let CodeCrew choose.
          </p>
        </section>

        {/* Submit Actions */}
        <div className="pt-4 border-t border-slate-800/80 flex items-center justify-between">
          <button
            type="button"
            onClick={() => navigate('/dashboard')}
            disabled={submitting}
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
              <>
                <Loader2 className="w-4 h-4 animate-spin" />
                <span>Saving to Database...</span>
              </>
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
