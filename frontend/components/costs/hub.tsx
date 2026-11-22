"use client";

import { useMemo, useState } from "react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { Button } from "@/components/ui/button";
import { Select } from "@/components/ui/select";
import { ErrorState } from "@/components/state";
import { Skeleton } from "@/components/ui/skeleton";
import { CaseCosts } from "./case-costs";
import { CostCompare } from "./compare";
import { CostsOverview } from "./overview";
import { eur } from "./shared";

const TOTAL = "total";
const QUICK = 10;

/** The cost page: one dropdown (the total over all cases, or one case), the ten latest cases as tabs for a quick look, the same dashboard for whichever is chosen, and a comparison of cases. */
export function CostsHub({ initialCase }: { initialCase?: number }) {
  // Nothing of the chosen case is drawn before the overview has loaded (a skeleton is), so reading the address here cannot differ from what the server drew.
  const [selected, setSelected] = useState<string>(() => (initialCase ? String(initialCase) : (typeof window === "undefined" ? null : new URLSearchParams(window.location.search).get("case")) ?? TOTAL));
  const { data, error, refetch } = useApi(() => api.costsOverview(), [], { keepPrevious: true });

  const cases = useMemo(
    () => (data?.cases ?? []).filter((c): c is typeof c & { case_id: number } => c.exists && c.case_id != null).sort((a, b) => b.case_id - a.case_id),
    [data],
  );

  function choose(value: string) {
    setSelected(value);
    const address = value === TOTAL ? "/costs" : `/costs?case=${value}`;
    window.history.replaceState(null, "", address);
  }

  if (error && !data) return <ErrorState message={error} onRetry={refetch} />;
  if (!data) return <Skeleton className="h-64" />;
  const latest = cases.slice(0, QUICK);
  return (
    <div className="space-y-4" data-testid="costs-hub">
      <div className="flex flex-wrap items-center gap-3">
        <label className="flex items-center gap-2 text-sm">
          <span className="text-muted-foreground">Show</span>
          <Select aria-label="Cost of" value={selected} onChange={(e) => choose(e.target.value)} className="w-80" data-testid="cost-select">
            <option value={TOTAL}>Total — all cases ({eur(data.totals.real_eur, 0)})</option>
            {cases.map((c) => <option key={c.case_id} value={String(c.case_id)}>{c.title} ({eur(c.eur, 0)})</option>)}
          </Select>
        </label>
      </div>
      <div className="flex flex-wrap gap-1.5" role="tablist" aria-label="The latest cases" data-testid="cost-latest">
        <Button size="sm" variant={selected === TOTAL ? "default" : "outline"} role="tab" aria-selected={selected === TOTAL} onClick={() => choose(TOTAL)}>Total</Button>
        {latest.map((c) => (
          <Button key={c.case_id} size="sm" variant={selected === String(c.case_id) ? "default" : "outline"} role="tab" aria-selected={selected === String(c.case_id)} onClick={() => choose(String(c.case_id))} title={`${c.title}: ${eur(c.eur)}`}>
            <span className="max-w-40 truncate">{c.title}</span>
            <span className="ml-1.5 tabular-nums opacity-70">{eur(c.eur, 0)}</span>
          </Button>
        ))}
      </div>
      <CostCompare cases={cases} initial={latest.slice(0, 2).map((c) => c.case_id)} />
      {selected === TOTAL ? <CostsOverview /> : <CaseCosts key={selected} caseId={Number(selected)} />}
    </div>
  );
}
