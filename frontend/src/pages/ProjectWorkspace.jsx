import React, { useState, useEffect, useRef } from 'react';
import { useParams, useLocation, Link } from 'react-router-dom';
import {
  ArrowLeft,
  Layers,
  FileText,
  ChevronDown,
  Sparkles,
  RefreshCw,
  AlertCircle,
  Code2,
  ListTodo,
  Network,
  Loader2,
  CheckCircle2,
  Download
} from 'lucide-react';
import { projectService } from '../services/projectService';
import { agentService } from '../services/agentService';
import { useProjects } from '../hooks/useProjects';
import { StatusBadge } from '../components/StatusBadge';
import { FileExplorer } from '../components/FileExplorer';
import { CodeEditor } from '../components/CodeEditor';
import { AgentActivity } from '../components/AgentActivity';
import { ProjectPlanView } from '../components/ProjectPlanView';
import { ArchitectureView } from '../components/ArchitectureView';
import { LoadingSpinner } from '../components/LoadingSpinner';
import {
  canResumeWorkflow,
  canSubmitWorkflow,
  finishPollingForTerminalStatus,
  getWorkflowActionState
} from '../utils/workflowStatus';
import { synchronizeCompletedProject } from '../utils/projectCompletion';
import {
  acceptAgentOutputUpdates,
  mergeGeneratedFiles
} from '../utils/agentOutputSync';
import {
  isTerminalExecutionStatus,
  ProjectWorkspaceDataLoader
} from '../utils/projectWorkspaceData';

export const ProjectWorkspace = () => {
  const { id } = useParams();
  const location = useLocation();
  const { fetchProjects } = useProjects();
  const [project, setProject] = useState(null);
  const [loadedProjectId, setLoadedProjectId] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  // Workspace Navigation & Active Views
  const [activeTab, setActiveTab] = useState('code'); // 'code', 'plan', 'architecture', 'testing'
  const [activeFile, setActiveFile] = useState('App.jsx');
  const [showRequirement, setShowRequirement] = useState(false);

  // AI Agent Analysis Execution State
  const [analyzing, setAnalyzing] = useState(false);
  const [currentAgent, setCurrentAgent] = useState('planner');
  const [agentStatus, setAgentStatus] = useState('standby'); // 'standby', 'running', 'completed', 'failed'
  const [agentMessages, setAgentMessages] = useState([]);
  const [plannerResult, setPlannerResult] = useState(null);
  const [architectResult, setArchitectResult] = useState(null);
  const [completedAgents, setCompletedAgents] = useState([]);
  const [analysisError, setAnalysisError] = useState(
    location.state?.workflowSubmissionError || null
  );
  const [generatedFiles, setGeneratedFiles] = useState([]);
  const [selectedFileContent, setSelectedFileContent] = useState('');
  const [fileListLoading, setFileListLoading] = useState(false);
  const [fileListError, setFileListError] = useState(null);
  const [fileContentLoading, setFileContentLoading] = useState(false);
  const [fileContentError, setFileContentError] = useState(null);
  const [workflowExecutionStatus, setWorkflowExecutionStatus] = useState(null);
  const [workflowStatusReady, setWorkflowStatusReady] = useState(false);
  const [reviewSummary, setReviewSummary] = useState(null);
  const [reviewFindings, setReviewFindings] = useState([]);
  const [reviewQualityStatus, setReviewQualityStatus] = useState(null);
  const [documentationSummary, setDocumentationSummary] = useState(null);
  const [documentationFiles, setDocumentationFiles] = useState([]);
  const [deploymentSummary, setDeploymentSummary] = useState(null);
  const [deploymentDetails, setDeploymentDetails] = useState(null);

  // Phase 4 Testing States
  const [, setTestRun] = useState(null);
  const [, setTestPlan] = useState(null);
  const [, setTestingStatus] = useState(null);
  const [, setTestingErrors] = useState([]);
  const [, setTestResults] = useState([]);
  const [, setTestDataLoading] = useState(false);
  const [, setTestDataError] = useState(null);
  const [, setDebugResult] = useState(null);
  const pollRef = useRef(null);
  const currentProjectIdRef = useRef(id);
  const currentExecutionIdRef = useRef(null);
  const activeFileRef = useRef(activeFile);
  const filesProjectIdRef = useRef(null);
  const terminalRefreshKeyRef = useRef(null);
  const projectCompletionSyncRef = useRef(null);
  const outputRevisionRef = useRef(0);
  const pollInFlightRef = useRef(false);
  const workflowSubmissionInFlightRef = useRef(false);
  const executionTestRunIdRef = useRef(null);
  const latestExecutionRequestRef = useRef({ projectId: null, promise: null });
  const workspaceDataLoaderRef = useRef(null);
  if (!workspaceDataLoaderRef.current) {
    workspaceDataLoaderRef.current = new ProjectWorkspaceDataLoader(agentService);
  }
  workspaceDataLoaderRef.current.setProjectId(id);
  currentProjectIdRef.current = id;

  const loadLatestWorkflowExecution = (projectId) => {
    if (latestExecutionRequestRef.current.projectId !== projectId) {
      latestExecutionRequestRef.current = { projectId, promise: null };
    }
    if (!latestExecutionRequestRef.current.promise) {
      latestExecutionRequestRef.current.promise = agentService.getLatestWorkflowExecution(
        projectId,
        0
      );
    }
    return latestExecutionRequestRef.current.promise;
  };

  useEffect(() => {
    activeFileRef.current = activeFile;
  }, [activeFile]);

  const stopExecutionPolling = () => {
    if (pollRef.current) {
      window.clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  const refreshWorkspaceArtifacts = async (projectId, executionId, status, testRunId) => {
    setFileListLoading(true);
    setTestDataLoading(true);
    setFileListError(null);
    try {
      const refreshed = await workspaceDataLoaderRef.current.refreshTerminal(
        projectId,
        executionId,
        status,
        testRunId
      );
      if (refreshed.skipped) {
        return;
      }
      if (
        refreshed.stale
        || currentProjectIdRef.current !== projectId
        || currentExecutionIdRef.current !== executionId
      ) {
        return;
      }
      if (refreshed.filesAvailable) {
        filesProjectIdRef.current = projectId;
        setGeneratedFiles((current) => mergeGeneratedFiles(current, refreshed.files));
        const selected = (
          refreshed.files.find((file) => file.path === activeFileRef.current)
          || refreshed.files[0]
        );
        activeFileRef.current = selected?.path || '';
        setActiveFile(activeFileRef.current);
        if (!selected) {
          setSelectedFileContent('');
        }
      }
      setFileListError(refreshed.filesError);
      if (refreshed.testRun) {
        setTestRun(refreshed.testRun);
        setTestPlan(refreshed.testRun.test_plan || null);
        setTestResults(refreshed.testResults || []);
      }
      setTestDataError(refreshed.testError);
      if (refreshed.runsError) {
        setAnalysisError((current) => current || refreshed.runsError);
      }

      const graphRun = refreshed.runs.find((run) => (
        run.agent_name === 'phase2_graph' || run.output?.workflow_checkpoint
      ));
      if (graphRun?.output) {
        const output = graphRun.output;
        setPlannerResult((current) => output.planner || output.planning_result || current);
        setArchitectResult((current) => output.architect || output.architecture_result || current);
        setReviewSummary((current) => output.review_summary || current);
        if (output.review_findings?.length) setReviewFindings(output.review_findings);
        if (output.documentation_summary) setDocumentationSummary(output.documentation_summary);
        if (output.documentation_files?.length) setDocumentationFiles(output.documentation_files);
        setDeploymentSummary((current) => output.deployment_summary || current);
        if (
          output.deployment_env_vars
          || output.deployment_missing_configuration
          || output.deployment_instructions
          || output.deployment_status
        ) {
          setDeploymentDetails({
            envVars: output.deployment_env_vars || [],
            missingConfiguration: output.deployment_missing_configuration || [],
            instructions: output.deployment_instructions || [],
            status: output.deployment_status || null
          });
        }

        const stageRuns = refreshed.runs.filter((run) => (
          run.agent_name?.startsWith('phase_') && run.status === 'completed'
        ));
        const completed = stageRuns
          .map((run) => run.agent_name.slice('phase_'.length))
          .filter((name) => [
            'planner',
            'architect',
            'developer',
            'documentation',
            'deployment',
            'testing'
          ].includes(name));
        if (graphRun.status === 'completed') {
          completed.push(
            'planner',
            'architect',
            'developer',
            'documentation',
            'deployment',
            'testing'
          );
        }
        setCompletedAgents(Array.from(new Set(completed)));
      }
    } catch (refreshError) {
      if (
        currentProjectIdRef.current === projectId
        && currentExecutionIdRef.current === executionId
      ) {
        setFileListError(refreshError.message || 'Could not refresh project files.');
      }
    } finally {
      if (
        currentProjectIdRef.current === projectId
        && currentExecutionIdRef.current === executionId
      ) {
        setFileListLoading(false);
        setTestDataLoading(false);
      }
    }
  };

  const refreshTerminalExecution = (projectId, executionId, status) => {
    if (
      !isTerminalExecutionStatus(status)
      || currentProjectIdRef.current !== projectId
      || currentExecutionIdRef.current !== executionId
    ) {
      return;
    }
    const refreshKey = `${projectId}:${executionId}`;
    if (terminalRefreshKeyRef.current === refreshKey) {
      return;
    }
    terminalRefreshKeyRef.current = refreshKey;
    void refreshWorkspaceArtifacts(
      projectId,
      executionId,
      status,
      executionTestRunIdRef.current
    );
  };

  const handleRunAnalysis = async () => {
    if (
      workflowSubmissionInFlightRef.current
      || !canSubmitWorkflow({
        analyzing,
        status: workflowExecutionStatus,
        projectStatus: project?.status,
      })
    ) {
      return;
    }

    workflowSubmissionInFlightRef.current = true;
    const resumeWorkflow = canResumeWorkflow(workflowExecutionStatus);
    const previousWorkflowStatus = workflowExecutionStatus;
    currentExecutionIdRef.current = null;
    setAnalyzing(true);
    if (!resumeWorkflow) {
      setCompletedAgents([]);
      setCurrentAgent('planner');
    }
    setAnalysisError(null);
    setAgentStatus('running');
    setAgentMessages((previous) => [
      ...previous,
      resumeWorkflow
        ? '[System]: Resuming the saved workflow checkpoint...'
        : '[System]: Starting the sequential AI multi-agent workflow...',
    ]);

    try {
      const submission = await agentService.analyzeProject(id, resumeWorkflow);
      startExecutionPolling(submission.execution_id);
    } catch (submissionError) {
      latestExecutionRequestRef.current = { projectId: id, promise: null };
      try {
        const latest = await loadLatestWorkflowExecution(id);
        if (latest.status === 'queued' || latest.status === 'running') {
          startExecutionPolling(latest.execution_id);
          return;
        }
        setAnalyzing(false);
        if (latest.execution_id) {
          currentExecutionIdRef.current = latest.execution_id;
          applyExecutionStatus(latest, id, latest.execution_id);
          refreshTerminalExecution(id, latest.execution_id, latest.status);
        } else {
          setWorkflowExecutionStatus(previousWorkflowStatus);
          setAgentStatus(resumeWorkflow ? 'failed' : 'standby');
        }
        setAnalysisError(
          submissionError.message || 'Could not start the project workflow.'
        );
      } catch {
        setAnalyzing(true);
        setWorkflowExecutionStatus('running');
        setAgentStatus('running');
        setAnalysisError(
          'Submission status is reconnecting. The workflow may still be running.'
        );
        setAgentMessages((previous) => [
          ...previous,
          '[System]: Request response was lost; checking persisted backend status...',
        ]);
      }
    } finally {
      workflowSubmissionInFlightRef.current = false;
    }
  };

  const applyAgentOutputUpdates = (updates, projectId, executionId) => {
    const accepted = acceptAgentOutputUpdates(updates, {
      projectId,
      executionId,
      afterRevision: outputRevisionRef.current
    });
    outputRevisionRef.current = Math.max(outputRevisionRef.current, accepted.revision);

    accepted.updates.forEach(({ workspacePatch: patch }) => {
      if (patch.plannerResult) setPlannerResult(patch.plannerResult);
      if (patch.architectResult) setArchitectResult(patch.architectResult);
      if (patch.generatedFiles) {
        filesProjectIdRef.current = projectId;
        setGeneratedFiles((current) => mergeGeneratedFiles(current, patch.generatedFiles));
        const selected = patch.generatedFiles.find(
          (file) => file.path === activeFileRef.current
        ) || patch.generatedFiles[0];
        if (selected && !activeFileRef.current) {
          activeFileRef.current = selected.path;
          setActiveFile(selected.path);
        }
      }
      if (patch.reviewSummary) setReviewSummary(patch.reviewSummary);
      if (patch.reviewFindings) setReviewFindings(patch.reviewFindings);
      if (patch.qualityStatus) setReviewQualityStatus(patch.qualityStatus);
      if (patch.documentationSummary) setDocumentationSummary(patch.documentationSummary);
      if (patch.documentationFiles) {
        setDocumentationFiles(patch.documentationFiles);
        filesProjectIdRef.current = projectId;
        setGeneratedFiles((current) => mergeGeneratedFiles(current, patch.documentationFiles));
      }
      if (patch.deploymentSummary) setDeploymentSummary(patch.deploymentSummary);
      if (
        patch.deploymentEnvVars
        || patch.deploymentMissingConfiguration
        || patch.deploymentInstructions
        || patch.deploymentStatus
      ) {
        setDeploymentDetails({
          envVars: patch.deploymentEnvVars || [],
          missingConfiguration: patch.deploymentMissingConfiguration || [],
          instructions: patch.deploymentInstructions || [],
          status: patch.deploymentStatus || null
        });
      }
      if (patch.deploymentFiles) {
        filesProjectIdRef.current = projectId;
        setGeneratedFiles((current) => mergeGeneratedFiles(current, patch.deploymentFiles));
      }
      if (patch.testPlan) setTestPlan(patch.testPlan);
      if (patch.testingStatus) setTestingStatus(patch.testingStatus);
      if (patch.testingErrors) setTestingErrors(patch.testingErrors);
      if (patch.testFiles) {
        filesProjectIdRef.current = projectId;
        setGeneratedFiles((current) => mergeGeneratedFiles(current, patch.testFiles));
      }
      if (patch.testRun) {
        if (patch.testRun.id) executionTestRunIdRef.current = patch.testRun.id;
        setTestRun((current) => ({ ...current, ...patch.testRun }));
      }
      if (patch.testResults) setTestResults(patch.testResults);
      if (patch.debugResult) {
        setDebugResult((current) => ({ ...current, ...patch.debugResult }));
      }
    });
  };

  const applyExecutionStatus = (status, projectId = id, executionId = null) => {
    if (
      currentProjectIdRef.current !== projectId
      || (executionId && currentExecutionIdRef.current !== executionId)
    ) {
      return;
    }
    finishPollingForTerminalStatus(status.status, stopExecutionPolling, setAnalyzing);
    setWorkflowExecutionStatus(status.status);
    setAgentStatus(status.status === 'completed' ? 'completed' : status.status === 'failed' || status.status === 'interrupted' ? 'failed' : 'running');
    setCurrentAgent(status.current_agent || 'planner');
    setAgentMessages(status.messages || []);
    setAnalysisError(status.error || null);
    applyAgentOutputUpdates(status.agent_updates, projectId, executionId);
    if (status.status === 'completed') {
      setCompletedAgents((prev) => Array.from(new Set([...prev, 'planner', 'architect', 'developer', 'documentation', 'deployment', 'testing'])));
      const syncKey = `${projectId}:${executionId || ''}`;
      if (projectCompletionSyncRef.current !== syncKey) {
        projectCompletionSyncRef.current = syncKey;
        void synchronizeCompletedProject(projectId, projectService, fetchProjects)
          .then((persistedProject) => {
            if (
              currentProjectIdRef.current === projectId
              && (!executionId || currentExecutionIdRef.current === executionId)
            ) {
              setProject(persistedProject);
            }
          })
          .catch((syncError) => {
            if (
              currentProjectIdRef.current === projectId
              && (!executionId || currentExecutionIdRef.current === executionId)
            ) {
              setAnalysisError(
                `Workflow completed, but project status could not be synchronized: ${syncError.message}`
              );
            }
          });
      }
    }
    if (status.result) {
      setPlannerResult((current) => (
        status.result.planner || status.result.planning_result || current
      ));
      setArchitectResult((current) => (
        status.result.architect || status.result.architecture_result || current
      ));
      if (status.result.generated_files?.length) {
        setGeneratedFiles((current) => mergeGeneratedFiles(current, status.result.generated_files));
        filesProjectIdRef.current = projectId;
        const selected = status.result.generated_files.find(
          (file) => file.path === activeFileRef.current
        ) || status.result.generated_files[0];
        if (selected && !activeFileRef.current) {
          activeFileRef.current = selected.path;
          setActiveFile(selected.path);
        }
      }
      setReviewSummary((current) => status.result.review_summary || current);
      if (status.result.review_findings?.length) setReviewFindings(status.result.review_findings);
      if (status.result.quality_status) setReviewQualityStatus(status.result.quality_status);
      if (status.result.documentation_summary) setDocumentationSummary(status.result.documentation_summary);
      if (status.result.documentation_files?.length) {
        setDocumentationFiles(status.result.documentation_files);
        setGeneratedFiles((current) => mergeGeneratedFiles(current, status.result.documentation_files));
      }
      setDeploymentSummary((current) => status.result.deployment_summary || current);
    }
  };

  const startExecutionPolling = (executionId) => {
    if (currentProjectIdRef.current !== id) {
      return;
    }
    if (currentExecutionIdRef.current !== executionId) {
      outputRevisionRef.current = 0;
      executionTestRunIdRef.current = null;
    }
    currentExecutionIdRef.current = executionId;
    stopExecutionPolling();
    window.localStorage.setItem(`codecrew_execution_${id}`, executionId);
    setAnalyzing(true);
    setWorkflowExecutionStatus('running');
    setAgentStatus('running');
    setAgentMessages((prev) => [...prev, '[System]: Checking persisted workflow status...']);

    pollRef.current = window.setInterval(async () => {
      if (pollInFlightRef.current === executionId) {
        return;
      }
      pollInFlightRef.current = executionId;
      try {
        const status = await agentService.getWorkflowExecution(
          id,
          executionId,
          outputRevisionRef.current
        );
        if (
          currentProjectIdRef.current !== id
          || currentExecutionIdRef.current !== executionId
        ) {
          return;
        }
        applyExecutionStatus(status, id, executionId);
        if (isTerminalExecutionStatus(status.status)) {
          refreshTerminalExecution(id, executionId, status.status);
          if (status.status === 'completed') {
            window.localStorage.removeItem(`codecrew_execution_${id}`);
            setActiveTab('code');
          }
        }
      } catch (pollError) {
        if (
          currentProjectIdRef.current === id
          && currentExecutionIdRef.current === executionId
        ) {
          setAgentStatus('running');
          setAgentMessages((prev) => [...prev, '[System]: Reconnecting to backend status...']);
        }
      } finally {
        if (pollInFlightRef.current === executionId) {
          pollInFlightRef.current = null;
        }
      }
    }, 2000);
  };

  useEffect(() => {
    let cancelled = false;
    const isCurrentProject = () => !cancelled && currentProjectIdRef.current === id;
    latestExecutionRequestRef.current = { projectId: id, promise: null };
    outputRevisionRef.current = 0;
    pollInFlightRef.current = null;
    executionTestRunIdRef.current = null;
    filesProjectIdRef.current = null;
    terminalRefreshKeyRef.current = null;
    projectCompletionSyncRef.current = null;
    currentExecutionIdRef.current = null;
    activeFileRef.current = '';
    setLoading(true);
    setError(null);
    setProject(null);
    setGeneratedFiles([]);
    setSelectedFileContent('');
    setActiveFile('');
    setPlannerResult(null);
    setArchitectResult(null);
    setCompletedAgents([]);
    setAgentMessages([]);
    setCurrentAgent('planner');
    setAgentStatus('standby');
    setAnalyzing(false);
    setAnalysisError(location.state?.workflowSubmissionError || null);
    setWorkflowExecutionStatus(null);
    setReviewSummary(null);
    setReviewFindings([]);
    setReviewQualityStatus(null);
    setDocumentationSummary(null);
    setDocumentationFiles([]);
    setDeploymentSummary(null);
    setDeploymentDetails(null);
    setTestRun(null);
    setTestPlan(null);
    setTestingStatus(null);
    setTestingErrors([]);
    setTestResults([]);
    setTestDataLoading(true);
    setTestDataError(null);
    setDebugResult(null);
    setFileListLoading(true);
    setFileListError(null);
    setFileContentLoading(false);
    setFileContentError(null);

    const fetchProjectAndRuns = async () => {
      let restoredProjectFiles = false;
      let historicalFiles = [];
      try {
        const data = await projectService.getProjectById(id);
        if (!isCurrentProject()) return;
        setProject(data);
        setLoadedProjectId(id);

        let latestExecution = null;
        let latestExecutionLookupFailed = false;
        try {
          latestExecution = await loadLatestWorkflowExecution(id);
        } catch (latestError) {
          if (latestError?.response?.status !== 404 && isCurrentProject()) {
            latestExecutionLookupFailed = true;
            console.warn('Could not fetch the latest workflow execution:', latestError);
          }
        }

        try {
          const runs = await agentService.getAgentRuns(id);
          if (!isCurrentProject()) return;
          const executionRuns = latestExecution?.execution_id
            ? runs.filter((run) => (
              run.output?.workflow_execution_id === latestExecution.execution_id
            ))
            : latestExecutionLookupFailed ? [] : runs;
          if (executionRuns && executionRuns.length > 0) {
            const latestRun = executionRuns.find((run) => (
              run.agent_name === 'phase2_graph' || run.output?.workflow_checkpoint
            )) || executionRuns.find((run) => (
              run.output?.generated_files?.length ||
              run.output?.planner ||
              run.output?.architect
            )) || executionRuns[0];
            if (latestRun.output) {
              setPlannerResult((current) => latestRun.output.planner || current);
              setArchitectResult((current) => latestRun.output.architect || current);
              const restoredFiles = [
                ...(latestRun.output.generated_files || []),
                ...(latestRun.output.documentation_files || []),
                ...(latestRun.output.deployment_files || [])
              ];
              if (restoredFiles.length > 0) {
                historicalFiles = restoredFiles;
                setGeneratedFiles(restoredFiles);
                restoredProjectFiles = true;
                filesProjectIdRef.current = id;
                const selected = restoredFiles[0];
                activeFileRef.current = selected.path;
                setActiveFile(selected.path);
              }
              if (latestRun.output.review_summary) {
                setReviewSummary(latestRun.output.review_summary);
              }
              if (latestRun.output.review_findings?.length) {
                setReviewFindings(latestRun.output.review_findings);
              }
              if (latestRun.output.quality_status) {
                setReviewQualityStatus(latestRun.output.quality_status);
              }
              if (latestRun.output.documentation_summary) {
                setDocumentationSummary(latestRun.output.documentation_summary);
              }
              if (latestRun.output.documentation_files?.length) {
                setDocumentationFiles(latestRun.output.documentation_files);
              }
              if (latestRun.output.deployment_summary) {
                setDeploymentSummary(latestRun.output.deployment_summary);
              }
              if (
                latestRun.output.deployment_env_vars
                || latestRun.output.deployment_missing_configuration
                || latestRun.output.deployment_instructions
                || latestRun.output.deployment_status
              ) {
                setDeploymentDetails({
                  envVars: latestRun.output.deployment_env_vars || [],
                  missingConfiguration: latestRun.output.deployment_missing_configuration || [],
                  instructions: latestRun.output.deployment_instructions || [],
                  status: latestRun.output.deployment_status || null
                });
              }
              const pipelineCompleted = latestRun.status === 'completed';
              const outputStatus = (name) => latestRun.output[`${name}_status`] === 'completed';
              if (!latestExecution?.execution_id && (pipelineCompleted || latestRun.status === 'failed')) {
                setCompletedAgents((prev) => Array.from(new Set([
                  ...prev,
                  ...(latestRun.output.planner && (pipelineCompleted || outputStatus('planner')) ? ['planner'] : []),
                  ...(latestRun.output.architect && (pipelineCompleted || outputStatus('architect')) ? ['architect'] : []),
                  ...(latestRun.output.generated_files?.length && (pipelineCompleted || outputStatus('developer')) ? ['developer'] : []),
                  ...(latestRun.output.documentation_files?.length && (pipelineCompleted || outputStatus('documentation')) ? ['documentation'] : []),
                  ...(latestRun.output.deployment_summary && (pipelineCompleted || outputStatus('deployment')) ? ['deployment'] : []),
                ])));
              }
              if (!latestExecution?.execution_id) {
                setAgentStatus(latestRun.status);
                if (latestRun.status === 'completed') {
                  setCurrentAgent('testing');
                }
              }

              if (latestRun.output.generated_files && latestRun.output.generated_files.length > 0) {
                const firstFile = latestRun.output.generated_files[0];
                activeFileRef.current = firstFile.path;
                setActiveFile(firstFile.path);
                setSelectedFileContent(firstFile.content || '');
              }
            }
          }
          const testRunnerRun = executionRuns.find((run) => (
            run.agent_name === 'phase_test_runner'
            && run.output?.test_run_id
          ));
          if (testRunnerRun?.output?.test_run_id) {
            executionTestRunIdRef.current = testRunnerRun.output.test_run_id;
          }
        } catch (e) {
          if (isCurrentProject()) {
            console.warn("Could not fetch historical agent runs:", e);
          }
        }
        try {
          const persistedFiles = await agentService.getProjectFiles(id);
          if (!isCurrentProject()) return;
          filesProjectIdRef.current = id;
          const availableFiles = persistedFiles?.length
            ? mergeGeneratedFiles(historicalFiles, persistedFiles)
            : historicalFiles;
          setGeneratedFiles(availableFiles || []);
          const selected = availableFiles?.find(
            (file) => file.path === activeFileRef.current
          ) || availableFiles?.[0];
          activeFileRef.current = selected?.path || '';
          setActiveFile(activeFileRef.current);
        } catch (e) {
          if (isCurrentProject()) {
            if (restoredProjectFiles) {
              filesProjectIdRef.current = id;
            }
            console.warn("Could not fetch persisted project files:", e);
            setFileListError(e.message || 'Could not load project files.');
          }
        }

        if (latestExecution?.execution_id && executionTestRunIdRef.current) {
          try {
            const detailed = await agentService.getTestRunDetail(
              id,
              executionTestRunIdRef.current
            );
            if (!isCurrentProject()) return;
            if (detailed) {
              setTestRun(detailed);
              setTestPlan(detailed.test_plan || null);
              setTestResults(detailed.test_results || []);
              if (detailed.status === 'completed') {
                setCompletedAgents((prev) => Array.from(new Set([...prev, 'testing'])));
              }
            }
          } catch (e) {
            if (isCurrentProject()) {
              console.warn('Could not fetch execution test results:', e);
              setTestDataError(e.message || 'Could not load test history.');
            }
          }
        } else if (!latestExecution?.execution_id && !latestExecutionLookupFailed) {
          try {
            const testRuns = await agentService.getTestRuns(id);
            if (!isCurrentProject()) return;
            if (testRuns && testRuns.length > 0) {
              const latestTestRun = testRuns[0];
              setTestRun(latestTestRun);
              setTestPlan(latestTestRun.test_plan || null);
              const detailed = await agentService.getTestRunDetail(id, latestTestRun.id);
              if (!isCurrentProject()) return;
              if (detailed && detailed.test_results) {
                setTestResults(detailed.test_results);
              }
              if (latestTestRun.status === 'completed') {
                setCompletedAgents((prev) => Array.from(new Set([...prev, 'testing'])));
              }
            }
          } catch (e) {
            if (isCurrentProject()) {
              console.warn('Could not fetch historical test runs:', e);
              setTestDataError(e.message || 'Could not load test history.');
            }
          }
        }

      } catch (err) {
        if (isCurrentProject()) {
          setError(err.message);
        }
      } finally {
        if (isCurrentProject()) {
          setLoading(false);
          setFileListLoading(false);
          setTestDataLoading(false);
        }
      }
    };

    if (id) {
      fetchProjectAndRuns();
    }
    return () => {
      cancelled = true;
    };
  }, [id, location.state?.workflowSubmissionError]);

  useEffect(() => {
    if (!id) return undefined;
    setWorkflowStatusReady(false);
    let cancelled = false;
    const isCurrentProject = () => !cancelled && currentProjectIdRef.current === id;
    const storageKey = `codecrew_execution_${id}`;
    let restoredExecutionId = window.localStorage.getItem(storageKey);

    const restore = async () => {
      try {
        const latest = await loadLatestWorkflowExecution(id);
        if (!isCurrentProject()) return;
        currentExecutionIdRef.current = latest.execution_id;
        applyExecutionStatus(latest, id, latest.execution_id);
        if (latest.status === 'queued' || latest.status === 'running') {
          restoredExecutionId = latest.execution_id;
          startExecutionPolling(restoredExecutionId);
        } else {
          setAnalyzing(false);
          if (canResumeWorkflow(latest.status)) {
            window.localStorage.setItem(storageKey, latest.execution_id);
          } else if (latest.status === 'completed') {
            window.localStorage.removeItem(storageKey);
          }
          refreshTerminalExecution(id, latest.execution_id, latest.status);
        }
      } catch (latestError) {
        if (!isCurrentProject()) return;
        if (restoredExecutionId) {
          try {
            const persisted = await agentService.getWorkflowExecution(
              id,
              restoredExecutionId,
              0
            );
            if (!isCurrentProject()) return;
            currentExecutionIdRef.current = restoredExecutionId;
            applyExecutionStatus(persisted, id, restoredExecutionId);
            if (persisted.status === 'queued' || persisted.status === 'running') {
              startExecutionPolling(restoredExecutionId);
            } else {
              if (persisted.status === 'completed') {
                window.localStorage.removeItem(storageKey);
              }
              refreshTerminalExecution(id, restoredExecutionId, persisted.status);
            }
          } catch (persistedError) {
            if (isCurrentProject()) {
              setAnalysisError(
                persistedError.message || 'Could not restore the saved workflow status.'
              );
              setAnalyzing(false);
            }
          }
        } else if (latestError?.response?.status !== 404) {
          setAnalysisError(latestError.message || 'Could not restore the latest workflow status.');
        }
      } finally {
        if (isCurrentProject()) {
          setWorkflowStatusReady(true);
        }
      }
    };
    restore();
    return () => {
      cancelled = true;
      stopExecutionPolling();
    };
  }, [id]);

  const handleDownload = async (kind) => {
    try {
      const { blob, filename } = await agentService.downloadProjectZip(id, kind);
      const url = window.URL.createObjectURL(blob);
      const link = document.createElement('a');
      link.href = url;
      link.download = filename;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setAnalysisError(err.message || 'Could not download the requested ZIP.');
    }
  };

  const workflowActionState = getWorkflowActionState({
    analyzing,
    status: workflowExecutionStatus,
    projectStatus: project?.status,
    statusReady: workflowStatusReady,
  });

  useEffect(() => {
    let cancelled = false;
    const target = generatedFiles.find((file) => file.path === activeFile) || generatedFiles[0];
    if (filesProjectIdRef.current !== id || !target) {
      setSelectedFileContent('');
      setFileContentLoading(false);
      setFileContentError(null);
      return () => {
        cancelled = true;
      };
    }

    if (target.path !== activeFile) {
      activeFileRef.current = target.path;
      setActiveFile(target.path);
    }
    if (typeof target.content === 'string') {
      setSelectedFileContent(target.content);
      setFileContentLoading(false);
      setFileContentError(null);
      return () => {
        cancelled = true;
      };
    }

    setSelectedFileContent('');
    setFileContentLoading(true);
    setFileContentError(null);
    workspaceDataLoaderRef.current.getFileContent(id, target)
      .then((result) => {
        if (cancelled || result.stale || currentProjectIdRef.current !== id) {
          return;
        }
        setSelectedFileContent(result.content);
      })
      .catch((contentError) => {
        if (!cancelled && currentProjectIdRef.current === id) {
          setFileContentError(contentError.message || 'Could not load file content.');
        }
      })
      .finally(() => {
        if (!cancelled && currentProjectIdRef.current === id) {
          setFileContentLoading(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [id, activeFile, generatedFiles]);

  if (loading || (!error && loadedProjectId !== id)) {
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
        <div className="flex max-w-full items-center overflow-x-auto rounded-xl border border-slate-800 bg-slate-950 p-1">
          <button
            onClick={() => setActiveTab('code')}
            className={`flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === 'code'
                ? 'border border-brand-500/30 bg-brand-500/10 text-white'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <Code2 className="w-3.5 h-3.5 text-brand-300" />
            <span>Code Editor</span>
          </button>

          <button
            onClick={() => setActiveTab('plan')}
            className={`flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === 'plan'
                ? 'border border-brand-500/30 bg-brand-500/10 text-white'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <ListTodo className="w-3.5 h-3.5 text-brand-300" />
            <span>Project Plan</span>
            {plannerResult && <span className="w-1.5 h-1.5 rounded-full bg-brand-400" />}
          </button>

          <button
            onClick={() => setActiveTab('architecture')}
            className={`flex shrink-0 items-center gap-1.5 rounded-lg px-3 py-1 text-xs font-medium transition-colors ${
              activeTab === 'architecture'
                ? 'border border-brand-500/30 bg-brand-500/10 text-white'
                : 'text-slate-400 hover:text-white'
            }`}
          >
            <Network className="w-3.5 h-3.5 text-brand-300" />
            <span>System Architecture</span>
            {architectResult && <span className="w-1.5 h-1.5 rounded-full bg-brand-400" />}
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
            disabled={
              !workflowStatusReady
              || !canSubmitWorkflow({
                analyzing,
                status: workflowExecutionStatus,
                projectStatus: project?.status,
              })
            }
            className="flex items-center gap-2 px-4 py-1.5 rounded-lg bg-gradient-to-r from-brand-600 to-indigo-600 hover:from-brand-500 hover:to-indigo-500 text-white font-semibold text-xs shadow-md shadow-brand-600/30 transition-all disabled:opacity-50"
          >
            {workflowActionState === 'running' ? (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Running Agents...</span>
              </>
            ) : workflowActionState === 'completed' ? (
              <>
                <CheckCircle2 className="w-3.5 h-3.5" />
                <span>Completed</span>
              </>
            ) : workflowActionState === 'resume' ? (
              <>
                <RefreshCw className="w-3.5 h-3.5" />
                <span>Resume Workflow</span>
              </>
            ) : workflowActionState === 'run' ? (
              <>
                <Sparkles className="w-3.5 h-3.5" />
                <span>Run AI Analysis</span>
              </>
            ) : (
              <>
                <Loader2 className="w-3.5 h-3.5 animate-spin" />
                <span>Checking Workflow...</span>
              </>
            )}
          </button>
          <button
            onClick={() => handleDownload('project')}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-brand-600 hover:bg-brand-500 text-white text-xs font-semibold"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden sm:inline">Download Complete Project (.ZIP)</span>
          </button>
          <button
            onClick={() => handleDownload('documentation')}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">Documentation (.ZIP)</span>
          </button>
          <button
            onClick={() => handleDownload('everything')}
            className="flex items-center gap-1.5 px-3 py-1.5 rounded-lg bg-slate-800 hover:bg-slate-700 text-slate-200 text-xs font-medium border border-slate-700"
          >
            <Download className="w-3.5 h-3.5" />
            <span className="hidden lg:inline">Everything (.ZIP)</span>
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
      {((reviewQualityStatus !== 'monitor_only'
        && (reviewSummary
          || reviewFindings.length > 0
          || reviewQualityStatus))
        || documentationSummary
        || documentationFiles.length > 0
        || deploymentSummary
        || deploymentDetails) && (
        <div className="border-b border-slate-800 bg-slate-950/60 px-4 py-2 text-xs text-slate-300 space-y-1">
          {reviewQualityStatus !== 'monitor_only' && reviewSummary && (
            <p><span className="text-amber-300">Review:</span> {reviewSummary}</p>
          )}
          {reviewQualityStatus !== 'monitor_only' && reviewQualityStatus && (
            <p><span className="text-amber-300">Review Status:</span> {reviewQualityStatus}</p>
          )}
          {reviewQualityStatus !== 'monitor_only' && reviewFindings.length > 0 && (
            <ul aria-label="Review findings" className="space-y-1">
              {reviewFindings.map((finding, index) => (
                <li key={`${finding.category || finding.file_path || 'finding'}-${index}`}>
                  <span className="text-amber-200">
                    {[finding.severity, finding.category].filter(Boolean).join(' · ')}
                  </span>
                  {finding.description && <span> {finding.description}</span>}
                  {finding.suggestion && (
                    <span className="text-slate-400"> — {finding.suggestion}</span>
                  )}
                  {finding.file_path && (
                    <span className="ml-1 font-mono text-slate-500">({finding.file_path})</span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {(documentationSummary || documentationFiles.length > 0) && (
            <p>
              <span className="text-teal-300">Documentation:</span>{' '}
              {documentationSummary || `${documentationFiles.length} artifact(s) generated.`}
            </p>
          )}
          {deploymentSummary && <p><span className="text-cyan-300">Deployment:</span> {deploymentSummary}</p>}
          {deploymentDetails?.status && (
            <p><span className="text-cyan-300">Deployment Status:</span> {deploymentDetails.status}</p>
          )}
          {deploymentDetails?.missingConfiguration?.length > 0 && (
            <p>
              <span className="text-cyan-300">Missing Configuration:</span>{' '}
              {deploymentDetails.missingConfiguration.join(', ')}
            </p>
          )}
          {deploymentDetails?.envVars?.length > 0 && (
            <p>
              <span className="text-cyan-300">Environment Variables:</span>{' '}
              {deploymentDetails.envVars.join(', ')}
            </p>
          )}
          {deploymentDetails?.instructions?.length > 0 && (
            <ol className="list-decimal space-y-0.5 pl-5 text-slate-400">
              {deploymentDetails.instructions.map((instruction, index) => (
                <li key={`${index}-${instruction}`}>{instruction}</li>
              ))}
            </ol>
          )}
        </div>
      )}
      <div className="flex-1 min-h-0 flex flex-col overflow-hidden">
        <div className="flex-1 min-h-0 grid grid-cols-12 overflow-hidden">
        
        {/* Active Tab View */}
        <div className="col-span-12 min-w-0 h-full min-h-0 lg:col-span-9 2xl:col-span-10">
          {activeTab === 'code' && (
            <div className="grid grid-cols-12 h-full min-h-0">
              <div className="col-span-3 hidden h-full min-h-0 md:block">
                <FileExplorer
                  files={generatedFiles}
                  activeFile={activeFile}
                  onSelectFile={(path) => {
                    activeFileRef.current = path;
                    setActiveFile(path);
                  }}
                  loading={fileListLoading}
                  error={fileListError}
                />
              </div>
              <div className="col-span-12 h-full min-h-0 min-w-0 md:col-span-9">
                <CodeEditor
                  activeFile={activeFile}
                  fileContent={selectedFileContent}
                  fileName={activeFile?.split('/').pop() || activeFile}
                  loading={fileContentLoading}
                  error={fileContentError}
                  hasFile={generatedFiles.length > 0}
                />
              </div>
            </div>
          )}

          {activeTab === 'plan' && <ProjectPlanView plan={plannerResult} />}

          {activeTab === 'architecture' && <ArchitectureView architecture={architectResult} />}

        </div>

        {/* Right Agent Activity Sidebar */}
        <div className="col-span-3 hidden h-full min-h-0 min-w-0 lg:col-span-3 lg:block 2xl:col-span-2">
          <AgentActivity
            currentAgent={currentAgent}
            agentStatus={agentStatus}
            agentMessages={agentMessages}
            completedAgents={completedAgents}
            workflowExecutionStatus={workflowExecutionStatus}
          />
        </div>
        </div>
      </div>

    </div>
  );
};
