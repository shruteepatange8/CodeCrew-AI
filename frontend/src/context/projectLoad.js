export const runProjectLoadEffect = ({
  initializing,
  authenticated,
  checkHealth,
  fetchProjects,
  onUnauthenticated,
}) => {
  if (initializing) return;

  if (!authenticated) {
    onUnauthenticated();
    return;
  }

  checkHealth();
  fetchProjects();
};
