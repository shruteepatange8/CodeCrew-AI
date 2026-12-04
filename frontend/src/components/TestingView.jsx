import React, { useState } from 'react';
import {
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Clock,
  Loader2,
  Terminal,
  ChevronRight,
  ShieldAlert,
  FileCode2,
  Filter,
  Sparkles,
  Bug
} from 'lucide-react';

export const TestingView = ({
  testRun,
  testPlan = null,
  testingStatus = null,
  testingErrors = [],
  testResults = [],
  debugResult = null,
  loading = false,
  loadError = null
}) => {
  const [selectedTestId, setSelectedTestId] = useState(null);
  const [statusFilter, setStatusFilter] = useState('all'); // all, passed, failed, error
  const [showLogs, setShowLogs] = useState(false);

  const summary = testRun || {
    total_tests: testResults.length,
    passed_tests: testResults.filter((r) => r.status === 'passed').length,
    failed_tests: testResults.filter((r) => r.status === 'failed').length,
    error_tests: testResults.filter((r) => r.status === 'error').length,
    duration_seconds: 0,
    status: testResults.length > 0 ? 'completed' : 'standby',
  };

  const filteredResults = testResults.filter((item) => {
    if (statusFilter === 'all') return true;
    return item.status === statusFilter;
  });

  const selectedTest =
    testResults.find((r) => (r.test_id || r.id || r.test_name) === selectedTestId) ||
    filteredResults[0] ||
    testResults[0];
  const testSuites = Array.isArray(testPlan?.test_suites) ? testPlan.test_suites : [];
  const testFiles = Array.isArray(testPlan?.test_files) ? testPlan.test_files : [];

  const getStatusPill = (status) => {
    switch (status) {
      case 'passed':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-emerald-500/10 text-emerald-400 border border-emerald-500/30">
            <CheckCircle2 className="w-3 h-3" />
            Passed
          </span>
        );
      case 'failed':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-rose-500/10 text-rose-400 border border-rose-500/30">
            <XCircle className="w-3 h-3" />
            Failed
          </span>
        );
      case 'error':
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-amber-500/10 text-amber-400 border border-amber-500/30">
            <AlertTriangle className="w-3 h-3" />
            Error
          </span>
        );
      default:
        return (
          <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full text-[11px] font-mono font-medium bg-slate-800 text-slate-400 border border-slate-700">
            <Clock className="w-3 h-3" />
            {status || 'Unknown'}
          </span>
        );
    }
  };

  return (
    <div className="h-full flex flex-col bg-slate-950 overflow-hidden font-sans">
      
      {/* Top Testing Metrics Bar */}
      <div className="bg-slate-900/90 border-b border-slate-800 px-6 py-4">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <div className="flex items-center gap-2">
              <Sparkles className="w-4 h-4 text-emerald-400" />
              <h2 className="text-xs font-mono font-semibold uppercase tracking-wider text-slate-300">
                Phase 4 Automated Test Suite
              </h2>
            </div>
            <p className="text-xs text-slate-400 mt-0.5 font-mono">
              Controlled subprocess execution • Pytest harness • Zero fake results
            </p>
          </div>

          <div className="flex items-center gap-3">
            {testRun?.stdout && (
              <button
                onClick={() => setShowLogs(!showLogs)}
                className={`flex items-center gap-1.5 px-3 py-1.5 rounded-lg text-xs font-mono border transition-colors ${
                  showLogs
                    ? 'bg-slate-800 text-white border-slate-700'
                    : 'bg-slate-950 text-slate-400 hover:text-white border-slate-800'
                }`}
              >
                <Terminal className="w-3.5 h-3.5 text-slate-400" />
                <span>{showLogs ? 'Hide Runner Logs' : 'View Runner Logs'}</span>
              </button>
            )}

          </div>

          {debugResult && (
            <div className="mx-6 mt-4 rounded-xl border border-violet-500/30 bg-violet-500/10 p-4 text-xs font-mono text-slate-200">
              <div className="flex items-center justify-between">
                <strong className="text-violet-300">Phase 5 Debugger</strong>
                {Number.isInteger(debugResult.debug_iterations) && (
                  <span>Debug Iteration: {debugResult.debug_iterations}</span>
                )}
              </div>
              {(debugResult.debugging_status || debugResult.status) && (
                <p className="mt-2">
                  <span className="text-slate-400">Debugger Status:</span>{' '}
                  {debugResult.debugging_status || debugResult.status}
                </p>
              )}
              {debugResult.root_causes?.[0] && <p className="mt-2"><span className="text-slate-400">Root Cause:</span> {debugResult.root_causes[0]}</p>}
              {debugResult.affected_files?.length > 0 && <p className="mt-1"><span className="text-slate-400">Affected Files:</span> {debugResult.affected_files.join(', ')}</p>}
              {debugResult.applied_patches?.length > 0 && (
                <p className="mt-1">
                  <span className="text-slate-400">Applied Corrections:</span>{' '}
                  {debugResult.applied_patches.join(', ')}
                </p>
              )}
              {debugResult.final_test_status && (
                <p className="mt-1">
                  <span className="text-slate-400">Retest Result:</span> {debugResult.final_test_status}
                </p>
              )}
            </div>
          )}
        </div>

        {/* Metric Cards Grid */}
        <div className="grid grid-cols-2 sm:grid-cols-5 gap-3 mt-4">
          <div className="bg-slate-950 p-3 rounded-xl border border-slate-800/80">
            <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Total Tests</span>
            <div className="text-xl font-bold font-mono text-white mt-0.5">
              {summary.total_tests ?? summary.total ?? 0}
            </div>
          </div>

          <div className="bg-slate-950 p-3 rounded-xl border border-slate-800/80">
            <span className="text-[10px] font-mono uppercase tracking-wider text-emerald-400">Passed</span>
            <div className="text-xl font-bold font-mono text-emerald-400 mt-0.5">
              {summary.passed_tests ?? summary.passed ?? 0}
            </div>
          </div>

          <div className="bg-slate-950 p-3 rounded-xl border border-slate-800/80">
            <span className="text-[10px] font-mono uppercase tracking-wider text-rose-400">Failed</span>
            <div className="text-xl font-bold font-mono text-rose-400 mt-0.5">
              {summary.failed_tests ?? summary.failed ?? 0}
            </div>
          </div>

          <div className="bg-slate-950 p-3 rounded-xl border border-slate-800/80">
            <span className="text-[10px] font-mono uppercase tracking-wider text-amber-400">Errors</span>
            <div className="text-xl font-bold font-mono text-amber-400 mt-0.5">
              {summary.error_tests ?? summary.errors ?? 0}
            </div>
          </div>

          <div className="bg-slate-950 p-3 rounded-xl border border-slate-800/80">
            <span className="text-[10px] font-mono uppercase tracking-wider text-slate-400">Duration</span>
            <div className="text-xl font-bold font-mono text-slate-200 mt-0.5">
              {summary.duration_seconds ? `${summary.duration_seconds}s` : '0.0s'}
            </div>
          </div>
        </div>
      </div>

      {testPlan && typeof testPlan === 'object' && (
        <section
          aria-label="Persisted test plan"
          className="mx-6 mt-4 rounded-xl border border-slate-800 bg-slate-900/70 p-4 text-xs text-slate-300"
        >
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h3 className="font-semibold uppercase tracking-wider text-slate-200">
              Testing Agent Plan
            </h3>
            {testingStatus && <span className="font-mono text-slate-400">{testingStatus}</span>}
          </div>
          {testPlan.test_summary && (
            <p className="mt-2 text-slate-300">{testPlan.test_summary}</p>
          )}
          {testSuites.length > 0 && (
            <ul className="mt-2 space-y-1">
              {testSuites.map((suite, index) => (
                <li key={`${suite.name || 'suite'}-${index}`}>
                  <span className="text-emerald-300">{suite.name || 'Test suite'}</span>
                  {suite.description && <span className="text-slate-400"> — {suite.description}</span>}
                  {Array.isArray(suite.test_cases) && (
                    <span className="ml-1 text-slate-500">({suite.test_cases.length} cases)</span>
                  )}
                </li>
              ))}
            </ul>
          )}
          {testFiles.length > 0 && (
            <p className="mt-2 text-slate-400">
              Generated test files: {testFiles.map((file) => file.path).filter(Boolean).join(', ')}
            </p>
          )}
          {testingErrors.length > 0 && (
            <ul role="alert" className="mt-2 space-y-1 text-rose-300">
              {testingErrors.map((error, index) => (
                <li key={`${index}-${typeof error === 'string' ? error : JSON.stringify(error)}`}>
                  {typeof error === 'string' ? error : JSON.stringify(error)}
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {testRun?.error && (
        <div className="mx-6 mt-4 rounded-xl border border-amber-500/30 bg-amber-500/10 p-4 text-xs font-mono text-amber-100">
          <div className="font-semibold text-amber-300">Test execution did not start</div>
          <pre className="mt-2 whitespace-pre-wrap break-words text-amber-100">{testRun.error}</pre>
        </div>
      )}

      {loadError && (
        <div role="alert" className="mx-6 mt-4 rounded-xl border border-rose-500/30 bg-rose-500/10 p-4 text-xs font-mono text-rose-100">
          Test history could not be refreshed: {loadError}
        </div>
      )}

      {/* Raw Output Terminal Modal / Drawer */}
      {showLogs && (
        <div className="bg-slate-900 border-b border-slate-800 p-4 max-h-48 overflow-y-auto">
          <div className="flex items-center justify-between mb-2">
            <span className="text-[11px] font-mono text-slate-400 uppercase tracking-wider">
              Pytest Process Standard Output & Error
            </span>
            <button
              onClick={() => setShowLogs(false)}
              className="text-[10px] text-slate-400 hover:text-white font-mono"
            >
              Close
            </button>
          </div>
          <pre className="text-[11px] font-mono text-emerald-400 bg-slate-950 p-3 rounded-lg border border-slate-800 whitespace-pre-wrap overflow-x-auto leading-relaxed">
            {testRun?.stdout || 'No stdout recorded.'}
            {testRun?.stderr ? `\n--- STDERR ---\n${testRun.stderr}` : ''}
          </pre>
        </div>
      )}

      {/* Main Body */}
      {loading ? (
        <div role="status" className="flex-1 flex items-center justify-center gap-2 p-8 text-sm text-slate-400">
          <Loader2 className="w-4 h-4 animate-spin" />
          <span>Loading persisted test results...</span>
        </div>
      ) : testResults.length === 0 ? (
        <div className="flex-1 flex items-center justify-center p-8 text-center text-slate-400">
          <div>
            <FileCode2 className="w-12 h-12 text-slate-400 mx-auto mb-3 opacity-60" />
            <h3 className="text-sm font-semibold text-slate-200">No Tests Executed Yet</h3>
            <p className="text-xs text-slate-400 mt-1 max-w-md mx-auto">
              Test results will appear here after the workflow Testing Agent completes.
              It will analyze generated APIs, write pytest test files, and execute them safely.
            </p>
          </div>
        </div>
      ) : (
        <div className="flex-1 grid grid-cols-12 overflow-hidden">
          
          {/* Left Column: Filter & Test List */}
          <div className="col-span-12 md:col-span-5 border-r border-slate-800/80 flex flex-col h-full overflow-hidden">
            
            {/* Filter Tabs */}
            <div className="p-3 border-b border-slate-800 flex items-center gap-1.5 bg-slate-950">
              <Filter className="w-3.5 h-3.5 text-slate-400 mr-1" />
              {['all', 'passed', 'failed', 'error'].map((f) => (
                <button
                  key={f}
                  onClick={() => setStatusFilter(f)}
                  className={`px-2.5 py-1 rounded-md text-[11px] font-mono uppercase tracking-wider transition-colors ${
                    statusFilter === f
                      ? 'bg-slate-800 text-white border border-slate-700'
                      : 'text-slate-400 hover:text-slate-200'
                  }`}
                >
                  {f}
                </button>
              ))}
            </div>

            {/* Test Cases List */}
            <div className="flex-1 overflow-y-auto p-3 space-y-2">
              {filteredResults.map((item, idx) => {
                const isSelected =
                  (item.test_id || item.id || item.test_name) ===
                  (selectedTest?.test_id || selectedTest?.id || selectedTest?.test_name);

                return (
                  <div
                    key={item.id || item.test_id || idx}
                    onClick={() => setSelectedTestId(item.test_id || item.id || item.test_name)}
                    className={`p-3 rounded-xl border cursor-pointer transition-all ${
                      isSelected
                        ? 'bg-slate-900 border-brand-500/50 shadow-sm'
                        : 'bg-slate-900/40 hover:bg-slate-900/80 border-slate-800/60'
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-2 min-w-0">
                        {item.status === 'passed' && <CheckCircle2 className="w-4 h-4 text-emerald-400 shrink-0" />}
                        {item.status === 'failed' && <XCircle className="w-4 h-4 text-rose-400 shrink-0" />}
                        {item.status === 'error' && <AlertTriangle className="w-4 h-4 text-amber-400 shrink-0" />}

                        <div className="truncate">
                          <div className="flex items-center gap-2">
                            {item.test_id && (
                              <span className="font-mono text-[10px] font-bold text-brand-400 bg-slate-950 px-1.5 py-0.2 rounded border border-slate-800">
                                {item.test_id}
                              </span>
                            )}
                            <h4 className="text-xs font-medium text-slate-200 truncate">{item.test_name}</h4>
                          </div>
                          {item.suite_name && (
                            <p className="text-[10px] text-slate-400 truncate mt-0.5">{item.suite_name}</p>
                          )}
                        </div>
                      </div>

                      <div className="flex items-center gap-2 shrink-0">
                        {item.duration_ms !== undefined && (
                          <span className="text-[10px] font-mono text-slate-400">
                            {item.duration_ms.toFixed(0)}ms
                          </span>
                        )}
                        <ChevronRight className={`w-3.5 h-3.5 text-slate-400 ${isSelected ? 'text-brand-400' : ''}`} />
                      </div>
                    </div>
                  </div>
                );
              })}

              {filteredResults.length === 0 && (
                <div className="text-center py-8 text-xs text-slate-400 font-mono">
                  No tests matching filter "{statusFilter}".
                </div>
              )}
            </div>
          </div>

          {/* Right Column: Selected Test Inspector */}
          <div className="col-span-12 md:col-span-7 p-6 overflow-y-auto bg-slate-950 space-y-5">
            {selectedTest ? (
              <>
                {/* Header */}
                <div className="bg-slate-900/80 border border-slate-800 rounded-xl p-4">
                  <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                    <div className="flex items-center gap-2">
                      {selectedTest.test_id && (
                        <span className="font-mono text-xs font-bold text-brand-400 bg-slate-950 px-2 py-0.5 rounded border border-slate-800">
                          {selectedTest.test_id}
                        </span>
                      )}
                      <h3 className="text-sm font-semibold text-white font-mono">{selectedTest.test_name}</h3>
                    </div>
                    {getStatusPill(selectedTest.status)}
                  </div>

                  <div className="grid grid-cols-2 gap-2 text-xs font-mono text-slate-400 pt-2 border-t border-slate-800/80 mt-2">
                    <div>
                      <span className="text-slate-400">Suite: </span>
                      <span className="text-slate-200">{selectedTest.suite_name || 'General Suite'}</span>
                    </div>
                    <div>
                      <span className="text-slate-400">Duration: </span>
                      <span className="text-slate-200">{selectedTest.duration_ms ? `${selectedTest.duration_ms}ms` : 'N/A'}</span>
                    </div>
                    <div className="col-span-2 truncate">
                      <span className="text-slate-400">Node ID: </span>
                      <span className="text-slate-300">{selectedTest.node_id || selectedTest.test_name}</span>
                    </div>
                  </div>
                </div>

                {/* Expected Result */}
                {selectedTest.expected_result && (
                  <div>
                    <h4 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-1.5">
                      Expected Behavior
                    </h4>
                    <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-800 text-xs text-slate-200 font-mono leading-relaxed">
                      {selectedTest.expected_result}
                    </div>
                  </div>
                )}

                {(selectedTest.status === 'failed' || selectedTest.status === 'error') && (
                  <div>
                    <h4 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-1.5">
                      Actual Result
                    </h4>
                    <div className="bg-slate-900/60 p-3 rounded-lg border border-slate-800 text-xs text-slate-200 font-mono leading-relaxed whitespace-pre-wrap">
                      {selectedTest.output || selectedTest.error_message || 'No result output captured.'}
                    </div>
                  </div>
                )}

                {/* Failure / Error Details */}
                {(selectedTest.status === 'failed' || selectedTest.status === 'error') && (
                  <div className="space-y-3">
                    <div>
                      <h4 className="text-[11px] font-mono uppercase tracking-wider text-rose-400 mb-1.5 flex items-center gap-1.5">
                        <ShieldAlert className="w-3.5 h-3.5" />
                        Failure Diagnostics & Stacktrace
                      </h4>
                      <pre className="bg-rose-950/20 border border-rose-500/30 p-3.5 rounded-lg text-xs font-mono text-rose-300 whitespace-pre-wrap overflow-x-auto leading-relaxed">
                        {selectedTest.error_message || selectedTest.output || 'Test assertion failed or raised an exception.'}
                      </pre>
                    </div>

                    {/* Phase 5 Notice per specification */}
                    <div className="bg-brand-500/10 border border-brand-500/30 p-3 rounded-lg flex items-center gap-2.5 text-xs text-brand-300">
                      <Bug className="w-4 h-4 text-brand-400 shrink-0" />
                      <span className="font-mono">
                        Failure detected — Debugger Agent will analyze this in Phase 5.
                      </span>
                    </div>
                  </div>
                )}

                {/* Standard Output if passed */}
                {selectedTest.status === 'passed' && selectedTest.output && (
                  <div>
                    <h4 className="text-[11px] font-mono uppercase tracking-wider text-slate-400 mb-1.5">
                      Test Output / Logs
                    </h4>
                    <pre className="bg-slate-900/60 border border-slate-800 p-3 rounded-lg text-xs font-mono text-slate-300 whitespace-pre-wrap overflow-x-auto">
                      {selectedTest.output}
                    </pre>
                  </div>
                )}
              </>
            ) : (
              <div className="h-full flex items-center justify-center text-xs text-slate-400 font-mono">
                Select a test case to view execution diagnostics.
              </div>
            )}
          </div>

        </div>
      )}

    </div>
  );
};
