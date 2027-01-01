import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
  ApiError,
  getGithubLoginUrl,
  getGithubStatus,
  getMe,
  getStoredToken,
  loginGithubDemo,
  loginTeacher,
  registerTeacher,
  setStoredToken,
} from "../api/client";
import type { GithubStatusResponse, UserPublic } from "../types/api";

interface AuthContextValue {
  user: UserPublic | null;
  loading: boolean;
  githubStatus: GithubStatusResponse | null;
  demoLoginOpen: boolean;
  setDemoLoginOpen: (open: boolean) => void;
  authNotice: string;
  setAuthNotice: (msg: string) => void;
  openGithubAuth: () => Promise<void>;
  signInTeacher: (email: string, password: string) => Promise<UserPublic>;
  signUpTeacher: (payload: {
    full_name: string;
    email: string;
    password: string;
    invite_code: string;
    class_code?: string;
    class_name?: string;
  }) => Promise<UserPublic>;
  signInGithubDemo: (
    github_login: string,
    full_name?: string
  ) => Promise<UserPublic>;
  logout: () => void;
}

const AuthContext = createContext<AuthContextValue | null>(null);

function clearSessionScopedStorage() {
  try {
    localStorage.removeItem("codecheck_last_submission_id");
  } catch {
    // ignore storage errors
  }
}

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [loading, setLoading] = useState(true);
  const [githubStatus, setGithubStatus] =
    useState<GithubStatusResponse | null>(null);
  const [demoLoginOpen, setDemoLoginOpen] = useState(false);
  const [authNotice, setAuthNotice] = useState("");

  useEffect(() => {
    let active = true;

    async function init() {
      // B37 : recupere le JWT depuis le fragment (#token=...) OU la query (?token=...) puis nettoie l'URL
      let urlToken: string | null = null;
      const rawHash = window.location.hash.replace(/^#/, "");
      let nextHash = window.location.hash;
      if (rawHash.includes("token=")) {
        const hashParams = new URLSearchParams(rawHash);
        const hashToken = hashParams.get("token");
        if (hashToken) {
          urlToken = hashToken;
          hashParams.delete("token");
          const remainingHash = hashParams.toString();
          nextHash = remainingHash ? `#${remainingHash}` : "";
        }
      }

      const params = new URLSearchParams(window.location.search);
      const queryToken = params.get("token");
      if (!urlToken && queryToken) {
        urlToken = queryToken;
      }
      if (queryToken) {
        params.delete("token");
      }

      if (urlToken) {
        setStoredToken(urlToken);
        const cleanQuery = params.toString();
        const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ""}${nextHash}`;
        window.history.replaceState({}, "", cleanUrl);
      }

      try {
        const status = await getGithubStatus();
        if (active) setGithubStatus(status);
      } catch {
        // Backend peut ne pas repondre encore
      }

      const token = getStoredToken();
      if (token) {
        try {
          const me = await getMe();
          if (active) setUser(me);
        } catch (err) {
          // A61 : ne deconnecte definitivement l'utilisateur que sur rejet d'auth (401/403)
          if (err instanceof ApiError && (err.status === 401 || err.status === 403)) {
            setStoredToken(null);
            if (active) setUser(null);
          }
        }
      }

      if (active) setLoading(false);
    }

    init();
    return () => {
      active = false;
    };
  }, []);

  async function openGithubAuth() {
    setAuthNotice("");
    try {
      const freshStatus = await getGithubStatus();
      setGithubStatus(freshStatus);
      if (freshStatus.configured) {
        window.location.assign(freshStatus.login_url || getGithubLoginUrl());
        return;
      }
      if (freshStatus.demo_auth_enabled) {
        setDemoLoginOpen(true);
        window.scrollTo({ top: 0, behavior: "smooth" });
        return;
      }
      setAuthNotice(
        "La connexion GitHub OAuth n'est pas configurée sur ce serveur (et la connexion démo est désactivée)."
      );
    } catch {
      if (githubStatus?.configured) {
        window.location.assign(githubStatus.login_url || getGithubLoginUrl());
        return;
      }
      setAuthNotice(
        "Impossible de vérifier la configuration GitHub. Vérifiez que le backend est démarré."
      );
    }
  }

  async function signInTeacher(email: string, password: string) {
    const res = await loginTeacher(email, password);
    clearSessionScopedStorage();
    setStoredToken(res.access_token);
    setUser(res.user);
    setDemoLoginOpen(false);
    setAuthNotice("");
    return res.user;
  }

  async function signUpTeacher(payload: {
    full_name: string;
    email: string;
    password: string;
    invite_code: string;
    class_code?: string;
    class_name?: string;
  }) {
    const res = await registerTeacher(payload);
    clearSessionScopedStorage();
    setStoredToken(res.access_token);
    setUser(res.user);
    setDemoLoginOpen(false);
    setAuthNotice("");
    return res.user;
  }

  async function signInGithubDemo(github_login: string, full_name?: string) {
    const res = await loginGithubDemo(github_login, full_name);
    clearSessionScopedStorage();
    setStoredToken(res.access_token);
    setUser(res.user);
    setDemoLoginOpen(false);
    setAuthNotice("");
    return res.user;
  }

  function logout() {
    clearSessionScopedStorage();
    setStoredToken(null);
    setUser(null);
    setDemoLoginOpen(false);
    setAuthNotice("");
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        githubStatus,
        demoLoginOpen,
        setDemoLoginOpen,
        authNotice,
        setAuthNotice,
        openGithubAuth,
        signInTeacher,
        signUpTeacher,
        signInGithubDemo,
        logout,
      }}
    >
      {children}
    </AuthContext.Provider>
  );
}

export function useAuth(): AuthContextValue {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth doit être utilisé dans AuthProvider.");
  }
  return ctx;
}
