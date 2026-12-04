export const getFirebaseAuthorizationHeader = async (auth, getIdToken) => {
  await auth.authStateReady();

  const user = auth.currentUser;
  if (!user) return null;

  const token = await getIdToken(user);
  if (!token) {
    throw new Error('Firebase did not return an ID token for the authenticated user.');
  }
  return `Bearer ${token}`;
};

export const attachFirebaseAuthInterceptor = (client, auth, getIdToken) => {
  client.interceptors.request.use(async (config) => {
    const authorization = await getFirebaseAuthorizationHeader(auth, getIdToken);
    config.headers = config.headers || {};
    if (authorization) {
      config.headers.Authorization = authorization;
    } else if (typeof config.headers.delete === 'function') {
      config.headers.delete('Authorization');
    } else {
      delete config.headers.Authorization;
      delete config.headers.authorization;
    }
    return config;
  });
};
