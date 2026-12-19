import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { VerificationStatus } from "./types";

export function cx(...c: (string | false | null | undefined)[]): string {
  return c.filter(Boolean).join(" ");
}

const STATUS_STYLE: Record<VerificationStatus, string> = {
  unverified: "bg-slate-700/60 text-slate-300",
  single_source: "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30",
  multiple_sources: "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30",
  primary_source_supported: "bg-sky-500/15 text-sky-300 ring-1 ring-sky-500/30",
  human_reviewed: "bg-violet-500/15 text-violet-300 ring-1 ring-violet-500/30",
  disputed: "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30",
  retracted: "bg-slate-800 text-slate-500 line-through",
};

export function Badge({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span className={cx("inline-flex items-center rounded px-1.5 py-0.5 text-[11px] font-medium whitespace-nowrap", className)}>
      {children}
    </span>
  );
}

export function VerificationBadge({ status }: { status: VerificationStatus }) {
  const { t } = useTranslation();
  return <Badge className={STATUS_STYLE[status]}>{t(`verification.${status}`)}</Badge>;
}

export function DemoBadge({ origin }: { origin: string }) {
  const { t } = useTranslation();
  if (origin !== "demo") return null;
  return <Badge className="bg-fuchsia-600 text-white">{t("common.demo")}</Badge>;
}

export function Panel({ title, actions, children, className }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string }) {
  return (
    <section className={cx("flex min-h-0 flex-col rounded-lg border border-slate-800 bg-slate-900/70", className)}>
      {(title || actions) && (
        <header className="flex items-center justify-between gap-2 border-b border-slate-800 px-3 py-2">
          <h2 className="text-xs font-semibold tracking-wide text-slate-400 uppercase">{title}</h2>
          {actions}
        </header>
      )}
      {children}
    </section>
  );
}

export function Loading() {
  const { t } = useTranslation();
  return <div className="p-4 text-sm text-slate-500">{t("common.loading")}</div>;
}

export function ErrorBox({ error }: { error: unknown }) {
  const { t } = useTranslation();
  return (
    <div className="m-3 rounded border border-rose-800 bg-rose-950/40 p-3 text-sm text-rose-300">
      {t("common.error")}: {error instanceof Error ? error.message : String(error)}
    </div>
  );
}

export function Pager({ page, total, pageSize, onPage }: { page: number; total: number; pageSize: number; onPage: (p: number) => void }) {
  const { t } = useTranslation();
  const pages = Math.max(1, Math.ceil(total / pageSize));
  return (
    <div className="flex items-center justify-between border-t border-slate-800 px-3 py-2 text-xs text-slate-400">
      <button className="btn-ghost" disabled={page <= 1} onClick={() => onPage(page - 1)}>
        {t("common.prev")}
      </button>
      <span>{t("common.page", { page, pages })}</span>
      <button className="btn-ghost" disabled={page >= pages} onClick={() => onPage(page + 1)}>
        {t("common.next")}
      </button>
    </div>
  );
}

export function Button({
  children,
  onClick,
  variant = "default",
  disabled,
  type = "button",
}: {
  children: ReactNode;
  onClick?: () => void;
  variant?: "default" | "primary" | "danger";
  disabled?: boolean;
  type?: "button" | "submit";
}) {
  const v = {
    default: "bg-slate-800 hover:bg-slate-700 text-slate-200",
    primary: "bg-sky-600 hover:bg-sky-500 text-white",
    danger: "bg-rose-600 hover:bg-rose-500 text-white",
  }[variant];
  return (
    <button type={type} disabled={disabled} onClick={onClick} className={cx("rounded px-3 py-1.5 text-sm disabled:opacity-40", v)}>
      {children}
    </button>
  );
}
