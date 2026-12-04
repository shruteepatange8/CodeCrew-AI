import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import test from 'node:test';
import { createServer } from 'vite';

test('TestingView renders empty and loading states without execution results', async () => {
  const vite = await createServer({
    appType: 'custom',
    server: { middlewareMode: true }
  });

  try {
    const { TestingView } = await vite.ssrLoadModule('/src/components/TestingView.jsx');
    const render = (props) => renderToStaticMarkup(React.createElement(TestingView, props));

    assert.match(render({ testResults: [] }), /No Tests Executed Yet/);
    assert.match(render({ testResults: [], loading: true }), /Loading persisted test results/);
  } finally {
    await vite.close();
  }
});

test('TestingView renders persisted failed results and their diagnostics', async () => {
  const vite = await createServer({
    appType: 'custom',
    server: { middlewareMode: true }
  });

  try {
    const { TestingView } = await vite.ssrLoadModule('/src/components/TestingView.jsx');
    const html = renderToStaticMarkup(React.createElement(TestingView, {
      testResults: [{
        id: 'result-1',
        test_name: 'test_saved_result',
        status: 'failed',
        error_message: 'expected response status 200'
      }]
    }));

    assert.match(html, /test_saved_result/);
    assert.match(html, /Failure Diagnostics/);
    assert.match(html, /expected response status 200/);
  } finally {
    await vite.close();
  }
});
