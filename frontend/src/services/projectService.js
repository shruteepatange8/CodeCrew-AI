import api from './api';

export const projectService = {
  // GET /api/health
  async getHealth() {
    const response = await api.get('/health');
    return response.data;
  },

  // GET /api/projects
  async getProjects() {
    const response = await api.get('/projects');
    return response.data;
  },

  // GET /api/projects/:id
  async getProjectById(id) {
    const response = await api.get(`/projects/${id}`);
    return response.data;
  },

  // POST /api/projects
  async createProject(projectData, idempotencyKey) {
    const response = await api.post('/projects', projectData, {
      headers: idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {},
    });
    return response.data;
  },

  // PUT /api/projects/:id
  async updateProject(id, updateData) {
    const response = await api.put(`/projects/${id}`, updateData);
    return response.data;
  },

  // DELETE /api/projects/:id
  async deleteProject(id) {
    await api.delete(`/projects/${id}`);
    return true;
  }
};
