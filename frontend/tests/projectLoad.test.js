import assert from 'node:assert/strict';
import axios from 'axios';
import test from 'node:test';
import { runProjectLoadEffect } from '../src/context/projectLoad.js';
import { attachFirebaseAuthInterceptor } from '../src/services/authToken.js';

test('starts the initial dashboard load only after auth restoration and uses its ID token', async () => {
  let releaseAuthReady;
  const authReady = new Promise((resolve) => {
    releaseAuthReady = resolve;
  });
  const user = { uid: 'user-1' };
  const auth = {
    currentUser: null,
    authStateReady: () => authReady,
  };
  let requestCount = 0;
  let healthCheckCount = 0;
  let authorization;
  const client = axios.create({
    adapter: async (config) => {
      requestCount += 1;
      authorization = config.headers.get('Authorization');
      return { config, data: [], headers: {}, status: 200, statusText: 'OK' };
    },
  });
  attachFirebaseAuthInterceptor(client, auth, async (currentUser) => {
    assert.equal(currentUser, user);
    return 'restored-user-token';
  });

  let initializing = true;
  const runLoad = () => runProjectLoadEffect({
    initializing,
    authenticated: true,
    checkHealth: () => {
      healthCheckCount += 1;
    },
    fetchProjects: () => client.get('/projects'),
    onUnauthenticated: () => assert.fail('authenticated user was treated as signed out'),
  });

  runLoad();
  assert.equal(requestCount, 0);
  assert.equal(healthCheckCount, 0);

  auth.currentUser = user;
  releaseAuthReady();
  initializing = false;
  runLoad();
  await new Promise((resolve) => setImmediate(resolve));

  assert.equal(requestCount, 1);
  assert.equal(healthCheckCount, 1);
  assert.equal(authorization, 'Bearer restored-user-token');
});
