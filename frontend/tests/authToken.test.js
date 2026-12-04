import assert from 'node:assert/strict';
import axios from 'axios';
import test from 'node:test';
import { attachFirebaseAuthInterceptor } from '../src/services/authToken.js';

const createClient = (onRequest) => axios.create({
  adapter: async (config) => {
    onRequest(config);
    return { config, data: {}, headers: {}, status: 200, statusText: 'OK' };
  }
});

test('waits for Firebase restoration and sends a fresh Bearer token', async () => {
  let releaseAuthReady;
  const authReady = new Promise((resolve) => {
    releaseAuthReady = resolve;
  });
  const user = { uid: 'user-1' };
  const headers = [];
  const auth = {
    currentUser: null,
    authStateReady: () => authReady,
  };
  const client = createClient((config) => {
    headers.push(config.headers.get('Authorization'));
  });
  const tokenUsers = [];
  attachFirebaseAuthInterceptor(client, auth, async (currentUser) => {
    tokenUsers.push(currentUser);
    return `id-token-${tokenUsers.length}`;
  });

  const request = client.get('/api/projects', {
    headers: { Authorization: 'Bearer stale-token' },
  });
  await new Promise((resolve) => setImmediate(resolve));
  auth.currentUser = user;
  releaseAuthReady();
  await request;
  await client.get('/api/projects');

  assert.deepEqual(tokenUsers, [user, user]);
  assert.deepEqual(headers, ['Bearer id-token-1', 'Bearer id-token-2']);
});

test('does not send a stale Authorization header after logout', async () => {
  const auth = {
    currentUser: null,
    authStateReady: async () => {},
  };
  const client = createClient((config) => {
    assert.equal(config.headers.get('Authorization'), undefined);
  });
  attachFirebaseAuthInterceptor(client, auth, async () => 'unused-token');

  await client.get('/api/health', {
    headers: { Authorization: 'Bearer stale-token' },
  });
});

test('rejects the request when fresh token acquisition fails', async () => {
  let adapterCalled = false;
  const client = createClient(() => {
    adapterCalled = true;
  });
  attachFirebaseAuthInterceptor(
    client,
    { currentUser: { uid: 'user-1' }, authStateReady: async () => {} },
    async () => {
      throw new Error('Firebase token refresh failed');
    }
  );

  await assert.rejects(client.get('/api/projects'), /Firebase token refresh failed/);
  assert.equal(adapterCalled, false);
});
