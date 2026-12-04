import React, { createContext, useContext, useState, useEffect, useCallback } from 'react';
import { projectService } from '../services/projectService';
import { useAuth } from './AuthContext';
import { runProjectLoadEffect } from './projectLoad';

const ProjectContext = createContext(null);

export const ProjectProvider = ({ children }) => {
  const { user, initializing } = useAuth();
  const authenticated = Boolean(user?.uid);
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [healthStatus, setHealthStatus] = useState(null);

  // Check backend health
  const checkHealth = useCallback(async () => {
    try {
      const data = await projectService.getHealth();
      setHealthStatus(data);
    } catch (err) {
      setHealthStatus({ status: 'offline', error: err.message });
    }
  }, []);

  // Fetch project list
  const fetchProjects = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await projectService.getProjects();
      setProjects(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }, []);

  // Create project
  const createProject = async (projectData, idempotencyKey) => {
    setLoading(true);
    try {
      const newProject = await projectService.createProject(projectData, idempotencyKey);
      if (typeof newProject?.id !== 'string' || !newProject.id.trim()) {
        throw new Error('The server did not return a valid project ID. Retry this save safely.');
      }
      setProjects((prev) => [
        newProject,
        ...prev.filter((project) => project.id !== newProject.id),
      ]);
      return newProject;
    } catch (err) {
      setError(err.message);
      throw err;
    } finally {
      setLoading(false);
    }
  };

  // Delete project
  const deleteProject = async (id) => {
    try {
      await projectService.deleteProject(id);
      setProjects((prev) => prev.filter((p) => p.id !== id));
    } catch (err) {
      setError(err.message);
      throw err;
    }
  };

  useEffect(() => {
    runProjectLoadEffect({
      initializing,
      authenticated,
      checkHealth,
      fetchProjects,
      onUnauthenticated: () => {
        setProjects([]);
        setHealthStatus(null);
      },
    });
  }, [authenticated, checkHealth, fetchProjects, initializing]);

  return (
    <ProjectContext.Provider
      value={{
        projects,
        loading,
        error,
        healthStatus,
        fetchProjects,
        createProject,
        deleteProject,
        checkHealth
      }}
    >
      {children}
    </ProjectContext.Provider>
  );
};

export const useProjectContext = () => {
  const context = useContext(ProjectContext);
  if (!context) {
    throw new Error('useProjectContext must be used within a ProjectProvider');
  }
  return context;
};
