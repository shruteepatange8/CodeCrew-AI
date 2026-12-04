export const runProjectCreationOnce = (inFlightRef, createProject) => {
  if (inFlightRef.current) return null;

  const request = Promise.resolve().then(createProject);
  inFlightRef.current = request;
  const clearInFlight = () => {
    if (inFlightRef.current === request) inFlightRef.current = null;
  };
  request.then(clearInFlight, clearInFlight);
  return request;
};
