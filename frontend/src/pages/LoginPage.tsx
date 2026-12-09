import { useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import { LogoMark } from "@/components/brand/Logo";
import { Button } from "@/components/ui/Button";
import { api, ApiError } from "@/lib/api/client";
import { useAuth, type CurrentUser } from "@/stores/auth";

interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in: number;
  user: CurrentUser;
}

export function LoginPage() {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const setSession = useAuth((s) => s.setSession);
  const navigate = useNavigate();
  const location = useLocation();
  const from = (location.state as { from?: string } | null)?.from ?? "/";

  async function onSubmit(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      const res = await api<TokenResponse>("/auth/token", { method: "POST", form: { username, password } });
      setSession(res.access_token, res.user);
      void navigate(from, { replace: true });
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <main className="grid min-h-dvh place-items-center px-4">
      <div className="w-full max-w-sm">
        <div className="mb-8 flex flex-col items-start gap-4">
          <LogoMark size={40} animate />
          <div>
            <h1 className="font-serif text-display-md text-ink">AEGIS</h1>
            <p className="text-sm text-ink-2">Proof, not prose.</p>
          </div>
        </div>
        <form onSubmit={onSubmit} className="flex flex-col gap-3" aria-describedby={error ? "login-error" : undefined}>
          <label className="flex flex-col gap-1">
            <span className="label-micro">Username</span>
            <input
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              autoComplete="username"
              required
              className="h-9 rounded-xs border border-line-strong bg-surface-1 px-2.5 text-sm text-ink"
            />
          </label>
          <label className="flex flex-col gap-1">
            <span className="label-micro">Password</span>
            <input
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              autoComplete="current-password"
              required
              className="h-9 rounded-xs border border-line-strong bg-surface-1 px-2.5 text-sm text-ink"
            />
          </label>
          {error && (
            <p id="login-error" role="alert" className="text-sm text-critical">
              ◆ {error}
            </p>
          )}
          <Button type="submit" variant="primary" loading={busy} className="mt-2 h-9">
            Sign in
          </Button>
        </form>
      </div>
    </main>
  );
}
