import { useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, login } from "../shared/api";
import { Button } from "../shared/ui";

export function LoginPage({ onDone }: { onDone: () => void }) {
  const { t } = useTranslation();
  const qc = useQueryClient();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await login(email.trim(), password);
      await qc.invalidateQueries();
      onDone();
    } catch (err) {
      const status = err instanceof ApiError ? err.status : 0;
      setError(
        status === 401
          ? t("login.invalid")
          : status === 429
            ? t("login.throttled")
            : t("login.error"),
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex h-full items-center justify-center p-4">
      <form
        onSubmit={submit}
        className="w-full max-w-sm space-y-4 rounded-lg border border-slate-800 bg-slate-900 p-6"
      >
        <div>
          <div className="text-3xl font-black tracking-[0.2em] text-red-400">
            {t("app.name")}
          </div>
          <div className="text-xs text-slate-500">{t("app.tagline")}</div>
        </div>
        <h1 className="text-sm text-slate-300">{t("login.title")}</h1>
        <label className="block text-xs text-slate-400">
          {t("login.email")}
          <input
            className="input mt-1"
            type="email"
            autoComplete="username"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </label>
        <label className="block text-xs text-slate-400">
          {t("login.password")}
          <input
            className="input mt-1"
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </label>
        {error && <div className="text-sm text-rose-400">{error}</div>}
        <Button type="submit" variant="primary" disabled={busy}>
          {t("login.submit")}
        </Button>
      </form>
    </div>
  );
}
