import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  isTerminalExecutionStatus,
  ProjectWorkspaceDataLoader
} from '../src/utils/projectWorkspaceData.js';

test('terminal refresh finds files generated after the workspace was opened', async () => {
  let persistedFiles = [];
  let filesRequestCount = 0;
  const service = {
    getAgentRuns: async () => [],
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async () => {
      filesRequestCount += 1;
      return persistedFiles;
    },
    getProjectFile: async () => ({ content: 'print("generated")' })
  };
  const loader = new ProjectWorkspaceDataLoader(service);
  loader.setProjectId('project-a');

  const initial = await loader.refresh('project-a', null);
  assert.deepEqual(initial.files, []);

  persistedFiles = [{ id: 'file-a', path: 'backend/main.py' }];
  assert.equal(isTerminalExecutionStatus('failed'), true);
  const terminalRefresh = await loader.refreshTerminal(
    'project-a',
    'failed-execution',
    'failed'
  );

  assert.equal(filesRequestCount, 2);
  assert.deepEqual(terminalRefresh.files, persistedFiles);
  const loaded = await loader.getFileContent('project-a', terminalRefresh.files[0]);
  assert.equal(loaded.content, 'print("generated")');
});

test('non-terminal executions do not trigger persisted-file refreshes', async () => {
  let requestCount = 0;
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => {
      requestCount += 1;
      return [];
    },
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async () => [],
    getProjectFile: async () => ({ content: '' })
  });
  loader.setProjectId('project-a');

  const result = await loader.refreshTerminal('project-a', 'running-execution', 'running');

  assert.equal(result.skipped, true);
  assert.equal(requestCount, 0);
});

test('metadata-only file content is fetched once and returned for the editor', async () => {
  let detailRequestCount = 0;
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [],
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async () => [],
    getProjectFile: async () => {
      detailRequestCount += 1;
      return { id: 'file-a', content: 'export const value = 42;' };
    }
  });
  loader.setProjectId('project-a');

  const file = { id: 'file-a', path: 'src/value.js' };
  const [first, second] = await Promise.all([
    loader.getFileContent('project-a', file),
    loader.getFileContent('project-a', file)
  ]);

  assert.equal(detailRequestCount, 1);
  assert.equal(first.content, 'export const value = 42;');
  assert.equal(second.content, first.content);
});

test('switching projects discards in-flight refresh data from the previous project', async () => {
  let resolveOldRuns;
  const service = {
    getAgentRuns: (projectId) => (
      projectId === 'project-a'
        ? new Promise((resolve) => { resolveOldRuns = resolve; })
        : Promise.resolve([])
    ),
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async (projectId) => [{ id: projectId, path: `${projectId}/main.py` }],
    getProjectFile: async () => ({ content: '' })
  };
  const loader = new ProjectWorkspaceDataLoader(service);
  loader.setProjectId('project-a');
  const oldRefresh = loader.refresh('project-a', 'execution-a');
  await Promise.resolve();

  loader.setProjectId('project-b');
  const currentRefresh = await loader.refresh('project-b', 'execution-b');
  resolveOldRuns([]);
  const staleRefresh = await oldRefresh;

  assert.equal(currentRefresh.files[0].path, 'project-b/main.py');
  assert.equal(staleRefresh.stale, true);
});

test('switching executions ignores stale file-detail responses', async () => {
  let resolveOldContent;
  let detailRequestCount = 0;
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [],
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async () => [],
    getProjectFile: async () => {
      detailRequestCount += 1;
      if (detailRequestCount === 1) {
        return new Promise((resolve) => { resolveOldContent = resolve; });
      }
      return { content: 'new execution content' };
    }
  });
  loader.setProjectId('project-a');
  const file = { id: 'file-a', path: 'src/main.js' };
  const oldContent = loader.getFileContent('project-a', file);
  await Promise.resolve();

  await loader.refreshTerminal('project-a', 'execution-b', 'failed');
  const currentContent = await loader.getFileContent('project-a', file);
  resolveOldContent({ content: 'old execution content' });
  const staleContent = await oldContent;

  assert.equal(currentContent.content, 'new execution content');
  assert.equal(staleContent.stale, true);
  assert.equal(detailRequestCount, 2);
});

test('switching executions discards an older terminal file-list refresh', async () => {
  let resolveOldRuns;
  let runsRequestCount = 0;
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: () => {
      runsRequestCount += 1;
      return runsRequestCount === 1
        ? new Promise((resolve) => { resolveOldRuns = resolve; })
        : Promise.resolve([]);
    },
    getTestRuns: async () => [],
    getTestRunDetail: async () => null,
    getProjectFiles: async () => [{ id: 'file-b', path: 'current/main.py' }],
    getProjectFile: async () => ({ content: '' })
  });
  loader.setProjectId('project-a');
  const oldRefresh = loader.refreshTerminal('project-a', 'execution-a', 'failed');
  await Promise.resolve();

  const currentRefresh = await loader.refreshTerminal(
    'project-a',
    'execution-b',
    'completed'
  );
  resolveOldRuns([]);
  const staleRefresh = await oldRefresh;

  assert.equal(currentRefresh.files[0].path, 'current/main.py');
  assert.equal(staleRefresh.stale, true);
});

test('terminal refresh loads the latest test run details', async () => {
  const calls = [];
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [],
    getProjectFiles: async () => [],
    getTestRuns: async () => [{ id: 'test-run-a', status: 'failed', failed_tests: 1 }],
    getTestRunDetail: async (projectId, runId) => {
      calls.push([projectId, runId]);
      return {
        id: runId,
        status: 'failed',
        test_plan: { test_suites: [{ name: 'Invoice API' }] },
        test_results: [{ test_name: 'test_invoice_list', status: 'failed' }]
      };
    }
  });
  loader.setProjectId('project-a');

  const result = await loader.refreshTerminal('project-a', 'execution-a', 'failed');

  assert.deepEqual(calls, [['project-a', 'test-run-a']]);
  assert.equal(result.testRun.id, 'test-run-a');
  assert.equal(result.testResults[0].test_name, 'test_invoice_list');
});

test('terminal refresh selects only the test run associated with the current execution', async () => {
  const calls = [];
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [],
    getProjectFiles: async () => [],
    getTestRuns: async () => [
      { id: 'test-run-new', status: 'failed' },
      { id: 'test-run-old', status: 'completed' }
    ],
    getTestRunDetail: async (projectId, runId) => {
      calls.push([projectId, runId]);
      return { id: runId, test_results: [{ test_name: runId }] };
    }
  });
  loader.setProjectId('project-a');

  const current = await loader.refreshTerminal(
    'project-a',
    'execution-new',
    'failed',
    'test-run-new'
  );
  const withoutTestRun = await loader.refreshTerminal(
    'project-a',
    'execution-next',
    'failed',
    null
  );

  assert.deepEqual(calls, [['project-a', 'test-run-new']]);
  assert.equal(current.testRun.id, 'test-run-new');
  assert.equal(withoutTestRun.testRun, null);
  assert.deepEqual(withoutTestRun.testResults, []);
});

test('terminal file list falls back to execution-correlated agent output', async () => {
  const outputFiles = [{ path: 'src/patient-records.js', content: 'export const records = [];' }];
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [{
      agent_name: 'phase2_graph',
      output: {
        workflow_execution_id: 'execution-a',
        generated_files: outputFiles
      }
    }],
    getProjectFiles: async () => [],
    getTestRuns: async () => [],
    getTestRunDetail: async () => null
  });
  loader.setProjectId('project-a');

  const result = await loader.refreshTerminal('project-a', 'execution-a', 'failed');

  assert.deepEqual(result.files, outputFiles);
});

test('terminal refresh does not fall back to another tagged execution', async () => {
  const loader = new ProjectWorkspaceDataLoader({
    getAgentRuns: async () => [{
      agent_name: 'phase2_graph',
      output: {
        workflow_execution_id: 'execution-old',
        generated_files: [{ path: 'old/main.py', content: 'stale' }]
      }
    }],
    getProjectFiles: async () => [],
    getTestRuns: async () => [],
    getTestRunDetail: async () => null
  });
  loader.setProjectId('project-a');

  const result = await loader.refreshTerminal('project-a', 'execution-current', 'failed');

  assert.deepEqual(result.files, []);
});
