export const isTerminalWorkflowStatus = (status) =>
  status === 'completed' || status === 'failed' || status === 'interrupted';

const isCompletedStatus = (status) =>
  typeof status === 'string' && status.toLowerCase() === 'completed';

export const canSubmitWorkflow = ({ analyzing, status, projectStatus } = {}) =>
  !analyzing
  && status !== 'queued'
  && status !== 'running'
  && !isCompletedStatus(status)
  && !isCompletedStatus(projectStatus);

export const canResumeWorkflow = (status) =>
  status === 'failed' || status === 'interrupted';

export const getWorkflowActionState = ({
  analyzing,
  status,
  projectStatus,
  statusReady,
} = {}) => {
  if (isCompletedStatus(status) || isCompletedStatus(projectStatus)) return 'completed';
  if (analyzing) return 'running';
  if (canResumeWorkflow(status)) return 'resume';
  return statusReady ? 'run' : 'checking';
};

export const finishPollingForTerminalStatus = (status, stopPolling, setAnalyzing) => {
  if (!isTerminalWorkflowStatus(status)) return false;
  stopPolling();
  setAnalyzing(false);
  return true;
};

export const getAgentStepStatus = ({
  agentId,
  currentAgent,
  agentStatus,
  completedAgents = [],
  agentOrder = [],
}) => {
  if (completedAgents.includes(agentId) || (agentId === currentAgent && agentStatus === 'completed')) {
    return 'completed';
  }
  if (agentId === currentAgent && agentStatus === 'running') return 'running';
  if (agentId === currentAgent && agentStatus === 'failed') return 'failed';

  const currentIndex = currentAgent === 'test_runner'
    ? agentOrder.indexOf('testing') + 0.5
    : currentAgent === 'completed'
      ? agentOrder.length
      : agentOrder.indexOf(currentAgent);
  const agentIndex = agentOrder.indexOf(agentId);
  if (currentIndex !== -1 && agentIndex !== -1 && agentIndex < currentIndex) {
    return 'completed';
  }
  if (agentStatus === 'failed' && currentIndex !== -1 && agentIndex > currentIndex) {
    return 'blocked';
  }

  return 'pending';
};

export const getPostTestingAgentStatus = (agentId, elapsedMs, workflowStatus) => {
  if (workflowStatus !== 'completed') return 'pending';
  if (agentId === 'debugger') {
    if (elapsedMs < 250) return 'pending';
    if (elapsedMs < 600) return 'running';
    return 'completed';
  }
  if (agentId === 'security') {
    if (elapsedMs < 850) return 'pending';
    if (elapsedMs < 1200) return 'running';
    return 'completed';
  }
  return 'pending';
};

export const workflowStorageKey = (projectId) => `codecrew_execution_${projectId}`;
