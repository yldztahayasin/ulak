import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useState } from "react";
import { useTranslation } from "react-i18next";
import { ApiError, api } from "../shared/api";
import { useMe } from "../shared/hooks";
import { Badge, Button, ErrorBox, Loading, Panel } from "../shared/ui";

type UserRow = {
  id: string;
  email: string;
  full_name: string | null;
  is_active: boolean;
  roles: string[];
  last_login_at: string | null;
  created_at: string;
};
type RoleRow = { name: string; description: string | null; permissions: string[] };

const ROLE_ORDER = ["viewer", "analyst", "reviewer", "admin"];

function message(err: unknown): string {
  return err instanceof ApiError ? err.message.replace(/^"|"$/g, "") : String(err);
}

export function UsersPage() {
  const { t, i18n } = useTranslation();
  const qc = useQueryClient();
  const me = useMe();
  const users = useQuery({ queryKey: ["users"], queryFn: () => api<UserRow[]>("/users") });
  const roles = useQuery({ queryKey: ["roles"], queryFn: () => api<RoleRow[]>("/roles"), staleTime: 600_000 });
  const [form, setForm] = useState({ email: "", full_name: "", password: "", roles: ["viewer"] as string[] });
  const [notice, setNotice] = useState<string | null>(null);
  const [resetFor, setResetFor] = useState<string | null>(null);
  const [resetPw, setResetPw] = useState("");
  const refresh = () => qc.invalidateQueries({ queryKey: ["users"] });

  const create = useMutation({
    mutationFn: () => api<UserRow>("/users", { method: "POST", body: form }),
    onSuccess: (u) => {
      setForm({ email: "", full_name: "", password: "", roles: ["viewer"] });
      setNotice(t("users.created", { email: u.email }));
      refresh();
    },
  });
  const patch = useMutation({
    mutationFn: (b: { id: string; is_active?: boolean; roles?: string[] }) =>
      api<UserRow>(`/users/${b.id}`, { method: "PATCH", body: { is_active: b.is_active, roles: b.roles } }),
    onSuccess: refresh,
  });
  const reset = useMutation({
    mutationFn: (b: { id: string; password: string }) =>
      api<void>(`/users/${b.id}/password`, { method: "POST", body: { password: b.password } }),
    onSuccess: () => {
      setNotice(t("users.passwordReset"));
      setResetFor(null);
      setResetPw("");
    },
  });

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setNotice(null);
    create.mutate();
  };
  const toggleRole = (list: string[], r: string) => (list.includes(r) ? list.filter((x) => x !== r) : [...list, r]);
  const roleNames = (roles.data ?? []).map((r) => r.name).sort((a, b) => ROLE_ORDER.indexOf(a) - ROLE_ORDER.indexOf(b));
  const err = create.error ?? patch.error ?? reset.error;
  const fmt = (d: string | null) => (d ? new Date(d).toLocaleString(i18n.language === "en" ? "en-GB" : "tr-TR") : "—");

  return (
    <div className="mx-auto max-w-6xl space-y-4 p-4">
      <h1 className="text-xl font-semibold text-slate-100">{t("users.title")}</h1>
      {notice && <div className="text-sm text-emerald-300">{notice}</div>}
      {!!err && <div className="text-sm text-rose-400">{message(err)}</div>}

      <Panel title={t("users.new")}>
        <form onSubmit={submit} className="grid gap-3 p-3 text-xs text-slate-400 md:grid-cols-3">
          <label>
            {t("users.email")}
            <input className="input mt-1" type="email" required value={form.email} onChange={(e) => setForm({ ...form, email: e.target.value })} />
          </label>
          <label>
            {t("users.fullName")}
            <input className="input mt-1" maxLength={200} value={form.full_name} onChange={(e) => setForm({ ...form, full_name: e.target.value })} />
          </label>
          <label>
            {t("users.initialPassword")}
            <input
              className="input mt-1"
              type="password"
              autoComplete="new-password"
              required
              minLength={12}
              value={form.password}
              onChange={(e) => setForm({ ...form, password: e.target.value })}
            />
          </label>
          <div className="flex flex-wrap items-center gap-3 md:col-span-3">
            <span>{t("users.roles")}:</span>
            {roleNames.map((r) => (
              <label key={r} className="flex items-center gap-1 text-slate-300">
                <input type="checkbox" checked={form.roles.includes(r)} onChange={() => setForm({ ...form, roles: toggleRole(form.roles, r) })} />
                {t(`users.role_${r}`, r)}
              </label>
            ))}
            <span className="ml-auto">
              <Button type="submit" variant="primary" disabled={create.isPending || !form.roles.length}>
                {t("users.create")}
              </Button>
            </span>
          </div>
          <p className="text-[11px] text-slate-500 md:col-span-3">{t("users.passwordRules")}</p>
        </form>
      </Panel>

      <Panel title={t("users.list")}>
        {users.isLoading && <Loading />}
        {users.error && <ErrorBox error={users.error} />}
        {users.data && (
          <table className="w-full text-sm">
            <thead>
              <tr className="text-left text-[11px] text-slate-500">
                <th className="px-3 py-2">{t("users.email")}</th>
                <th className="px-3 py-2">{t("users.roles")}</th>
                <th className="px-3 py-2">{t("users.lastLogin")}</th>
                <th className="px-3 py-2">{t("users.status")}</th>
                <th className="px-3 py-2" />
              </tr>
            </thead>
            <tbody>
              {users.data.map((u) => {
                const self = u.id === me.data?.id;
                return (
                  <tr key={u.id} className="border-t border-slate-800 align-top" data-email={u.email}>
                    <td className="px-3 py-2">
                      <div className="text-slate-100">{u.email}</div>
                      <div className="text-[11px] text-slate-500">{u.full_name}</div>
                    </td>
                    <td className="px-3 py-2">
                      <div className="flex flex-wrap gap-2 text-xs">
                        {roleNames.map((r) => (
                          <label key={r} className="flex items-center gap-1 text-slate-300">
                            <input
                              type="checkbox"
                              aria-label={`${u.email} ${r}`}
                              checked={u.roles.includes(r)}
                              disabled={patch.isPending || (u.roles.includes(r) && u.roles.length === 1)}
                              onChange={() => patch.mutate({ id: u.id, roles: toggleRole(u.roles, r) })}
                            />
                            {t(`users.role_${r}`, r)}
                          </label>
                        ))}
                      </div>
                    </td>
                    <td className="px-3 py-2 text-xs text-slate-400">{fmt(u.last_login_at)}</td>
                    <td className="px-3 py-2">
                      <Badge className={u.is_active ? "bg-emerald-600/20 text-emerald-300" : "bg-slate-700 text-slate-400"}>
                        {u.is_active ? t("users.active") : t("users.inactive")}
                      </Badge>
                    </td>
                    <td className="space-x-1 px-3 py-2 text-right whitespace-nowrap">
                      {!self && (
                        <Button onClick={() => patch.mutate({ id: u.id, is_active: !u.is_active })} disabled={patch.isPending}>
                          {u.is_active ? t("users.deactivate") : t("users.activate")}
                        </Button>
                      )}
                      <Button onClick={() => setResetFor(resetFor === u.id ? null : u.id)}>{t("users.resetPassword")}</Button>
                      {resetFor === u.id && (
                        <form
                          className="mt-2 flex justify-end gap-1"
                          onSubmit={(e) => {
                            e.preventDefault();
                            reset.mutate({ id: u.id, password: resetPw });
                          }}
                        >
                          <input
                            className="input w-56 py-1 text-xs"
                            type="password"
                            autoComplete="new-password"
                            aria-label={t("users.newPasswordPrompt", { email: u.email })}
                            placeholder={t("account.new")}
                            minLength={12}
                            required
                            value={resetPw}
                            onChange={(e) => setResetPw(e.target.value)}
                          />
                          <Button type="submit" variant="primary" disabled={reset.isPending}>
                            {t("common.save")}
                          </Button>
                        </form>
                      )}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        )}
        <p className="p-3 text-[11px] text-slate-500">{t("users.note")}</p>
      </Panel>
    </div>
  );
}
