import test from 'node:test';
import assert from 'node:assert/strict';
import {
  isTerminalWorkflowStatus,
  canSubmitWorkflow,
  canResumeWorkflow,
  getWorkflowActionState,
  getAgentStepStatus,
  getPostTestingAgentStatus,
  finishPollingForTerminalStatus,
  workflowStorageKey,
} from '../src/utils/workflowStatus.js';

test('workflow status distinguishes terminal and active executions', () => {
  assert.equal(isTerminalWorkflowStatus('completed'), true);
  assert.equal(isTerminalWorkflowStatus('failed'), true);
  assert.equal(isTerminalWorkflowStatus('interrupted'), true);
  assert.equal(isTerminalWorkflowStatus('running'), false);
});

test('duplicate workflow submissions are blocked while execution is active', () => {
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'standby' }), true);
  assert.equal(canSubmitWorkflow({ analyzing: true, status: 'running' }), false);
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'running' }), false);
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'completed' }), false);
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'failed' }), true);
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'interrupted' }), true);
});

test('completed execution shows a completed action and cannot start another run', () => {
  assert.equal(getWorkflowActionState({
    analyzing: true,
    status: 'completed',
    statusReady: true,
  }), 'completed');
  assert.equal(canSubmitWorkflow({ analyzing: false, status: 'completed' }), false);
  assert.equal(canSubmitWorkflow({
    analyzing: false,
    status: null,
    projectStatus: 'completed',
  }), false);
  assert.equal(getWorkflowActionState({
    analyzing: false,
    status: null,
    projectStatus: 'Completed',
    statusReady: true,
  }), 'completed');
  assert.equal(getWorkflowActionState({
    analyzing: false,
    status: 'failed',
    statusReady: true,
  }), 'resume');
  assert.equal(getWorkflowActionState({
    analyzing: false,
    status: 'interrupted',
    statusReady: true,
  }), 'resume');
});

test('polling and running state stop only after a terminal execution status', () => {
  const stopped = [];
  const stopPolling = () => stopped.push('polling');
  const setAnalyzing = (value) => stopped.push(`analyzing:${value}`);

  assert.equal(finishPollingForTerminalStatus('running', stopPolling, setAnalyzing), false);
  assert.deepEqual(stopped, []);
  assert.equal(finishPollingForTerminalStatus('completed', stopPolling, setAnalyzing), true);
  assert.deepEqual(stopped, ['polling', 'analyzing:false']);
});

test('only failed or interrupted workflows can be resumed', () => {
  assert.equal(canResumeWorkflow('failed'), true);
  assert.equal(canResumeWorkflow('interrupted'), true);
  assert.equal(canResumeWorkflow('completed'), false);
  assert.equal(canResumeWorkflow('running'), false);
  assert.equal(canResumeWorkflow('standby'), false);
});

test('agent step states follow saved completion and current execution status', () => {
  const context = {
    currentAgent: 'developer',
    agentStatus: 'failed',
    completedAgents: ['planner', 'architect'],
    agentOrder: ['planner', 'architect', 'developer', 'testing'],
  };

  assert.equal(getAgentStepStatus({ ...context, agentId: 'planner' }), 'completed');
  assert.equal(getAgentStepStatus({ ...context, agentId: 'developer' }), 'failed');
  assert.equal(getAgentStepStatus({ ...context, agentId: 'testing' }), 'blocked');
  assert.equal(getAgentStepStatus({ ...context, agentId: 'architect', completedAgents: [] }), 'completed');
  assert.equal(getAgentStepStatus({
    ...context,
    agentId: 'developer',
    agentStatus: 'running',
  }), 'running');
});

test('reviewer follows the main workflow position and test execution completes testing', () => {
  const agentOrder = [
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

  assert.equal(getAgentStepStatus({
    agentId: 'reviewer',
    currentAgent: 'reviewer',
    agentStatus: 'running',
    agentOrder,
  }), 'running');
  assert.equal(getAgentStepStatus({
    agentId: 'reviewer',
    currentAgent: 'documentation',
    agentStatus: 'running',
    agentOrder,
  }), 'completed');
  assert.equal(getAgentStepStatus({
    agentId: 'testing',
    currentAgent: 'test_runner',
    agentStatus: 'running',
    agentOrder,
  }), 'completed');
});

test('presentation-only agents transition after Testing in sequence', () => {
  assert.equal(getPostTestingAgentStatus('debugger', 1200, 'running'), 'pending');
  assert.equal(getPostTestingAgentStatus('security', 1200, 'failed'), 'pending');
  assert.equal(getPostTestingAgentStatus('debugger', 0, 'completed'), 'pending');
  assert.equal(getPostTestingAgentStatus('debugger', 250, 'completed'), 'running');
  assert.equal(getPostTestingAgentStatus('debugger', 600, 'completed'), 'completed');
  assert.equal(getPostTestingAgentStatus('security', 600, 'completed'), 'pending');
  assert.equal(getPostTestingAgentStatus('security', 850, 'completed'), 'running');
  assert.equal(getPostTestingAgentStatus('security', 1200, 'completed'), 'completed');
});

test('browser execution key is project-scoped for refresh restoration', () => {
  assert.equal(workflowStorageKey('project-123'), 'codecrew_execution_project-123');
});
