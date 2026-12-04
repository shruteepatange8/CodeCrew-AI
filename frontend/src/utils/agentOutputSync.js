const hasMeaningfulValue = (value) => {
  if (value === null || value === undefined) return false;
  if (typeof value === 'string') return value.trim().length > 0;
  if (Array.isArray(value)) return value.length > 0;
  if (typeof value === 'object') return Object.keys(value).length > 0;
  return true;
};

const setPersistedValue = (patch, key, value, allowEmpty) => {
  if (value === null || value === undefined) return;
  if (!allowEmpty && !hasMeaningfulValue(value)) return;
  patch[key] = value;
};

const setFromOutput = (patch, output, key, sourceKey, allowEmpty) => {
  if (Object.hasOwn(output, sourceKey)) {
    setPersistedValue(patch, key, output[sourceKey], allowEmpty);
  }
};

const testRunFromOutput = (output, error, allowEmpty) => {
  const summary = output.test_results;
  const testRun = {};
  const values = {
    id: output.test_run_id,
    status: output.status,
    total_tests: summary?.total,
    passed_tests: summary?.passed,
    failed_tests: summary?.failed,
    error_tests: summary?.errors,
    skipped_tests: summary?.skipped,
    timed_out: summary?.timed_out,
    duration_seconds: output.duration_seconds ?? summary?.duration_seconds,
    stdout: output.stdout,
    stderr: output.stderr,
    error: output.error || error,
  };
  Object.entries(values).forEach(([key, value]) => {
    setPersistedValue(testRun, key, value, allowEmpty);
  });
  return Object.keys(testRun).length > 0 ? testRun : null;
};

const debuggerResultFromOutput = (output, allowEmpty) => {
  const result = output.debugger_result;
  const patch = {};

  if (result && typeof result === 'object') {
    Object.assign(patch, result);
    if (!result.root_causes && result.root_cause) {
      patch.root_causes = [result.root_cause];
    }
  }
  if (Object.hasOwn(output, 'debug_history')) {
    setPersistedValue(patch, 'debug_history', output.debug_history, allowEmpty);
    if (Array.isArray(output.debug_history)) {
      setPersistedValue(patch, 'debug_iterations', output.debug_history.length, allowEmpty);
    }
  }
  setFromOutput(patch, output, 'debugging_status', 'debugging_status', allowEmpty);
  setFromOutput(patch, output, 'applied_patches', 'applied_patches', allowEmpty);

  return Object.keys(patch).length > 0 ? patch : null;
};

export const mapAgentOutputUpdate = (update) => {
  if (!update || typeof update !== 'object' || !update.output || typeof update.output !== 'object') {
    return {};
  }

  const output = update.output;
  const stage = String(update.agent_name || '').replace(/^phase_/, '');
  const allowEmpty = false;
  const patch = {};

  switch (stage) {
    case 'planner':
      setFromOutput(patch, output, 'plannerResult', 'planning_result', allowEmpty);
      break;
    case 'architect':
      setFromOutput(patch, output, 'architectResult', 'architecture_result', allowEmpty);
      break;
    case 'developer':
      setFromOutput(patch, output, 'developerResult', 'developer_result', allowEmpty);
      setFromOutput(patch, output, 'generatedFiles', 'generated_files', allowEmpty);
      break;
    case 'reviewer':
      setFromOutput(patch, output, 'reviewSummary', 'review_summary', allowEmpty);
      setFromOutput(patch, output, 'reviewFindings', 'review_findings', allowEmpty);
      setFromOutput(patch, output, 'qualityStatus', 'quality_status', allowEmpty);
      break;
    case 'documentation':
      setFromOutput(patch, output, 'documentationSummary', 'documentation_summary', allowEmpty);
      setFromOutput(patch, output, 'documentationFiles', 'documentation_files', allowEmpty);
      setFromOutput(patch, output, 'documentationStatus', 'documentation_status', allowEmpty);
      break;
    case 'deployment':
      setFromOutput(patch, output, 'deploymentSummary', 'deployment_summary', allowEmpty);
      setFromOutput(patch, output, 'deploymentFiles', 'deployment_files', allowEmpty);
      setFromOutput(patch, output, 'deploymentEnvVars', 'deployment_env_vars', allowEmpty);
      setFromOutput(patch, output, 'deploymentMissingConfiguration', 'deployment_missing_configuration', allowEmpty);
      setFromOutput(patch, output, 'deploymentInstructions', 'deployment_instructions', allowEmpty);
      setFromOutput(patch, output, 'deploymentStatus', 'deployment_status', allowEmpty);
      break;
    case 'testing':
      setFromOutput(patch, output, 'testPlan', 'test_plan', allowEmpty);
      setFromOutput(patch, output, 'testFiles', 'test_files', allowEmpty);
      setFromOutput(patch, output, 'testingStatus', 'testing_status', allowEmpty);
      setFromOutput(patch, output, 'testingErrors', 'testing_errors', allowEmpty);
      break;
    case 'test_runner': {
      const testRun = testRunFromOutput(output, update.error, allowEmpty);
      if (testRun) patch.testRun = testRun;
      setFromOutput(patch, output, 'testResults', 'results', allowEmpty);
      if (!Object.hasOwn(output, 'results')) {
        setFromOutput(patch, output, 'testResults', 'failed_tests', allowEmpty);
      }
      break;
    }
    case 'debugger': {
      const debugResult = debuggerResultFromOutput(output, allowEmpty);
      if (debugResult) patch.debugResult = debugResult;
      break;
    }
    case 'patch': {
      const debugResult = debuggerResultFromOutput(output, allowEmpty);
      if (debugResult) patch.debugResult = debugResult;
      setFromOutput(patch, output, 'generatedFiles', 'generated_files', allowEmpty);
      break;
    }
    default:
      break;
  }

  return patch;
};

export const acceptAgentOutputUpdates = (
  updates,
  { projectId, executionId, afterRevision = 0 }
) => {
  let revision = afterRevision;
  const accepted = [];
  const orderedUpdates = Array.isArray(updates)
    ? [...updates].sort((left, right) => left.revision - right.revision)
    : [];

  orderedUpdates.forEach((update) => {
    if (
      update?.project_id !== projectId
      || update?.execution_id !== executionId
      || !Number.isInteger(update.revision)
      || update.revision <= revision
    ) {
      return;
    }
    accepted.push({ ...update, workspacePatch: mapAgentOutputUpdate(update) });
    revision = update.revision;
  });

  return { revision, updates: accepted };
};

export const mergeGeneratedFiles = (currentFiles = [], incomingFiles = []) => {
  const filesByPath = new Map(
    currentFiles
      .filter((file) => typeof file?.path === 'string')
      .map((file) => [file.path, file])
  );

  for (const file of incomingFiles) {
    if (!file || typeof file.path !== 'string') {
      continue;
    }

    const previous = filesByPath.get(file.path);
    const merged = { ...previous, ...file };
    if (
      typeof previous?.content === 'string'
      && previous.content.length > 0
      && (typeof file.content !== 'string' || file.content.length === 0)
    ) {
      merged.content = previous.content;
    }
    filesByPath.set(file.path, merged);
  }

  return Array.from(filesByPath.values());
};
