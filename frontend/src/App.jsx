import React from 'react';
import { Routes, Route } from 'react-router-dom';
import { MainLayout } from './layouts/MainLayout';
import { LandingPage } from './pages/LandingPage';
import { Dashboard } from './pages/Dashboard';
import { CreateProjectPage } from './pages/CreateProjectPage';
import { ProjectWorkspace } from './pages/ProjectWorkspace';

export default function App() {
  return (
    <Routes>
      <Route
        path="/"
        element={
          <MainLayout>
            <LandingPage />
          </MainLayout>
        }
      />
      <Route
        path="/dashboard"
        element={
          <MainLayout>
            <Dashboard />
          </MainLayout>
        }
      />
      <Route
        path="/create"
        element={
          <MainLayout>
            <CreateProjectPage />
          </MainLayout>
        }
      />
      <Route
        path="/workspace/:id"
        element={
          <MainLayout hideFooter={true}>
            <ProjectWorkspace />
          </MainLayout>
        }
      />
    </Routes>
  );
}
