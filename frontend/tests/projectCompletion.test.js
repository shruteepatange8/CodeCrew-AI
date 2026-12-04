import assert from 'node:assert/strict';
import test from 'node:test';
import { synchronizeCompletedProject } from '../src/utils/projectCompletion.js';

test('uses the persisted completed project and refreshes the dashboard list', async () => {
  const calls = [];
  const project = { id: 'project-1', status: 'completed' };
  const result = await synchronizeCompletedProject(
    'project-1',
    {
      getProjectById: async (projectId) => {
        calls.push(['get', projectId]);
        return project;
      },
    },
    async () => calls.push(['refresh'])
  );

  assert.equal(result, project);
  assert.deepEqual(calls, [['get', 'project-1'], ['refresh']]);
});

test('does not treat a non-completed backend project as completed', async () => {
  let refreshed = false;
  await assert.rejects(
    synchronizeCompletedProject(
      'project-1',
      { getProjectById: async () => ({ id: 'project-1', status: 'planning' }) },
      async () => {
        refreshed = true;
      }
    ),
    /project record is not marked completed/
  );
  assert.equal(refreshed, false);
});
