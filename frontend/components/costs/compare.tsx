"use client";

import { Fragment, useMemo, useState } from "react";
import { ChevronRight } from "lucide-react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import type { CostPhases } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { ErrorState } from "@/components/state";
import { Skeleton } from "@/components/ui/skeleton";
import { Table, TBody, TD, TH, THead, TR } from "@/components/ui/table";
import { eur } from "./shared";

export type CaseChoice = { case_id: number; title: string };

type Column = { id: number; title: string; phases: CostPhases };

/** One cell: the money and a bar as long as its share of the dearest case in that row, so the cases can be compared by eye. */
function Figure({ value, max }: { value: number | undefined; max: number }) {
  if (!value) return <TD className="text-right text-xs text-muted-foreground">–</TD>;
  return (
    <TD className="text-right text-xs">
      <div className="tabular-nums">{eur(value)}</div>
      <div className="ml-auto mt-0.5 h-1 rounded bg-primary/60" style={{ width: `${Math.max((value / max) * 100, 3)}%` }} aria-hidden />
    </TD>
  );
}

function ComparedTable({ columns }: { columns: Column[] }) {
  const [opened, setOpened] = useState<Set<string>>(new Set());
  const phases = useMemo(() => {
    const seen = new Map<string, string>();
    for (const c of columns) for (const s of c.phases.steps) if (!seen.has(s.key)) seen.set(s.key, s.label);
    return [...seen].map(([key, label]) => ({ key, label }));
  }, [columns]);
  const stepOf = (c: Column, key: string) => c.phases.steps.find((s) => s.key === key);
  const toggle = (key: string) => setOpened((old) => {
    const next = new Set(old);
    if (!next.delete(key)) next.add(key);
    return next;
  });
  const partsOf = (phase: string) => {
    const seen = new Map<string, string>();
    for (const c of columns) for (const p of stepOf(c, phase)?.parts ?? []) if (!seen.has(p.key)) seen.set(p.key, p.label);
    return [...seen].map(([key, label]) => ({ key, label }));
  };
  const totals = columns.map((c) => c.phases.steps.reduce((sum, s) => sum + s.total_eur, 0));
  const maxTotal = Math.max(...totals, 0.0001);
  return (
    <div className="overflow-x-auto">
      <Table data-testid="cost-compare">
        <THead>
          <TR>
            <TH>Phase (click to open its parts)</TH>
            {columns.map((c) => <TH key={c.id} className="text-right">{c.title}</TH>)}
          </TR>
        </THead>
        <TBody>
          <TR className="font-semibold" data-testid="compare-total">
            <TD className="text-xs">Total</TD>
            {totals.map((t, i) => <Figure key={columns[i].id} value={t} max={maxTotal} />)}
          </TR>
          {phases.map((phase) => {
            const max = Math.max(...columns.map((c) => stepOf(c, phase.key)?.total_eur ?? 0), 0.0001);
            return (
              <Fragment key={phase.key}>
                <TR data-testid={`compare-phase-${phase.key}`}>
                  <TD className="whitespace-nowrap text-xs font-medium">
                    <button type="button" className="flex items-center gap-1 hover:underline" onClick={() => toggle(phase.key)} aria-expanded={opened.has(phase.key)}>
                      <ChevronRight className={`size-3 transition-transform ${opened.has(phase.key) ? "rotate-90" : ""}`} aria-hidden />{phase.label}
                    </button>
                  </TD>
                  {columns.map((c) => <Figure key={c.id} value={stepOf(c, phase.key)?.total_eur} max={max} />)}
                </TR>
                {opened.has(phase.key) && partsOf(phase.key).map((part) => {
                  const partMax = Math.max(...columns.map((c) => stepOf(c, phase.key)?.parts.find((p) => p.key === part.key)?.eur ?? 0), 0.0001);
                  return (
                    <TR key={`${phase.key}-${part.key}`} className="bg-muted/30" data-testid={`compare-part-${phase.key}-${part.key}`}>
                      <TD className="whitespace-nowrap pl-8 text-xs text-muted-foreground">{part.label}</TD>
                      {columns.map((c) => <Figure key={c.id} value={stepOf(c, phase.key)?.parts.find((p) => p.key === part.key)?.eur} max={partMax} />)}
                    </TR>
                  );
                })}
              </Fragment>
            );
          })}
        </TBody>
      </Table>
    </div>
  );
}

/** Cases side by side: tick the cases to compare, then every phase is one row with the money of each case; a click on a phase opens the parts it is made of, compared the same way. */
export function CostCompare({ cases, initial }: { cases: CaseChoice[]; initial: number[] }) {
  const [chosen, setChosen] = useState<number[]>(initial);
  const key = chosen.join(",");
  const { data, error, refetch } = useApi(
    () => Promise.all(chosen.map((id) => api.costsPhases(id))),
    [key],
    { keepPrevious: true },
  );
  const toggle = (id: number) => setChosen((old) => (old.includes(id) ? old.filter((x) => x !== id) : [...old, id]));
  const columns: Column[] = data ? chosen.map((id, i) => ({ id, title: cases.find((c) => c.case_id === id)?.title ?? `Case ${id}`, phases: data[i] })) : [];
  return (
    <Card data-testid="cost-compare-card">
      <CardHeader className="flex flex-row flex-wrap items-center justify-between gap-2">
        <CardTitle>Compare cases</CardTitle>
        <div className="flex gap-1">
          <Button size="sm" variant="outline" onClick={() => setChosen(cases.slice(0, 3).map((c) => c.case_id))}>Latest 3</Button>
          <Button size="sm" variant="outline" onClick={() => setChosen([])}>Clear</Button>
        </div>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="grid max-h-40 grid-cols-1 gap-x-4 gap-y-1 overflow-y-auto sm:grid-cols-2 xl:grid-cols-3" role="group" aria-label="Cases to compare">
          {cases.map((c) => (
            <label key={c.case_id} className="flex items-center gap-1.5 text-xs">
              <input type="checkbox" checked={chosen.includes(c.case_id)} onChange={() => toggle(c.case_id)} />
              <span className="truncate">{c.title}</span>
            </label>
          ))}
        </div>
        {chosen.length === 0 && <p className="text-xs text-muted-foreground">Tick two or more cases to put their costs side by side.</p>}
        {chosen.length > 0 && error && !data && <ErrorState message={error} onRetry={refetch} />}
        {chosen.length > 0 && !data && !error && <Skeleton className="h-40" />}
        {chosen.length > 0 && data && <ComparedTable columns={columns} />}
      </CardContent>
    </Card>
  );
}
