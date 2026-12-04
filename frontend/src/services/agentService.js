import api from './api';

export const agentService = {
  // POST /api/projects/:id/agents/analyze
  async analyzeProject(projectId, retry = false) {
    const response = await api.post(`/projects/${projectId}/agents/analyze${retry ? '?retry=true' : ''}`, null, {
      timeout: 15000,
    });
    return response.data;
  },

  async getWorkflowExecution(projectId, executionId, afterOutputRevision = 0) {
    const response = await api.get(`/projects/${projectId}/agents/executions/${executionId}`, {
      params: { after_output_revision: afterOutputRevision },
      timeout: 15000,
    });
    return response.data;
  },

  async getLatestWorkflowExecution(projectId, afterOutputRevision = 0) {
    const response = await api.get(`/projects/${projectId}/agents/executions`, {
      params: { after_output_revision: afterOutputRevision },
      timeout: 15000,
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

  async downloadProjectZip(projectId, kind) {
    const response = await api.get(`/projects/${projectId}/download/${kind}`, {
      responseType: 'blob',
      timeout: 60000,
    });
    const disposition = response.headers['content-disposition'] || '';
    const filenameMatch = disposition.match(/filename="([^"]+)"/i);
    return {
      blob: response.data,
      filename: filenameMatch?.[1] || `project-${kind}.zip`,
    };
  },

  // POST /api/projects/:id/agents/test (Phase 4 Testing Agent)
  async testProject(projectId) {
    const response = await api.post(`/projects/${projectId}/agents/test`, null, {
      timeout: 600000,
    });
    return response.data;
  },

  async debugProject(projectId, testRunId) {
    const response = await api.post(`/projects/${projectId}/agents/debug`, {
      project_id: projectId,
      test_run_id: testRunId
    }, {
      timeout: 600000,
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
  },

  async getKnowledgeStatus(projectId) {
    const response = await api.get(`/projects/${projectId}/knowledge/status`);
    return response.data;
  },

  async indexKnowledge(projectId) {
    const response = await api.post(`/projects/${projectId}/knowledge/index`);
    return response.data;
  },

  async uploadKnowledgeDocument(projectId, file) {
    const formData = new FormData();
    formData.append('document', file);
    const response = await api.post(`/projects/${projectId}/knowledge/documents`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    });
    return response.data;
  },

  async searchKnowledge(projectId, query) {
    const response = await api.post(`/projects/${projectId}/knowledge/search`, { query });
    return response.data;
  }
};
