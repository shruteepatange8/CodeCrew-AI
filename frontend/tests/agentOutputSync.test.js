import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  acceptAgentOutputUpdates,
  mapAgentOutputUpdate,
  mergeGeneratedFiles
} from '../src/utils/agentOutputSync.js';

const update = (revision, stage, output, status = 'completed') => ({
  revision,
  project_id: 'project-a',
  execution_id: 'execution-a',
  agent_name: `phase_${stage}`,
  status,
  output
});

test('ordered persisted agent updates populate their corresponding workspace data', () => {
  const updates = [
    update(7, 'testing', {
      test_plan: { test_summary: 'API coverage', test_suites: [] },
      test_files: [{ path: 'tests/test_api.py', content: 'def test_api(): pass' }]
    }),
    update(2, 'architect', {
      architecture_result: { architecture_summary: 'Layered service' }
    }),
    update(1, 'planner', {
      planning_result: { project_summary: 'Inventory service' }
    }),
    update(3, 'developer', {
      developer_result: { project_summary: 'Generated service' },
      generated_files: [{ path: 'app.py', content: 'app = True' }]
    }),
    update(4, 'reviewer', {
      review_summary: 'Review complete',
      quality_status: 'review_required',
      review_findings: [{ severity: 'low', finding: 'Add API examples' }]
    }),
    update(5, 'documentation', {
      documentation_summary: 'Usage and architecture docs',
      documentation_files: [{ path: 'README.md', content: '# Service' }]
    }),
    update(6, 'deployment', {
      deployment_summary: 'Container configuration ready',
      deployment_files: [{ path: 'Dockerfile', content: 'FROM python:3.12' }]
    })
  ];

  const result = acceptAgentOutputUpdates(updates, {
    projectId: 'project-a',
    executionId: 'execution-a'
  });

  assert.equal(result.revision, 7);
  assert.deepEqual(result.updates.map((item) => item.agent_name), [
    'phase_planner',
    'phase_architect',
    'phase_developer',
    'phase_reviewer',
    'phase_documentation',
    'phase_deployment',
    'phase_testing'
  ]);
  assert.deepEqual(result.updates[0].workspacePatch.plannerResult, {
    project_summary: 'Inventory service'
  });
  assert.equal(result.updates[2].workspacePatch.generatedFiles[0].content, 'app = True');
  assert.equal(result.updates[3].workspacePatch.reviewFindings[0].severity, 'low');
  assert.equal(result.updates[3].workspacePatch.qualityStatus, 'review_required');
  assert.equal(result.updates[4].workspacePatch.documentationFiles[0].content, '# Service');
  assert.equal(result.updates[5].workspacePatch.deploymentFiles[0].content, 'FROM python:3.12');
  assert.equal(result.updates[6].workspacePatch.testPlan.test_summary, 'API coverage');
});

test('planner, architect, developer, and reviewer outputs are available at their own completion boundary', () => {
  const projectId = 'project-a';
  const executionId = 'execution-a';
  const planner = acceptAgentOutputUpdates([
    update(1, 'planner', {
      planning_result: { project_summary: 'First persisted output' }
    })
  ], { projectId, executionId });
  const architect = acceptAgentOutputUpdates([
    update(2, 'architect', {
      architecture_result: { architecture_summary: 'Second persisted output' }
    })
  ], { projectId, executionId, afterRevision: planner.revision });
  const developer = acceptAgentOutputUpdates([
    update(3, 'developer', {
      generated_files: [{ path: 'src/main.js', content: 'export const ready = true;' }]
    })
  ], { projectId, executionId, afterRevision: architect.revision });
  const reviewer = acceptAgentOutputUpdates([
    update(4, 'reviewer', {
      review_summary: 'Review complete',
      review_findings: [{ description: 'One actionable finding' }]
    })
  ], { projectId, executionId, afterRevision: developer.revision });

  assert.deepEqual(Object.keys(planner.updates[0].workspacePatch), ['plannerResult']);
  assert.deepEqual(Object.keys(architect.updates[0].workspacePatch), ['architectResult']);
  assert.equal(developer.updates[0].workspacePatch.generatedFiles[0].content, 'export const ready = true;');
  assert.equal(reviewer.updates[0].workspacePatch.reviewSummary, 'Review complete');
});

test('test runner, debugger, and patch updates expose each correction iteration', () => {
  const runner = mapAgentOutputUpdate(update(1, 'test_runner', {
    test_run_id: 'test-run-a',
    status: 'failed',
    test_results: { total: 1, passed: 0, failed: 1, errors: 0 },
    results: [{ test_name: 'test_api', status: 'failed' }],
    failed_tests: [{ test_name: 'test_api', error_message: 'Expected 200' }]
  }));
  const debuggerUpdate = mapAgentOutputUpdate(update(2, 'debugger', {
    debugger_result: {
      status: 'fix_available',
      root_cause: 'Incorrect response code',
      affected_files: ['app.py']
    },
    debug_history: [{ iteration: 1 }],
    debugging_status: 'patched'
  }));
  const patch = mapAgentOutputUpdate(update(3, 'patch', {
    applied_patches: ['app.py'],
    debugging_status: 'patched',
    generated_files: [{ path: 'app.py', content: 'app = fixed' }]
  }));

  assert.equal(runner.testRun.id, 'test-run-a');
  assert.equal(runner.testRun.status, 'failed');
  assert.equal(runner.testResults[0].test_name, 'test_api');
  assert.deepEqual(debuggerUpdate.debugResult.root_causes, ['Incorrect response code']);
  assert.equal(debuggerUpdate.debugResult.debug_iterations, 1);
  assert.equal(debuggerUpdate.debugResult.debugging_status, 'patched');
  assert.deepEqual(patch.debugResult.applied_patches, ['app.py']);
  assert.equal(patch.generatedFiles[0].content, 'app = fixed');
});

test('failed or empty updates preserve previously completed output', () => {
  const failed = mapAgentOutputUpdate(update(2, 'developer', {
    developer_result: null,
    generated_files: []
  }, 'failed'));
  const completedEmpty = mapAgentOutputUpdate(update(3, 'reviewer', {
    review_summary: 'Review completed',
    review_findings: []
  }));

  assert.deepEqual(failed, {});
  assert.deepEqual(completedEmpty, {
    reviewSummary: 'Review completed'
  });
});

test('replay restores persisted outputs and rejects duplicates or other execution data', () => {
  const updates = [
    update(1, 'planner', {
      planning_result: { project_summary: 'Current plan' }
    }),
    update(2, 'architect', {
      architecture_result: { architecture_summary: 'Current architecture' }
    }),
    { ...update(3, 'developer', { generated_files: [] }), execution_id: 'execution-old' },
    update(4, 'reviewer', { review_summary: 'Current review' })
  ];

  const restored = acceptAgentOutputUpdates(updates, {
    projectId: 'project-a',
    executionId: 'execution-a',
    afterRevision: 0
  });
  const nextPoll = acceptAgentOutputUpdates(updates, {
    projectId: 'project-a',
    executionId: 'execution-a',
    afterRevision: restored.revision
  });

  assert.deepEqual(restored.updates.map((item) => item.revision), [1, 2, 4]);
  assert.equal(restored.revision, 4);
  assert.deepEqual(nextPoll.updates, []);
  assert.equal(nextPoll.revision, 4);
});

test('generated files merge by path without empty content erasing prior files', () => {
  const merged = mergeGeneratedFiles(
    [
      { path: 'app.py', id: 'file-a', content: 'previous valid content' },
      { path: 'README.md', content: '# Existing docs' }
    ],
    [
      { path: 'app.py', content: '' },
      { path: 'tests/test_app.py', content: 'def test_app(): pass' }
    ]
  );

  assert.equal(merged.length, 3);
  assert.equal(merged[0].id, 'file-a');
  assert.equal(merged[0].content, 'previous valid content');
  assert.equal(merged[2].content, 'def test_app(): pass');
});
