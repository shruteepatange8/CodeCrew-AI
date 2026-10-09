import api from './api';

export const agentService = {
  // POST /api/projects/:id/agents/analyze
  async analyzeProject(projectId) {
    const response = await api.post(`/projects/${projectId}/agents/analyze`, null, {
      timeout: 600000,
    });
    return response.data;
  },

  // GET /api/projects/:id/agents/runs
  async getAgentRuns(projectId) {
    const response = await api.get(`/projects/${projectId}/agents/runs`);
    return response.data;
  },

  async getProjectFiles(projectId) {
    const response = await api.get(`/projects/${projectId}/files`);
    return response.data;
  },

  async getProjectFile(projectId, fileId) {
    const response = await api.get(`/projects/${projectId}/files/${fileId}`);
    return response.data;
  },

  // POST /api/projects/:id/agents/test (Phase 4 Testing Agent)
  async testProject(projectId) {
    const response = await api.post(`/projects/${projectId}/agents/test`);
    return response.data;
  },

  async debugProject(projectId, testRunId) {
    const response = await api.post(`/projects/${projectId}/agents/debug`, {
      project_id: projectId,
      test_run_id: testRunId
    });
    return response.data;
  },

  // GET /api/projects/:id/tests/runs
  async getTestRuns(projectId) {
    const response = await api.get(`/projects/${projectId}/tests/runs`);
    return response.data;
  },

  // GET /api/projects/:id/tests/runs/:runId
  async getTestRunDetail(projectId, runId) {
    const response = await api.get(`/projects/${projectId}/tests/runs/${runId}`);
    return response.data;
  },

  // GET /api/projects/:id/tests/results
  async getTestResults(projectId) {
    const response = await api.get(`/projects/${projectId}/tests/results`);
    return response.data;
  }
};
