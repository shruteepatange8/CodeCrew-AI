import React, { useState, useEffect } from 'react';
import { useParams, Link } from 'react-router-dom';
import {
  ArrowLeft,
  Layers,
  FileText,
  ChevronDown,
  Play,
  Sparkles,
  AlertCircle,
  Code2,
  ListTodo,
  Network,
  Loader2,
  CheckCircle2,
  FlaskConical
} from 'lucide-react';
import { projectService } from '../services/projectService';
import { agentService } from '../services/agentService';
import { StatusBadge } from '../components/StatusBadge';
import { FileExplorer } from '../components/FileExplorer';
import { CodeEditor } from '../components/CodeEditor';
import { AgentActivity } from '../components/AgentActivity';
import { ProjectPlanView } from '../components/ProjectPlanView';
import { ArchitectureView } from '../components/ArchitectureView';
import { TestingView } from '../components/TestingView';
import { LoadingSpinner } from '../components/LoadingSpinner';

export const ProjectWorkspace = () => {
  const { id } = useParams();
  const [project, setProject] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Workspace Navigation & Active Views
  const [activeTab, setActiveTab] = useState('code'); // 'code', 'plan', 'architecture', 'testing'
  const [activeFile, setActiveFile] = useState('App.jsx');
  const [showRequirement, setShowRequirement] = useState(false);

  // AI Agent Analysis Execution State
  const [analyzing, setAnalyzing] = useState(false);
  const [testing, setTesting] = useState(false);
  const [currentAgent, setCurrentAgent] = useState('planner');
  const [agentStatus, setAgentStatus] = useState('standby'); // 'standby', 'running', 'completed', 'failed'
  const [agentMessages, setAgentMessages] = useState([]);
  const [plannerResult, setPlannerResult] = useState(null);
  const [architectResult, setArchitectResult] = useState(null);
  const [completedAgents, setCompletedAgents] = useState([]);
  const [analysisError, setAnalysisError] = useState(null);
  const [generatedFiles, setGeneratedFiles] = useState([]);
  const [selectedFileContent, setSelectedFileContent] = useState('');

  // Phase 4 Testing States
  const [testRun, setTestRun] = useState(null);
  const [testResults, setTestResults] = useState([]);
  const [debugging, setDebugging] = useState(false);
  const [debugResult, setDebugResult] = useState(null);

  useEffect(() => {
    const fetchProjectAndRuns = async () => {
      setLoading(true);
      try {
        const data = await projectService.getProjectById(id);
        setProject(data);

        // Fetch previous agent execution runs if any exist
        try {
          const runs = await agentService.getAgentRuns(id);
          if (runs && runs.length > 0) {
            const latestRun = runs[0];
            if (latestRun.output) {
              setPlannerResult(latestRun.output.planner);
              setArchitectResult(latestRun.output.architect);
              setGeneratedFiles(latestRun.output.generated_files || []);
              setAgentStatus(latestRun.status);
              if (latestRun.status === 'completed') {
                setCurrentAgent('testing');
              }

              if (latestRun.output.generated_files && latestRun.output.generated_files.length > 0) {
                const firstFile = latestRun.output.generated_files[0];
                setActiveFile(firstFile.path);
                setSelectedFileContent(firstFile.content || '');
              }
            }
          }
        } catch (e) {
          console.warn("Could not fetch historical agent runs:", e);
        }

        // Fetch test runs / test results if any exist
        try {
          const testRuns = await agentService.getTestRuns(id);
          if (testRuns && testRuns.length > 0) {
            const latestTestRun = testRuns[0];
            setTestRun(latestTestRun);
            const detailed = await agentService.getTestRunDetail(id, latestTestRun.id);
            if (detailed && detailed.test_results) {
              setTestResults(detailed.test_results);
            }
          }
        } catch (e) {
          console.warn("Could not fetch historical test runs:", e);
        }

      } catch (err) {
        setError(err.message);
      } finally {
        setLoading(false);
      }
    };

    if (id) {
      fetchProjectAndRuns();
    }
  }, [id]);

  const handleRunAnalysis = async () => {
    setAnalyzing(true);
    setCompletedAgents([]);
    setAnalysisError(null);
    setAgentStatus('running');
    setCurrentAgent('planner');
    setAgentMessages(['[System]: Triggering Phase 2 AI Multi-Agent pipeline...']);

    try {
      setTimeout(() => {
        setAgentMessages((prev) => [...prev, '[Planner Agent]: Analyzing functional modules & development tasks...']);
      }, 500);

      setTimeout(() => {
        setCurrentAgent('architect');
        setAgentMessages((prev) => [...prev, '[Architect Agent]: Designing system components & schema from planner context...']);
      }, 2500);
        // Simulate Developer Agent start after architect completes
        setTimeout(() => {
          setCurrentAgent('developer');
          setAgentMessages((prev) => [...prev, '[Developer Agent]: Generating project code based on architecture...']);
        }, 5000);

      const result = await agentService.analyzeProject(id);

      if (result.status === 'completed') {
        setPlannerResult(result.planner);
        setArchitectResult(result.architect);
        setGeneratedFiles(result.generated_files || []);
        setAgentStatus('completed');
        setCurrentAgent('testing');
        setAgentMessages(result.agent_messages || ['[System]: Multi-Agent Analysis Completed Successfully.']);
        setProject((prev) => ({ ...prev, status: 'completed' }));
        // Mark planner and architect as completed
        setCompletedAgents((prev) => {
          const newSet = new Set(prev);
          newSet.add('planner');
          newSet.add('architect');
          newSet.add('developer');
          return Array.from(newSet);
        });

        if (result.generated_files && result.generated_files.length > 0) {
          const firstFile = result.generated_files[0];
          setActiveFile(firstFile.path);
          setSelectedFileContent(firstFile.content || '');
        }

        setActiveTab('code');
      } else {
        setAgentStatus('failed');
        setAnalysisError(result.error || 'Agent analysis completed with errors.');
        setAgentMessages(result.agent_messages || ['[System]: Workflow execution failed.']);
      }
    } catch (err) {
      if (err.isTimeout) {
        setAgentStatus('running');
        setAnalysisError(err.message);
        setAgentMessages((prev) => [
          ...prev,
          '[System]: The analysis request exceeded the frontend wait limit. Check agent runs for the backend result.'
        ]);
      } else {
        setAgentStatus('failed');
        setAnalysisError(err.message || 'Failed to communicate with AI Agent endpoint.');
        setAgentMessages((prev) => [...prev, `[System Error]: ${err.message}`]);
      }
    } finally {
      setAnalyzing(false);
    }
  };

  const handleRunTests = async () => {
    setTesting(true);
    setAnalysisError(null);
    setAgentStatus('running');
    setCurrentAgent('testing');
    setAgentMessages([
      '[System]: Triggering Phase 4 Testing Agent & automated test execution...',
      '[Testing Agent]: Analyzing generated files, APIs, and business models...',
      '[Testing Agent]: Formulating structured test suites & writing test files...'
    ]);

    try {
      const result = await agentService.testProject(id);

      if (result.status === 'completed' || result.status === 'timeout' || result.status === 'failed') {
        setTestRun(result.test_summary ? { ...result.test_summary, id: result.test_run_id, status: result.status } : null);
        setTestResults(result.test_results || []);
        setAgentStatus(result.status === 'failed' ? 'failed' : 'completed');
        setAgentMessages(result.agent_messages || [
          `[Testing Agent]: Execution finished: ${result.test_summary?.passed || 0} passed, ${result.test_summary?.failed || 0} failed.`
        ]);
        setActiveTab('testing');
        if (result.status !== 'failed') {
          // Mark testing agent as completed
          setCompletedAgents((prev) => {
            const newSet = new Set(prev);
            newSet.add('testing');
            return Array.from(newSet);
          });
        }
      } else {
        setAgentStatus('failed');
        setAnalysisError(result.error || 'Testing Agent execution failed.');
        setAgentMessages(result.agent_messages || ['[System]: Test runner failed.']);
      }
    } catch (err) {
      setAgentStatus('failed');
      setAnalysisError(err.message || 'Failed to communicate with Testing Agent endpoint.');
      setAgentMessages((prev) => [...prev, `[Testing Error]: ${err.message}`]);
    } finally {
      setTesting(false);
    }
  };

  const handleDebug = async () => {
    if (!testRun?.id) return;
    setDebugging(true);
    setAnalysisError(null);
    try {
      const result = await agentService.debugProject(id, testRun.id);
      setDebugResult(result);
      const detailed = await agentService.getTestRunDetail(id, result.test_run_id);
      setTestRun(detailed);
      setTestResults(detailed.test_results || []);
      setAgentStatus(result.status === 'debugging_completed' ? 'completed' : 'failed');
    } catch (err) {
      setAnalysisError(err.message || 'Debugger execution failed.');
      setAgentStatus('failed');
    } finally {
      setDebugging(false);
    }
  };

  useEffect(() => {
    if (!generatedFiles || generatedFiles.length === 0) {
      setSelectedFileContent('');
      return;
    }

    const target = generatedFiles.find((file) => file.path === activeFile) || generatedFiles[0];
    if (target) {
      setSelectedFileContent(target.content || '');
    }
  }, [activeFile, generatedFiles]);

  if (loading) {
    return (
      <div className="h-[calc(100vh-4rem)] flex items-center justify-center">
        <LoadingSpinner label="Loading Workspace..." />
      </div>
    );
  }

  if (error || !project) {
    return (
      <div className="max-w-xl mx-auto my-12 p-6 bg-slate-900 border border-slate-800 rounded-2xl text-center">
        <h2 className="text-lg font-semibold text-white mb-2">Workspace Not Found</h2>
        <p className="text-xs text-rose-400 mb-4">{error || "Could not retrieve project data."}</p>
        <Link
          to="/dashboard"
          className="inline-flex items-center gap-2 px-4 py-2 rounded-xl bg-slate-800 text-slate-200 text-xs font-medium hover:bg-slate-700 transition-colors"
        >
          <ArrowLeft className="w-4 h-4" />
          <span>Back to Dashboard</span>
        </Link>
      </div>
    );
  }

  return (
    <div className="min-h-[calc(100vh-4rem)] flex flex-col overflow-y-auto bg-slate-950">
      
      {/* Top Workspace Toolbar */}
      <div className="bg-slate-900/90 border-b border-slate-800 px-4 py-2.5 flex flex-wrap items-center justify-between gap-3">
        
        <div className="flex items-center gap-3">
          <Link
            to="/dashboard"
            className="p-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-300 transition-colors"
            title="Back to Dashboard"
          >
            <ArrowLeft className="w-4 h-4" />
          </Link>

          <div>
            <div className="flex items-center gap-2.5">
              <h1 className="font-bold text-white text-sm sm:text-base font-mono">{project.name}</h1>
              <StatusBadge status={project.status} />
            </div>
            <div className="flex items-center gap-2 text-[11px] text-slate-400 font-mono">
              <Layers className="w-3 h-3 text-slate-400" />
              <span>{project.technology_stack || 'React, FastAPI, PostgreSQL'}</span>
            </div>
          </div>
        </div>

        {/* Middle Mode Switcher Tabs */}
        <div className="flex items-center bg-slate-950 p-1 rounded-xl border border-slate-800">
          <button
            onClick={() => setActiveTab('code')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'code'
                ? 'bg-slate-800 text-white border border-slate-700'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <Code2 className="w-3.5 h-3.5 text-blue-400" />
            <span>Code Editor</span>
          </button>

          <button
            onClick={() => setActiveTab('plan')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'plan'
                ? 'bg-slate-800 text-white border border-slate-700'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <ListTodo className="w-3.5 h-3.5 text-indigo-400" />
            <span>Project Plan</span>
            {plannerResult && <span className="w-1.5 h-1.5 rounded-full bg-indigo-400" />}
          </button>

          <button
            onClick={() => setActiveTab('architecture')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'architecture'
                ? 'bg-slate-800 text-white border border-slate-700'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <Network className="w-3.5 h-3.5 text-purple-400" />
            <span>System Architecture</span>
            {architectResult && <span className="w-1.5 h-1.5 rounded-full bg-purple-400" />}
          </button>

          <button
            onClick={() => setActiveTab('testing')}
            className={`flex items-center gap-1.5 px-3 py-1 rounded-lg text-xs font-medium transition-colors ${
              activeTab === 'testing'
                ? 'bg-slate-800 text-white border border-slate-700'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <FlaskConical className="w-3.5 h-3.5 text-emerald-400" />
            <span>Testing</span>
            {testResults && testResults.length > 0 && (
              <span className="w-1.5 h-1.5 rounded-full bg-emerald-400" />
            )}
          </button>
        </div>

        {/* Right Actions */}
        <div className="flex items-center gap-2">
          <button
            onClick={() => setShowRequirement(!showRequirement)}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700 transition-colors"
          >
            <FileText className="w-3.5 h-3.5 text-brand-400" />
            <span className="hidden sm:inline">Requirement Specs</span>
            <ChevronDown className={`w-3.5 h-3.5 transition-transform ${showRequirement ? 'rotate-180' : ''}`} />
          </button>

          <button
            onClick={handleRunAnalysis}
            disabled={analyzing}
            className="flex items-center gap-2 px-4 py-1.5 rounded-lg bg-gradient-to-r from-brand-600 to-indigo-600 hover:from-brand-500 hover:to-indigo-500 text-white font-semibold text-xs shadow-md shadow-brand-600/30 transition-all disabled:opacity-50"
          >
            {analyzing ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Running Agents...</span>
              </>
            ) : (
              <>
                <Sparkles className="w-3.5 h-3.5" />
                <span>Run AI Analysis</span>
              </>
            )}
          </button>
        </div>

      </div>

      {/* Expandable Requirement Panel */}
      {showRequirement && (
        <div className="bg-slate-900 border-b border-slate-800 p-4 animate-fade-in">
          <div className="max-w-4xl mx-auto">
            <div className="flex items-center justify-between mb-2">
              <h3 className="text-xs font-mono font-semibold uppercase tracking-wider text-brand-400">
                Software Requirement Specification
              </h3>
              <span className="text-[10px] text-slate-400 font-mono">
                Created: {new Date(project.created_at).toLocaleDateString()}
              </span>
            </div>
            <p className="text-xs text-slate-200 bg-slate-950 p-3 rounded-lg border border-slate-800 font-mono leading-relaxed whitespace-pre-wrap">
              {project.requirement}
            </p>
          </div>
        </div>
      )}

      {/* Analysis Error Alert */}
      {analysisError && (
        <div className="bg-rose-500/10 border-b border-rose-500/30 px-4 py-2 text-xs text-rose-300 flex items-center justify-between">
          <div className="flex items-center gap-2">
            <AlertCircle className="w-4 h-4 text-rose-400 shrink-0" />
            <span>AI Execution Alert: {analysisError}</span>
          </div>
          <button
            onClick={() => setAnalysisError(null)}
            className="text-[10px] underline hover:text-rose-200 font-mono"
          >
            Dismiss
          </button>
        </div>
      )}

      {/* Main Workspace Body */}
      <div className="flex-1 min-h-0 grid grid-cols-12 overflow-hidden">
        
        {/* Active Tab View */}
        <div className="col-span-12 lg:col-span-9 h-full min-h-0">
          {activeTab === 'code' && (
            <div className="grid grid-cols-12 h-full min-h-0">
              <div className="col-span-3 hidden md:block h-full min-h-0">
                <FileExplorer files={generatedFiles} activeFile={activeFile} onSelectFile={setActiveFile} />
              </div>
              <div className="col-span-12 md:col-span-9 h-full min-h-0">
                <CodeEditor activeFile={activeFile} fileContent={selectedFileContent} fileName={activeFile?.split('/').pop() || activeFile} />
              </div>
            </div>
          )}

          {activeTab === 'plan' && <ProjectPlanView plan={plannerResult} />}

          {activeTab === 'architecture' && <ArchitectureView architecture={architectResult} />}

          {activeTab === 'testing' && (
            <TestingView
              testRun={testRun}
              testResults={testResults}
              running={testing}
              onRunTests={handleRunTests}
              onDebug={handleDebug}
              debugging={debugging}
              debugResult={debugResult}
              hasGeneratedFiles={generatedFiles.length > 0}
            />
          )}
        </div>

        {/* Right Agent Activity Sidebar */}
        <div className="col-span-3 hidden lg:block h-full min-h-0">
          <AgentActivity
            currentAgent={currentAgent}
            agentStatus={agentStatus}
            agentMessages={agentMessages}
            completedAgents={completedAgents}
          />
        </div>

      </div>

    </div>
  );
};
