"use client";

import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { CoverItem, CoversOverview, CoversSummary } from "@/lib/types";
import { langLabel } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { EmptyState } from "@/components/state";
import { CoverTriptych } from "../../case/tabs/cover-triptych";
import { LanguagePicker, type LanguageTabProps } from "../shared";

const STATUS_VARIANT = { proposed: "info", open: "warning", approved: "success", skipped: "default" } as const;
const KEY_LABEL = (key: string) => (key === "long" ? "Film cover (16:9)" : `Short ${key} cover (9:16)`);

/** One cover: its title (yours to change) and its three-shape review: the host's picture, the title and, when you chose one, the photo of the person. */
function CoverCard({ caseId, language, cover, onChanged }: { caseId: number; language: string; cover: CoverItem; onChanged: () => void }) {
  const [title, setTitle] = useState(cover.title);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const rtl = language === "fa" || language === "ar";

  const run = async (call: () => Promise<CoverItem>) => {
    setBusy(true);
    setError(null);
    try {
      await call();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Card data-testid={`cover-${cover.key}`}>
      <CardHeader>
        <CardTitle className="flex flex-wrap items-center gap-2 text-sm">
          {KEY_LABEL(cover.key)}
          <Badge variant={STATUS_VARIANT[cover.status]} data-testid={`cover-${cover.key}-status`}>{cover.status}</Badge>
          <Badge variant="outline">{cover.source === "owner" ? "your choice" : "proposed"} · v{cover.version}</Badge>
        </CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-2">
          <Input value={title} dir={rtl ? "rtl" : "ltr"} onChange={(e) => setTitle(e.target.value)} aria-label={`Title of ${KEY_LABEL(cover.key)}`} className="max-w-sm" />
          <Button size="sm" variant="secondary" disabled={busy || title.trim() === cover.title} onClick={() => run(() => api.changeCover(caseId, language, cover.key, { title }))}>Save title</Button>
          <Button size="sm" variant="ghost" disabled={busy || cover.status === "skipped"} onClick={() => run(() => api.skipCover(caseId, language, cover.key))}>Skip</Button>
        </div>
        {error && <p role="alert" className="text-xs text-rose-600">{error}</p>}
        <CoverTriptych caseId={caseId} language={language} coverKey={cover.key} onChanged={onChanged} />
      </CardContent>
    </Card>
  );
}

/** The covers of one language, in two views: the film's cover (`film`) or the covers of the Shorts (`shorts`). The titles come from the creative pack and the Texts review; the pictures are made here in the three-shape review. Only approved covers go into the upload plan. */
export function CoversTab({ caseId, settings, language, onLanguageChange, refreshKey, which }: LanguageTabProps & { which: "film" | "shorts" }) {
  const [data, setData] = useState<CoversOverview | null>(null);
  const [summary, setSummary] = useState<CoversSummary | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [overview, counts] = await Promise.all([api.covers(caseId, language), api.coversSummary(caseId)]);
      setData(overview);
      setSummary(counts);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load the covers");
    }
  }, [caseId, language]);

  useEffect(() => {
    const timer = setTimeout(() => void load(), 0);                                  // loaded after the render: the load sets state
    return () => clearTimeout(timer);
  }, [load, refreshKey]);

  const shown = data?.covers.filter((c) => (c.kind === "long") === (which === "film")) ?? [];
  const mine = summary?.languages[language];
  return (
    <div className="space-y-4">
      <LanguagePicker languages={settings.languages} value={language} onChange={onLanguageChange} />
      <Card>
        <CardHeader>
          <CardTitle>{which === "film" ? "Film cover" : "Short covers"} — {langLabel(language)}</CardTitle>
        </CardHeader>
        <CardContent className="space-y-2 text-sm">
          <p className="text-muted-foreground">
            {which === "film" ? "The cover of the long film (16:9)." : "One cover for each Short (reel 9:16, feed 4:5, grid 1:1)."} The titles come from the creative pack and your Texts review. Each cover is drawn in code from the host&apos;s picture, the title and, when you chose one in the picture review, the photo of the person. Nothing is painted or paid for here. Only approved covers go into the upload plan.
          </p>
          {mine && summary && (
            <p data-testid="covers-counts">
              {langLabel(language)}: {mine.approved} approved, {mine.proposed} proposed, {mine.open} open, {mine.skipped} skipped, {mine.missing} not written yet (of {summary.expected_per_language}).
            </p>
          )}
          {data && <p className="text-xs text-amber-700 dark:text-amber-400">Platform cover ways and safe zones are still marked &quot;to test&quot; ({data.safe_zones}): no real upload has confirmed them.</p>}
          {error && <p role="alert" className="text-xs text-rose-600">{error}</p>}
        </CardContent>
      </Card>
      {data && shown.length === 0 ? (
        <EmptyState title={which === "film" ? "No film cover title yet" : "No Short cover titles yet"} description="The titles are written with the creative pack, after the English texts are released." />
      ) : (
        shown.map((cover) => <CoverCard key={`${cover.key}-${cover.id}`} caseId={caseId} language={language} cover={cover} onChanged={load} />)
      )}
    </div>
  );
}
