import React from 'react';
import { Routes, Route } from 'react-router-dom';
import { MainLayout } from './layouts/MainLayout';
import { LandingPage } from './pages/LandingPage';
import { Dashboard } from './pages/Dashboard';
import { CreateProjectPage } from './pages/CreateProjectPage';
import { ProjectWorkspace } from './pages/ProjectWorkspace';
import { AuthPage } from './pages/AuthPage';
import { RequireAuth } from './components/RequireAuth';

const ProtectedLayout = ({ children, hideFooter = false }) => (
  <RequireAuth>
    <MainLayout hideFooter={hideFooter}>{children}</MainLayout>
  </RequireAuth>
);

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
        path="/login"
        element={
          <MainLayout>
            <AuthPage mode="login" />
          </MainLayout>
        }
      />
      <Route
        path="/register"
        element={
          <MainLayout>
            <AuthPage mode="register" />
          </MainLayout>
        }
      />
      <Route
        path="/dashboard"
        element={<ProtectedLayout><Dashboard /></ProtectedLayout>}
      />
      <Route
        path="/create"
        element={<ProtectedLayout hideFooter={true}><CreateProjectPage /></ProtectedLayout>}
      />
      <Route
        path="/workspace/:id"
        element={<ProtectedLayout hideFooter={true}><ProjectWorkspace /></ProtectedLayout>}
      />
    </Routes>
  );
}
