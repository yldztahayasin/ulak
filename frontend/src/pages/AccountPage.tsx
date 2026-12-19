import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../shared/api";
import { useMe } from "../shared/hooks";
import { useMediaPrefs } from "../shared/media";
import { Button, Panel } from "../shared/ui";

export function AccountPage({ onPasswordChanged }: { onPasswordChanged: () => void }) {
  const { t } = useTranslation();
  const me = useMe();
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const { blurSensitive, setBlurSensitive } = useMediaPrefs();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    if (next !== repeat) return setError(t("account.mismatch"));
    setBusy(true);
    try {
      await api<void>("/auth/password", { method: "POST", body: { current_password: current, new_password: next } });
      onPasswordChanged(); // all sessions were revoked: sign in again with the new password
    } catch (err) {
      setError(err instanceof ApiError && err.status === 403 ? t("account.wrongCurrent") : err instanceof ApiError ? err.message.replace(/^"|"$/g, "") : String(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="mx-auto max-w-xl space-y-4 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("account.title")}</h1>
      <Panel>
        <div className="space-y-1 p-3 text-sm">
          <div className="text-slate-100">{me.data?.email}</div>
          <div className="text-xs text-slate-500">{me.data?.roles.map((r) => t(`users.role_${r}`, r)).join(", ")}</div>
        </div>
      </Panel>
      <Panel title={t("video.prefsTitle")}>
        <div className="space-y-1 p-3">
          <label className="flex items-center gap-2 text-sm text-slate-200">
            <input type="checkbox" checked={blurSensitive} onChange={(e) => setBlurSensitive(e.target.checked)} />
            {t("video.blurSensitive")}
          </label>
          <p className="text-[11px] text-slate-500">{t("video.prefsNote")}</p>
        </div>
      </Panel>
      <Panel title={t("account.changePassword")}>
        <form onSubmit={submit} className="space-y-3 p-3 text-xs text-slate-400">
          <label className="block">
            {t("account.current")}
            <input className="input mt-1" type="password" autoComplete="current-password" required value={current} onChange={(e) => setCurrent(e.target.value)} />
          </label>
          <label className="block">
            {t("account.new")}
            <input className="input mt-1" type="password" autoComplete="new-password" required minLength={12} value={next} onChange={(e) => setNext(e.target.value)} />
          </label>
          <label className="block">
            {t("account.repeat")}
            <input className="input mt-1" type="password" autoComplete="new-password" required minLength={12} value={repeat} onChange={(e) => setRepeat(e.target.value)} />
          </label>
          <p className="text-[11px] text-slate-500">{t("users.passwordRules")} {t("account.signOutNote")}</p>
          {error && <div className="text-sm text-rose-400">{error}</div>}
          <Button type="submit" variant="primary" disabled={busy}>
            {t("account.submit")}
          </Button>
        </form>
      </Panel>
    </div>
  );
}
