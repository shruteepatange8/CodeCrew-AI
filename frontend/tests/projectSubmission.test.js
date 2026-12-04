import assert from 'node:assert/strict';
import test from 'node:test';
import { runProjectCreationOnce } from '../src/utils/projectSubmission.js';

test('rapid project submissions share one in-flight create request', async () => {
  let releaseCreate;
  let createCount = 0;
  const inFlightRef = { current: null };
  const createRequest = () => {
    createCount += 1;
    return new Promise((resolve) => {
      releaseCreate = resolve;
    });
  };

  const first = runProjectCreationOnce(inFlightRef, createRequest);
  const duplicate = runProjectCreationOnce(inFlightRef, createRequest);
  assert.equal(duplicate, null);
  await new Promise((resolve) => setImmediate(resolve));
  assert.equal(createCount, 1);

  releaseCreate({ id: 'project-1' });
  assert.deepEqual(await first, { id: 'project-1' });
  await Promise.resolve();
  assert.equal(inFlightRef.current, null);
});

test('failed project creation releases the lock for a safe retry', async () => {
  const inFlightRef = { current: null };
  const first = runProjectCreationOnce(inFlightRef, async () => {
    throw new Error('database unavailable');
  });
  await assert.rejects(first, /database unavailable/);
  await Promise.resolve();
  assert.equal(inFlightRef.current, null);
  assert.deepEqual(
    await runProjectCreationOnce(inFlightRef, async () => ({ id: 'project-1' })),
    { id: 'project-1' }
  );
});
