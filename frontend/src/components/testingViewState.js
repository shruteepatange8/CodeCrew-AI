export const canRunTestSuite = ({ running, hasGeneratedFiles }) =>
  !running && hasGeneratedFiles;

export const getTestAgentStatus = (testStatus) =>
  testStatus === 'completed' ? 'completed' : 'failed';
