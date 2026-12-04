import axios from 'axios';
import { getIdToken } from 'firebase/auth';
import { auth } from '../firebase';
import { attachFirebaseAuthInterceptor } from './authToken';

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8001/api';

const api = axios.create({
  baseURL: API_BASE_URL,
  headers: {
    'Content-Type': 'application/json',
  },
  timeout: 10000,
});

// Response interceptor for graceful error handling

attachFirebaseAuthInterceptor(api, auth, getIdToken);

api.interceptors.response.use(
  (response) => response,
  (error) => {
    let errorMessage = 'An unexpected error occurred.';
    let errorCode = error.code;
    if (error.response) {
      errorMessage = error.response.data?.detail || `Error ${error.response.status}: Server responded with error`;
    } else if (error.request) {
      if (error.code === 'ECONNABORTED' || error.code === 'ETIMEDOUT') {
        errorMessage = 'The request timed out. Checking persisted backend status...';
        errorCode = 'REQUEST_TIMEOUT';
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
