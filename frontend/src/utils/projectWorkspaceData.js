const generatedFilesFromRuns = (runs) => {
  const runWithFiles = runs.find((run) => (
    run.output?.generated_files?.length ||
    run.output?.documentation_files?.length ||
    run.output?.deployment_files?.length
  ));
  if (!runWithFiles?.output) {
    return [];
  }
  return [
    ...(runWithFiles.output.generated_files || []),
    ...(runWithFiles.output.documentation_files || []),
    ...(runWithFiles.output.deployment_files || [])
  ];
};

const errorMessage = (error) => (
  error instanceof Error ? error.message : String(error)
);

export const isTerminalExecutionStatus = (status) => (
  ['completed', 'failed', 'interrupted'].includes(status)
);

export class ProjectWorkspaceDataLoader {
  constructor(agentService) {
    this.agentService = agentService;
    this.projectId = null;
    this.generation = 0;
    this.executionGeneration = 0;
    this.executionId = null;
    this.fileGeneration = 0;
    this.refreshRequests = new Map();
    this.refreshResults = new Map();
    this.fileRequests = new Map();
    this.fileContents = new Map();
  }

  setProjectId(projectId) {
    if (this.projectId === projectId) {
      return;
    }
    this.projectId = projectId;
    this.generation += 1;
    this.executionGeneration += 1;
    this.executionId = null;
    this.fileGeneration += 1;
    this.refreshRequests.clear();
    this.refreshResults.clear();
    this.fileRequests.clear();
    this.fileContents.clear();
  }

  async refresh(projectId, executionId, expectedTestRunId) {
    if (this.projectId !== projectId) {
      return { stale: true };
    }

    const testRunScope = expectedTestRunId === undefined
      ? 'latest'
      : expectedTestRunId || 'none';
    const requestKey = `${executionId || 'workspace'}:${testRunScope}`;
    const cachedResult = this.refreshResults.get(requestKey);
    if (cachedResult) {
      return cachedResult;
    }
    const existingRequest = this.refreshRequests.get(requestKey);
    if (existingRequest) {
      return existingRequest;
    }

    const generation = this.generation;
    const executionGeneration = this.executionGeneration;
    const request = (async () => {
      const [runsResult, filesResult, testRunsResult] = await Promise.allSettled([
        this.agentService.getAgentRuns(projectId),
        this.agentService.getProjectFiles(projectId),
        this.agentService.getTestRuns(projectId)
      ]);
      if (
        this.generation !== generation
        || this.executionGeneration !== executionGeneration
        || this.projectId !== projectId
      ) {
        return { stale: true };
      }

      const allRuns = runsResult.status === 'fulfilled' ? runsResult.value || [] : [];
      const correlatedRuns = executionId
        ? allRuns.filter((run) => run.output?.workflow_execution_id === executionId)
        : [];
      const hasExecutionScopedRuns = allRuns.some((run) => run.output?.workflow_execution_id);
      const runs = executionId
        ? (correlatedRuns.length > 0 || hasExecutionScopedRuns ? correlatedRuns : allRuns)
        : allRuns;
      const runFiles = generatedFilesFromRuns(runs);
      const filesAvailable = filesResult.status === 'fulfilled' || runFiles.length > 0;
      const persistedFiles = filesResult.status === 'fulfilled' ? filesResult.value || [] : [];
      const files = persistedFiles.length > 0 ? persistedFiles : runFiles;
      const errors = [];
      const runsError = runsResult.status === 'rejected'
        ? `Agent runs could not be refreshed: ${errorMessage(runsResult.reason)}`
        : null;
      const filesError = filesResult.status === 'rejected'
        ? `Project files could not be refreshed: ${errorMessage(filesResult.reason)}`
        : null;
      if (runsError) errors.push(runsError);
      if (filesError) errors.push(filesError);
      if (testRunsResult.status === 'rejected') {
        errors.push(`Test runs could not be refreshed: ${errorMessage(testRunsResult.reason)}`);
      }

      let testRun = null;
      let testResults = [];
      let testError = testRunsResult.status === 'rejected'
        ? errorMessage(testRunsResult.reason)
        : null;
      const testRuns = testRunsResult.status === 'fulfilled'
        ? testRunsResult.value || []
        : [];
      const selectedTestRun = expectedTestRunId === undefined
        ? testRuns[0]
        : testRuns.find((run) => run.id === expectedTestRunId);
      if (selectedTestRun) {
        testRun = selectedTestRun;
        testResults = testRun.test_results || [];
        if (testRun.id) {
          try {
            const details = await this.agentService.getTestRunDetail(projectId, testRun.id);
            if (
              this.generation !== generation
              || this.executionGeneration !== executionGeneration
              || this.projectId !== projectId
            ) {
              return { stale: true };
            }
            testRun = details || testRun;
            testResults = details?.test_results || testResults;
          } catch (detailError) {
            testError = `Test results could not be refreshed: ${errorMessage(detailError)}`;
            errors.push(testError);
          }
        }
      }

      const result = {
        stale: false,
        runs,
        files,
        filesAvailable,
        testRun,
        testResults,
        runsError,
        filesError,
        testError,
        errors,
      };
      if (errors.length === 0) {
        this.refreshResults.set(requestKey, result);
      }
      return result;
    })();

    this.refreshRequests.set(requestKey, request);
    try {
      return await request;
    } finally {
      if (this.refreshRequests.get(requestKey) === request) {
        this.refreshRequests.delete(requestKey);
      }
    }
  }

  async refreshTerminal(projectId, executionId, status, expectedTestRunId) {
    if (!isTerminalExecutionStatus(status)) {
      return { stale: false, skipped: true };
    }
    if (this.projectId === projectId && this.executionId !== executionId) {
      this.executionId = executionId;
      this.executionGeneration += 1;
      this.fileGeneration += 1;
      this.fileRequests.clear();
      this.fileContents.clear();
      this.refreshRequests.clear();
      this.refreshResults.clear();
    }
    return this.refresh(projectId, executionId, expectedTestRunId);
  }

  async getFileContent(projectId, file) {
    if (this.projectId !== projectId) {
      return { stale: true };
    }
    if (typeof file.content === 'string') {
      return { stale: false, content: file.content };
    }
    if (!file.id) {
      throw new Error(`No persisted file ID is available for ${file.path}.`);
    }

    const fileId = file.id;
    if (this.fileContents.has(fileId)) {
      return { stale: false, content: this.fileContents.get(fileId) };
    }

    const generation = this.generation;
    const fileGeneration = this.fileGeneration;
    let request = this.fileRequests.get(fileId);
    if (!request) {
      request = this.agentService.getProjectFile(projectId, fileId);
      this.fileRequests.set(fileId, request);
    }
    try {
      const details = await request;
      if (
        this.generation !== generation
        || this.fileGeneration !== fileGeneration
        || this.projectId !== projectId
      ) {
        return { stale: true };
      }
      if (typeof details?.content !== 'string') {
        throw new Error(`The file content response for ${file.path} was invalid.`);
      }
      this.fileContents.set(fileId, details.content);
      return { stale: false, content: details.content };
    } finally {
      if (this.fileRequests.get(fileId) === request) {
        this.fileRequests.delete(fileId);
      }
    }
  }
}
