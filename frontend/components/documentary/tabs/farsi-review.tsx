"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Button } from "@/components/ui/button";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/state";
import { BlockReview } from "./block-review";
import { ShortVoiceApproval } from "./short-voice-approval";
import type { ReviewKind } from "./block-calls";
import type { LanguageTabProps } from "../shared";

const LANGUAGE = "fa";

/** The views of the Persian owner's review: the long film's narration (with assembling and approval) and the voices and texts of the host, the film's opening and the short clips. */
const SHORT_VOICES = "short-voices";
const VIEWS: { kind: ReviewKind | typeof SHORT_VOICES; label: string; empty: string }[] = [
  { kind: "narration", label: "Long film voice", empty: "The voice review opens when the Persian version has a narration." },
  { kind: "host", label: "Host voice", empty: "The host voice review opens when the Persian version has a narration." },
  { kind: "opening", label: "Opening (hook)", empty: "The opening review opens when the Persian version has a narration." },
  { kind: "drama", label: "Audio drama voices", empty: "The audio drama voices open when this case has a Persian audio drama with its dry takes." },
  { kind: SHORT_VOICES, label: "Short voices (before filming)", empty: "The Short voices open when the Persian version has a narration." },
  { kind: "clips", label: "Short clips", empty: "The clips review opens when the Persian version has a narration." },
];

/** Every hand review of the Persian film in one place: listen, correct the text and the voice, tick the take that counts. */
export function FarsiReviewTab({ caseId, overview, refreshKey }: LanguageTabProps) {
  const versionId = overview.languages[LANGUAGE]?.version_id ?? null;
  const [view, setView] = useState<ReviewKind | typeof SHORT_VOICES>("narration");
  const current = VIEWS.find((v) => v.kind === view) ?? VIEWS[0];
  const [dramaVersion, setDramaVersion] = useState<number | null>(null);          // the drama's review is of its own version (kind drama), not of the film's narration
  useEffect(() => {
    if (view !== "drama") return;
    let live = true;
    api.audioDrama(caseId, LANGUAGE).then((d) => live && setDramaVersion(d.version_id)).catch(() => live && setDramaVersion(null));
    return () => { live = false; };
  }, [view, caseId]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Farsi review</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        <div className="flex flex-wrap gap-2" role="tablist" aria-label="Persian reviews">
          {VIEWS.map((v) => (
            <Button key={v.kind} size="sm" variant={view === v.kind ? "default" : "secondary"} onClick={() => setView(v.kind)} data-testid={`farsi-review-${v.kind}`}>
              {v.label}
            </Button>
          ))}
        </div>
        {view === SHORT_VOICES ? (
          <ShortVoiceApproval caseId={caseId} language={LANGUAGE} refreshKey={refreshKey} />
        ) : view === "drama" ? (
          dramaVersion != null ? <BlockReview key={`drama-${dramaVersion}`} versionId={dramaVersion} kind="drama" /> : <EmptyState title="No Persian audio drama yet" description={current.empty} />
        ) : versionId != null ? (
          <BlockReview key={`${view}-${versionId}`} versionId={versionId} kind={view} />
        ) : (
          <EmptyState title="No Persian narration yet" description={current.empty} />
        )}
      </CardContent>
    </Card>
  );
}
