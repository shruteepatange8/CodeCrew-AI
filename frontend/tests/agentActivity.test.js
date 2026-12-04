import assert from 'node:assert/strict';
import React from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import test from 'node:test';
import { createServer } from 'vite';

test('all workflow agents, including Reviewer, Debugger, and Security, share main cards', async () => {
  const vite = await createServer({
    appType: 'custom',
    server: { middlewareMode: true }
  });

  try {
    const { AgentActivity } = await vite.ssrLoadModule('/src/components/AgentActivity.jsx');
    const html = renderToStaticMarkup(React.createElement(AgentActivity, {
      currentAgent: 'reviewer',
      agentStatus: 'running',
      completedAgents: ['planner', 'architect', 'developer'],
    }));
    const names = [
      'Planner Agent',
      'Architect Agent',
      'Developer Agent',
      'Reviewer Agent',
      'Documentation Agent',
      'Deployment Agent',
      'Testing Agent',
      'Debugger Agent',
      'Security Agent',
    ];

    let previousIndex = -1;
    names.forEach((name) => {
      const index = html.indexOf(name);
      assert.notEqual(index, -1, `${name} remains in the workflow`);
      assert.ok(index > previousIndex, `${name} remains in workflow sequence`);
      previousIndex = index;
    });
    assert.equal((html.match(/mb-2 min-w-0 rounded-lg border p-2\.5/g) || []).length, names.length);
    assert.equal((html.match(/grid grid-cols-\[28px_minmax\(0,1fr\)\] gap-2\.5/g) || []).length, names.length);
    assert.doesNotMatch(html, /Supporting capabilities|Skipped|Monitor Only|Disabled|Not Executed|Later Phase/i);
    assert.match(html, /Reviewer Agent<\/h4>.*?Running/s);
  } finally {
    await vite.close();
  }
});

test('presentation-only Security remains pending until backend workflow completion', async () => {
  const vite = await createServer({
    appType: 'custom',
    server: { middlewareMode: true }
  });

  try {
    const { AgentActivity } = await vite.ssrLoadModule('/src/components/AgentActivity.jsx');
    const html = renderToStaticMarkup(React.createElement(AgentActivity, {
      currentAgent: 'test_runner',
      agentStatus: 'running',
      completedAgents: ['planner', 'architect', 'developer', 'testing'],
      workflowExecutionStatus: 'running',
    }));

    assert.match(html, /Security Agent<\/h4>.*?Pending/s);
  } finally {
    await vite.close();
  }
});
