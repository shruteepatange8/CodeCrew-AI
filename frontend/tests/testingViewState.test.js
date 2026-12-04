import test from 'node:test';
import assert from 'node:assert/strict';
import { canRunTestSuite, getTestAgentStatus } from '../src/components/testingViewState.js';

test('enables test execution after reopening generated files', () => {
  assert.equal(canRunTestSuite({ running: false, hasGeneratedFiles: true }), true);
});

test('disables test execution only while running or without generated files', () => {
  assert.equal(canRunTestSuite({ running: true, hasGeneratedFiles: true }), false);
  assert.equal(canRunTestSuite({ running: false, hasGeneratedFiles: false }), false);
});

test('only a completed test run is shown as completed', () => {
  assert.equal(getTestAgentStatus('completed'), 'completed');
  assert.equal(getTestAgentStatus('failed'), 'failed');
  assert.equal(getTestAgentStatus('timeout'), 'failed');
});
