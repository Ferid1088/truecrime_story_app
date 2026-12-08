"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";
import { EmptyState } from "@/components/state";
import { BlockReview } from "./block-review";
import type { LanguageTabProps } from "../shared";

const LANGUAGE = "fa";

/** The audio drama's voice review: the drama is its own version (kind drama), not the film's narration. Its gate is `audiodrama.review_languages`. */
export function DramaVoicesTab({ caseId }: LanguageTabProps) {
  const [dramaVersion, setDramaVersion] = useState<number | null>(null);
  useEffect(() => {
    let live = true;
    api.audioDrama(caseId, LANGUAGE).then((d) => live && setDramaVersion(d.version_id)).catch(() => live && setDramaVersion(null));
    return () => { live = false; };
  }, [caseId]);

  return (
    <Card>
      <CardHeader>
        <CardTitle>Audio drama voices</CardTitle>
      </CardHeader>
      <CardContent className="space-y-3">
        {dramaVersion != null ? (
          <BlockReview key={`drama-${dramaVersion}`} versionId={dramaVersion} kind="drama" />
        ) : (
          <EmptyState title="No audio drama yet" description="The audio drama voices open when this case has an audio drama with its dry takes." />
        )}
      </CardContent>
    </Card>
  );
}
