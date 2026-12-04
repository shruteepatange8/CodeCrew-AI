export const synchronizeCompletedProject = async (
  projectId,
  projectService,
  refreshProjects
) => {
  const project = await projectService.getProjectById(projectId);
  if (project.status?.toLowerCase() !== 'completed') {
    throw new Error(
      'The workflow finished, but the project record is not marked completed.'
    );
  }
  await refreshProjects();
  return project;
};
