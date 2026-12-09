import Keycloak from "keycloak-js";

export interface AuthConfig {
  url: string;
  realm: string;
  clientId: string;
}

let keycloakInstance: Keycloak | null = null;
let initPromise: Promise<boolean> | null = null;

async function fetchAuthConfig(): Promise<AuthConfig> {
  const response = await fetch("/api/auth/config", {
    method: "GET",
    headers: { Accept: "application/json" },
    cache: "no-store",
  });

  if (!response.ok) {
    throw new Error(
      `Keycloak конфигурациясын жүктеу мүмкін болмады (HTTP ${response.status})`
    );
  }

  return (await response.json()) as AuthConfig;
}

/**
 * Keycloak клиентін PKCE (S256) арқылы инициализациялау.
 * Токен тек жадта сақталады (localStorage қолданылмайды).
 */
export async function initAuth(): Promise<boolean> {
  if (typeof window === "undefined") {
    return false;
  }

  if (initPromise) {
    return initPromise;
  }

  initPromise = (async () => {
    const config = await fetchAuthConfig();
    const kc = new Keycloak({
      url: config.url,
      realm: config.realm,
      clientId: config.clientId,
    });

    const authenticated = await kc.init({
      onLoad: "check-sso",
      pkceMethod: "S256",
      checkLoginIframe: false,
    });

    keycloakInstance = kc;
    return authenticated;
  })();

  try {
    return await initPromise;
  } catch (err) {
    initPromise = null;
    keycloakInstance = null;
    throw err;
  }
}

export async function login(): Promise<void> {
  if (!keycloakInstance) {
    await initAuth();
  }
  if (!keycloakInstance) {
    throw new Error("Keycloak клиенті бапталмаған");
  }
  await keycloakInstance.login({
    redirectUri: window.location.origin,
  });
}

export async function logout(): Promise<void> {
  if (!keycloakInstance) {
    return;
  }
  const kc = keycloakInstance;
  keycloakInstance = null;
  initPromise = null;
  await kc.logout({
    redirectUri: window.location.origin,
  });
}

export function isAuthenticated(): boolean {
  return Boolean(keycloakInstance?.authenticated && keycloakInstance?.token);
}

/**
 * Әр API сұранысы алдында токенді жаңартып (updateToken(30)), жадтағы токенді қайтарады.
 */
export async function getAccessToken(): Promise<string | null> {
  if (!keycloakInstance?.authenticated) {
    return null;
  }

  try {
    await keycloakInstance.updateToken(30);
  } catch {
    await login();
    return null;
  }

  return keycloakInstance.token ?? null;
}
