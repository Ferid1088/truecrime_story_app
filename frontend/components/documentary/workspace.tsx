"use client";

import { useCallback, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowLeft, FolderOpen, RefreshCw } from "lucide-react";
import { api } from "@/lib/api";
import { useApi } from "@/lib/hooks";
import { PRODUCTION_LANGUAGES } from "@/lib/format";
import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { Skeleton } from "@/components/ui/skeleton";
import { TabBar, tabId, tabPanelId } from "@/components/ui/tabs";
import { ErrorState } from "@/components/state";
import { CaseStatusBadge, ResolutionBadge } from "@/components/status-badge";
import { CaseControls } from "@/components/case/controls";
import { ProductionTypeBadge } from "@/components/lifecycle/shared";
import { useJobPoller } from "./hooks";
import { InlineAlert, isJobActive, jobActivity, productionLanguages } from "./shared";
import { RunTab } from "./tabs/run";
import { MonitoringTab } from "./tabs/monitoring";
import { BlueprintTab } from "./tabs/blueprint";
import { LanguagesTab } from "./tabs/languages";
import { VoiceTab } from "./tabs/voice";
import { VoiceReviewTab } from "./tabs/voice-review";
import { DramaVoicesTab } from "./tabs/drama-voices";
import { CoversTab } from "./tabs/covers";
import { ShortClipsAndCoversTab } from "./tabs/short-clips-and-covers";
import { VoicePerformanceTab } from "./tabs/voice-performance";
import { HostTab } from "./tabs/host";
import { PhotosTab } from "./tabs/photos";
import { TextsTab } from "./tabs/texts";
import { OpeningTab } from "./tabs/opening";
import { TagsTab } from "./tabs/tags";
import { ChaptersTab } from "./tabs/chapters";
import { TitlesTab } from "./tabs/titles";
import { DescriptionsTab } from "./tabs/descriptions";
import { VisualLibraryTab } from "./tabs/visual-library";
import { PlannerTab } from "./tabs/planner";
import { ReviewQueuePage } from "./review-queue";
import { DetectiveTab } from "./tabs/detective";
import { TimelineTab } from "./tabs/timeline";
import { MusicTab } from "./tabs/music";
import { ProductionScriptTab } from "./tabs/production-script";
import { CritiqueTab } from "./tabs/critique";
import { RenderTab } from "./tabs/render";
import { CaseCosts } from "@/components/costs/case-costs";

const TABS = [
  "Run",
  "Monitoring",
  "Costs",
  "Blueprint",
  "Language Versions",
  "Voice Performance",
  "Voice Review",
  "Audio drama voices",
  "Voice",
  "Host",
  "Photos",
  "Texts",
  "Opening",
  "Tags",
  "Chapters",
  "Titles",
  "Descriptions",
  "Film cover",
  "Picture review",
  "Short clips & covers",
  "Visual Planner",
  "Detective",
  "Visual Library",
  "Timeline",
  "Music & Sound",
  "Production Script",
  "Critique",
  "Render",
] as const;

type Tab = (typeof TABS)[number];

const ID_PREFIX = "documentary";

export function DocumentaryWorkspace({ caseId }: { caseId: number }) {
  const router = useRouter();
  const requested = useSearchParams().get("tab");
  const [tab, setTab] = useState<Tab>(TABS.find((known) => known === requested) ?? "Run");
  const [tick, setTick] = useState(0);
  const [finalChoice, setFinalChoice] = useState<number | null>(null);
  const [languageChoice, setLanguageChoice] = useState<string | null>(null);
  const refresh = useCallback(() => setTick((t) => t + 1), []);

  const caseState = useApi(() => api.getCase(caseId), [caseId]);
  const settingsState = useApi(() => api.documentarySettings(), []);
  const overviewState = useApi(
    () => api.documentaryOverview(caseId, finalChoice, languageChoice),
    [caseId, finalChoice, languageChoice, tick],
    { keepPrevious: true },
  );
  const overview = overviewState.data;
  const { job, track, pollError } = useJobPoller(overview?.jobs[0] ?? null, refresh);

  const caseData = caseState.data;
  const settings = settingsState.data;
  const fatal = caseState.error ?? settingsState.error ?? (overview ? null : overviewState.error);

  if (fatal) {
    return (
      <ErrorState
        message={fatal}
        onRetry={() => {
          caseState.refetch();
          settingsState.refetch();
          overviewState.refetch();
        }}
      />
    );
  }
  if (!caseData || !settings || !overview) {
    return (
      <div className="space-y-4">
        <Skeleton className="h-8 w-2/3" />
        <Skeleton className="h-10 w-full" />
        <Skeleton className="h-64 w-full" />
      </div>
    );
  }

  // Keep the workspace usable while an older API process is being restarted:
  // the typed production catalog is authoritative for the UI, while API
  // settings may still contain only the former four-language list.
  const fullSettings = {
    ...settings,
    languages: Array.from(new Set([...PRODUCTION_LANGUAGES, ...settings.languages])),
  };
  const finalId = finalChoice ?? overview.final_version_id;
  const language =
    languageChoice ?? productionLanguages(fullSettings.languages, overview)[0] ?? fullSettings.languages[0] ?? "en";
  const common = { caseId, settings: fullSettings, overview, refreshKey: tick };
  const languageProps = { ...common, language, onLanguageChange: setLanguageChoice, finalId };

  return (
    <div>
      <div className="mb-1">
        <Link
          href="/documentary"
          className="inline-flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground"
        >
          <ArrowLeft className="size-3" /> All documentaries
        </Link>
      </div>

      <div className="mb-5 flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-xl font-semibold tracking-tight">{caseData.title}</h1>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            <ResolutionBadge status={caseData.resolution_status} confidence={caseData.resolution_confidence} />
            <Badge variant="accent">Documentary</Badge>
            {job?.production_type === "follow_up" && (
              <span title={`Job #${job.id} produces an update video about a case covered before`}>
                <ProductionTypeBadge type="follow_up" />
              </span>
            )}
            <CaseStatusBadge status={caseData.status} />
            <span className="text-xs text-muted-foreground">
              Case #{caseData.id} · films run {settings.film_minutes.min}–{settings.film_minutes.max} min
            </span>
          </div>
        </div>
        <div className="flex shrink-0 flex-wrap gap-2">
          <Button variant="ghost" size="sm" onClick={refresh} loading={overviewState.loading}>
            {!overviewState.loading && <RefreshCw className="size-3.5" />} Refresh
          </Button>
          <Button variant="secondary" size="sm" onClick={() => router.push(`/cases/${caseId}`)}>
            <FolderOpen className="size-3.5" /> Case workspace
          </Button>
          <CaseControls caseId={caseId} caseTitle={caseData.title} onChanged={refresh} />
        </div>
      </div>

      {job && isJobActive(job) && tab !== "Run" && (
        <div
          role="status"
          className="mb-4 flex flex-wrap items-center gap-2 rounded-md border border-border bg-muted/40 px-4 py-3 text-sm text-muted-foreground"
        >
          <span className="size-2 animate-pulse rounded-full bg-amber-500" aria-hidden />
          Job #{job.id} · {Math.round(job.progress * 100)}% · {jobActivity(job)}
          <Button variant="link" size="sm" className="h-auto" onClick={() => setTab("Run")}>
            Show progress
          </Button>
        </div>
      )}
      {pollError && (
        <InlineAlert tone="warning" className="mb-4">
          Lost contact with the API while following job #{job?.id} — retrying every few seconds. ({pollError})
        </InlineAlert>
      )}
      {overviewState.error && (
        <InlineAlert tone="error" className="mb-4">
          Could not refresh the production overview: {overviewState.error}{" "}
          <button type="button" onClick={refresh} className="cursor-pointer font-medium underline">
            Retry
          </button>
        </InlineAlert>
      )}

      <TabBar tabs={TABS} value={tab} onChange={setTab} idPrefix={ID_PREFIX} label="Documentary production" />

      <div role="tabpanel" id={tabPanelId(ID_PREFIX)} aria-labelledby={tabId(ID_PREFIX, TABS.indexOf(tab))}>
        {tab === "Run" && (
          <RunTab
            caseId={caseId}
            settings={settings}
            overview={overview}
            finalId={finalId}
            job={job}
            onFinalChange={setFinalChoice}
            onJobChange={track}
            onRefresh={refresh}
          />
        )}
        {tab === "Monitoring" && (
          <MonitoringTab caseId={caseId} onOpenTab={(t) => setTab(TABS.find((known) => known === t) ?? "Run")} onChanged={refresh} />
        )}
        {tab === "Costs" && <CaseCosts caseId={caseId} />}
        {tab === "Blueprint" && <BlueprintTab {...common} />}
        {tab === "Language Versions" && <LanguagesTab {...common} />}
        {tab === "Voice Performance" && <VoicePerformanceTab {...languageProps} />}
        {tab === "Voice Review" && <VoiceReviewTab {...languageProps} />}
        {tab === "Audio drama voices" && <DramaVoicesTab {...languageProps} />}
        {tab === "Film cover" && <CoversTab {...languageProps} which="film" />}
        {tab === "Voice" && <VoiceTab {...languageProps} />}
        {tab === "Host" && <HostTab {...languageProps} />}
        {tab === "Photos" && <PhotosTab {...languageProps} />}
        {tab === "Texts" && <TextsTab {...languageProps} />}
        {tab === "Opening" && <OpeningTab {...languageProps} />}
        {tab === "Tags" && <TagsTab {...languageProps} />}
        {tab === "Chapters" && <ChaptersTab {...languageProps} />}
        {tab === "Titles" && <TitlesTab {...languageProps} />}
        {tab === "Descriptions" && <DescriptionsTab {...languageProps} />}
        {tab === "Picture review" && <ReviewQueuePage caseId={caseId} embedded />}
        {tab === "Short clips & covers" && <ShortClipsAndCoversTab {...languageProps} />}
        {tab === "Visual Planner" && <PlannerTab {...common} />}
        {tab === "Detective" && <DetectiveTab {...common} />}
        {tab === "Visual Library" && <VisualLibraryTab {...common} />}
        {tab === "Timeline" && <TimelineTab {...languageProps} />}
        {tab === "Music & Sound" && <MusicTab {...languageProps} />}
        {tab === "Production Script" && <ProductionScriptTab {...languageProps} />}
        {tab === "Critique" && <CritiqueTab {...languageProps} />}
        {tab === "Render" && <RenderTab {...common} job={job} />}
      </div>
    </div>
  );
}
