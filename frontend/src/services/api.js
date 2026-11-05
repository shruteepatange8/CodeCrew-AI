import axios from 'axios';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001/api';

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 10000,
});

// Response interceptor for graceful error handling

// Request interceptor to attach Firebase ID token
api.interceptors.request.use(async (config) => {
  try {
    const user = (await import('../firebase')).auth.currentUser;
    if (user) {
      const { getIdToken } = await import('firebase/auth');
      const token = await getIdToken(user);
      config.headers = config.headers || {};
      config.headers.Authorization = `Bearer ${token}`;
    }
  } catch (e) {
    console.error('Failed to attach auth token', e);
  }
  return config;
}, (error) => Promise.reject(error));
api.interceptors.response.use(
  (response) => response,
  (error) => {
    let errorMessage = 'An unexpected error occurred.';
    let errorCode = error.code;
    if (error.response) {
      errorMessage = error.response.data?.detail || `Error ${error.response.status}: Server responded with error`;
    } else if (error.request) {
      if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') {
        const isAnalysisRequest = error.config?.url?.includes('/agents/analyze');
        errorMessage = isAnalysisRequest
          ? 'AI analysis is still processing or exceeded the frontend wait limit.'
          : 'The request exceeded the frontend wait limit.';
        errorCode = isAnalysisRequest ? 'AI_ANALYSIS_TIMEOUT' : 'REQUEST_TIMEOUT';
      } else {
        errorMessage = 'Network error: Cannot reach the CodeCrew AI backend server.';
      }
    } else {
      errorMessage = error.message;
    }
    console.error('API Error:', errorMessage);
    const normalizedError = new Error(errorMessage);
    normalizedError.code = errorCode;
    normalizedError.response = error.response;
    normalizedError.isTimeout = errorCode === 'AI_ANALYSIS_TIMEOUT';
    return Promise.reject(normalizedError);
  }
);

export default api;
