import { X } from "lucide-react";
import { useState } from "react";
import { useTranslation } from "react-i18next";
import { useCountries, useOrgSearch } from "../../shared/hooks";
import { useLocalized } from "../../shared/i18n";
import { COLORS } from "./colors";

export interface Party {
  id: string;
  name: string;
  type: "country" | "organization";
  count?: number;
}

/** One box for countries and organizations. Empty and focused it offers `suggestions`. */
export function PartyPicker({
  value,
  placeholder,
  suggestions,
  onPick,
  onClear,
}: {
  value: string | null;
  placeholder: string;
  suggestions: Party[];
  onPick: (id: string) => void;
  onClear: () => void;
}) {
  const { t } = useTranslation();
  const loc = useLocalized();
  const [text, setText] = useState("");
  const [open, setOpen] = useState(false);
  const countries = useCountries();
  const orgs = useOrgSearch(text);

  if (value)
    return (
      <span className="flex max-w-80 items-center gap-1 rounded border border-slate-700 bg-slate-900 py-1 pl-3 pr-1 text-sm font-semibold text-slate-100">
        <span className="truncate">{value}</span>
        <button className="btn-ghost p-1" aria-label={t("graph.clear", { name: value })} onClick={onClear}>
          <X size={14} />
        </button>
      </span>
    );

  const q = text.trim().toLocaleLowerCase(loc.lang);
  const found: Party[] =
    q.length < 2
      ? suggestions
      : [
          ...(countries.data ?? [])
            .filter((c) => loc.name(c).toLocaleLowerCase(loc.lang).includes(q))
            .slice(0, 8)
            .map((c) => ({ id: `country:${c.iso2}`, name: loc.name(c), type: "country" as const })),
          ...(orgs.data ?? []).map((o) => ({ id: `org:${o.id}`, name: o.name, type: "organization" as const, count: o.events })),
        ];
  const pick = (id: string) => {
    setText("");
    setOpen(false);
    onPick(id);
  };
  return (
    <div className="relative" onBlur={(e) => !e.currentTarget.contains(e.relatedTarget) && setOpen(false)}>
      <input
        className="input w-60"
        placeholder={placeholder}
        aria-label={placeholder}
        value={text}
        onFocus={() => setOpen(true)}
        onChange={(e) => {
          setText(e.target.value);
          setOpen(true);
        }}
        onKeyDown={(e) => {
          if (e.key === "Enter" && text.trim() && found[0]) pick(found[0].id);
          if (e.key === "Escape") setOpen(false);
        }}
      />
      {open && found.length > 0 && (
        <ul className="absolute z-20 mt-1 max-h-80 w-80 overflow-y-auto rounded border border-slate-700 bg-slate-900 text-sm shadow-lg" data-testid="party-options">
          {found.map((p) => (
            <li key={p.id}>
              <button
                className="flex w-full items-center gap-2 px-3 py-1.5 text-left text-slate-200 hover:bg-slate-800"
                onMouseDown={(e) => e.preventDefault()} // keep the box open until the click lands
                onClick={() => pick(p.id)}
              >
                <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: COLORS[p.type] }} />
                <span className="min-w-0 flex-1 truncate">{p.name}</span>
                {p.count !== undefined && <span className="text-xs text-slate-500">{t("graph.events", { count: p.count })}</span>}
              </button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}
