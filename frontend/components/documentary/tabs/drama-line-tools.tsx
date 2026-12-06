"use client";

import { useState } from "react";
import { api } from "@/lib/api";
import { isRtl } from "@/lib/format";
import type { BlockReviewBlock, DramaDeletedLine, DramaOptions } from "@/lib/types";
import { Button } from "@/components/ui/button";
import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Textarea } from "@/components/ui/textarea";

const NONE = "";
const fieldClass = "h-8 rounded-md border bg-background px-2 text-sm";

function Voices({ options, value, onChange, label }: { options: DramaOptions; value: string; onChange: (v: string) => void; label: string }) {
  return (
    <select className={fieldClass} value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      <option value={NONE}>the role&apos;s own voice</option>
      {options.voices.map((v) => <option key={v.id} value={v.name}>{v.name}</option>)}
    </select>
  );
}

function Tags({ options, value, onChange, label }: { options: DramaOptions; value: string; onChange: (v: string) => void; label: string }) {
  return (
    <select className={fieldClass} value={value} onChange={(e) => onChange(e.target.value)} aria-label={label}>
      <option value={NONE}>no tag</option>
      {options.tags.map((t) => <option key={t} value={t}>{t}</option>)}
    </select>
  );
}

/** Everything of one line: role, tone, tag, voice, the words and the cut-off dash. Each field is saved into the screenplay of the drama; a tag or tone set empty is none. */
export function DramaLineEditor({ versionId, block, options, language, onSaved, onCancel }: { versionId: number; block: BlockReviewBlock; options: DramaOptions; language: string; onSaved: () => void; onCancel: () => void }) {
  const [role, setRole] = useState(block.role ?? "");
  const [tone, setTone] = useState(block.tone ?? "");
  const [tag, setTag] = useState(block.tag ?? "");
  const [voice, setVoice] = useState(block.voice_written ?? "");
  const [perspective, setPerspective] = useState(block.perspective ?? "");
  const [text, setText] = useState((block.marked ?? block.text).replace(/[—–]+$/, ""));
  const [cut, setCut] = useState(!!block.interrupted);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function save() {
    setBusy(true);
    setError(null);
    try {
      await api.editDramaLine(versionId, block.block_id, { role, tone, tag, voice, perspective, text, interrupted: cut });
      onSaved();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-3 rounded-md border border-dashed p-3" data-testid={`line-editor-${block.block_id}`}>
      <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
        <label className="text-xs text-muted-foreground">Role
          <select className={`${fieldClass} mt-1 block w-full`} value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role of the line">
            {options.roles.map((r) => <option key={r} value={r}>{r}</option>)}
          </select>
        </label>
        <label className="text-xs text-muted-foreground">Tone (empty = none)
          <Input lang={language} dir={isRtl(language) ? "rtl" : "ltr"} value={tone} onChange={(e) => setTone(e.target.value)} className="mt-1 h-8" aria-label="Tone of the line" />
        </label>
        <label className="text-xs text-muted-foreground">Tag the voice acts
          <span className="mt-1 block"><Tags options={options} value={tag} onChange={setTag} label="Tag of the line" /></span>
        </label>
        <label className="text-xs text-muted-foreground">Voice
          <span className="mt-1 block"><Voices options={options} value={voice} onChange={setVoice} label="Voice of the line" /></span>
        </label>
      </div>
      {options.perspectives && (
        <label className="block text-xs text-muted-foreground">Where the voice stands (perspective; empty = the role&apos;s own place{block.default_perspective ? `: ${block.default_perspective}` : ""})
          <select className={`${fieldClass} mt-1 block w-full`} value={perspective} onChange={(e) => setPerspective(e.target.value)} aria-label="Perspective of the line" data-testid={`perspective-${block.block_id}`}>
            <option value={NONE}>the role&apos;s own place</option>
            {options.perspectives.map((p) => <option key={p.name} value={p.name}>{p.name} · {p.description}</option>)}
          </select>
        </label>
      )}
      <label className="block text-xs text-muted-foreground">Words with performance markers (&lt;unsure speed=0.8&gt;…&lt;sure&gt;…, sounds like &lt;sigh&gt;)
        <Textarea lang={language} dir={isRtl(language) ? "rtl" : "ltr"} rows={3} value={text} onChange={(e) => setText(e.target.value)} className="mt-1 text-base" aria-label="Words of the line" />
        {options.deliveries && <span dir="ltr" className="mt-1 block">deliveries: {Object.keys(options.deliveries).join(", ")}{options.sounds ? ` · sounds: ${options.sounds.join(", ")}` : ""}</span>}
      </label>
      <label className="flex items-center gap-2 text-sm"><Checkbox checked={cut} onChange={(e) => setCut(e.target.checked)} aria-label="Cut off by the next voice" /> cut off: the next voice comes in (the line ends with a dash)</label>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      <div className="flex gap-2">
        <Button size="sm" onClick={save} disabled={busy}>{busy ? "Saving…" : "Save line"}</Button>
        <Button size="sm" variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </div>
  );
}

/** A new line after this one: its role, tone, tag, voice and words. It has no take yet and is voiced with the others that wait. */
export function DramaAddLine({ versionId, blockId, options, language, onAdded, onCancel }: { versionId: number; blockId: string; options: DramaOptions; language: string; onAdded: () => void; onCancel: () => void }) {
  const [role, setRole] = useState(options.roles[0] ?? "");
  const [tone, setTone] = useState("");
  const [tag, setTag] = useState("");
  const [voice, setVoice] = useState("");
  const [text, setText] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function add() {
    setBusy(true);
    setError(null);
    try {
      await api.addDramaLine(versionId, blockId, { role, tone, tag, voice, text });
      onAdded();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="space-y-2 rounded-md border border-dashed p-3" data-testid={`add-line-${blockId}`}>
      <div className="flex flex-wrap gap-2">
        <select className={fieldClass} value={role} onChange={(e) => setRole(e.target.value)} aria-label="Role of the new line">{options.roles.map((r) => <option key={r} value={r}>{r}</option>)}</select>
        <Input lang={language} dir={isRtl(language) ? "rtl" : "ltr"} value={tone} onChange={(e) => setTone(e.target.value)} placeholder="tone" className="h-8 w-40" aria-label="Tone of the new line" />
        <Tags options={options} value={tag} onChange={setTag} label="Tag of the new line" />
        <Voices options={options} value={voice} onChange={setVoice} label="Voice of the new line" />
      </div>
      <Textarea lang={language} dir={isRtl(language) ? "rtl" : "ltr"} rows={2} value={text} onChange={(e) => setText(e.target.value)} className="text-base" aria-label="Words of the new line" />
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
      <div className="flex gap-2">
        <Button size="sm" onClick={add} disabled={busy || !text.trim()}>{busy ? "Adding…" : "Add line"}</Button>
        <Button size="sm" variant="secondary" onClick={onCancel} disabled={busy}>Cancel</Button>
      </div>
    </div>
  );
}

/** The lines taken out of the script: each can be put back where it stood. */
export function DeletedLines({ versionId, deleted, language, onRestored }: { versionId: number; deleted: DramaDeletedLine[]; language: string; onRestored: () => void }) {
  const [error, setError] = useState<string | null>(null);
  if (!deleted.length) return null;
  return (
    <div className="space-y-1 rounded-md border p-3" data-testid="deleted-lines">
      <p className="text-sm font-medium">Deleted lines ({deleted.length})</p>
      <ul className="space-y-1">
        {deleted.map((d) => (
          <li key={d.block_id} className="flex flex-wrap items-center gap-2 text-sm">
            <span dir="ltr" className="text-xs text-muted-foreground">{d.block_id}</span>
            <span>{d.role}</span>
            <span lang={language} dir={isRtl(language) ? "rtl" : "ltr"} className="text-muted-foreground line-through">{d.text}</span>
            <Button size="sm" variant="secondary" data-testid={`restore-${d.block_id}`}
              onClick={async () => { setError(null); try { await api.restoreDramaLine(versionId, d.block_id); onRestored(); } catch (e) { setError(e instanceof Error ? e.message : String(e)); } }}>Restore</Button>
          </li>
        ))}
      </ul>
      {error && <p role="alert" className="text-sm text-rose-700">{error}</p>}
    </div>
  );
}
