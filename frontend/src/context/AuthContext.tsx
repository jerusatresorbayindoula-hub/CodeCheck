import {
  createContext,
  useContext,
  useEffect,
  useState,
  type ReactNode,
} from "react";
import {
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
  signInTeacher: (email: string, password: string) => Promise<UserPublic>;
  signUpTeacher: (payload: {
    full_name: string;
    email: string;
    password: string;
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

export function AuthProvider({ children }: { children: ReactNode }) {
  const [user, setUser] = useState<UserPublic | null>(null);
  const [loading, setLoading] = useState(true);
  const [githubStatus, setGithubStatus] =
    useState<GithubStatusResponse | null>(null);

  useEffect(() => {
    let active = true;

    async function init() {
      // Recupere le JWT renvoye dans l'URL apres redirection GitHub OAuth (?token=...)
      const params = new URLSearchParams(window.location.search);
      const urlToken = params.get("token");
      if (urlToken) {
        setStoredToken(urlToken);
        params.delete("token");
        const cleanQuery = params.toString();
        const cleanUrl = `${window.location.pathname}${cleanQuery ? `?${cleanQuery}` : ""}${window.location.hash}`;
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
        } catch {
          setStoredToken(null);
          if (active) setUser(null);
        }
      }

      if (active) setLoading(false);
    }

    init();
    return () => {
      active = false;
    };
  }, []);

  async function signInTeacher(email: string, password: string) {
    const res = await loginTeacher(email, password);
    setStoredToken(res.access_token);
    setUser(res.user);
    return res.user;
  }

  async function signUpTeacher(payload: {
    full_name: string;
    email: string;
    password: string;
    class_code?: string;
    class_name?: string;
  }) {
    const res = await registerTeacher(payload);
    setStoredToken(res.access_token);
    setUser(res.user);
    return res.user;
  }

  async function signInGithubDemo(github_login: string, full_name?: string) {
    const res = await loginGithubDemo(github_login, full_name);
    setStoredToken(res.access_token);
    setUser(res.user);
    return res.user;
  }

  function logout() {
    setStoredToken(null);
    setUser(null);
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        githubStatus,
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
