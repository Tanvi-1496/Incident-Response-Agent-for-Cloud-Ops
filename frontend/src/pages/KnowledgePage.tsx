import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import Markdown from "react-markdown";
import remarkGfm from "remark-gfm";
import * as Tabs from "@radix-ui/react-tabs";
import { Page } from "@/layout/Page";
import { Panel } from "@/components/ui/Panel";
import { Badge } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { EmptyState, ErrorState, Skeleton } from "@/components/ui/States";
import { useCompiledRunbooks, useKnowledgeDoc, useKnowledgeDocs, useKnowledgeSearch, useMemory } from "@/lib/api/hooks";
import type { Tone } from "@/components/ui/Badge";
import { fmtDateTime, humanise } from "@/lib/format";

const tabCls =
  "border-b-2 border-transparent px-3 py-2 text-sm text-ink-3 data-[state=active]:border-signal data-[state=active]:text-ink";
const KINDS = ["", "runbook", "postmortem", "architecture"];

/** One document, rendered as Markdown with raw HTML never interpreted: the corpus is content, not code. */
function DocView({ id, onClose }: { id: string; onClose: () => void }) {
  const d = useKnowledgeDoc(id);
  return (
    <Panel
      title={d.data?.title ?? id}
      meta={d.data?.path}
      actions={
        <Button size="sm" variant="ghost" onClick={onClose}>
          Close
        </Button>
      }
    >
      {d.isLoading ? (
        <Skeleton className="h-60" />
      ) : d.isError ? (
        <ErrorState error={d.error} />
      ) : d.data ? (
        <>
          <div className="mb-3 flex flex-wrap gap-1">
            <Badge>{d.data.kind}</Badge>
            {d.data.synthetic && <Badge tone="warning">synthetic</Badge>}
            {d.data.fault_classes.map((f) => (
              <Badge key={f} tone="signal">
                {humanise(f)}
              </Badge>
            ))}
            {d.data.actions.map((a) => (
              <Badge key={a} mono>
                {a}
              </Badge>
            ))}
          </div>
          <article className="report max-w-none">
            <Markdown remarkPlugins={[remarkGfm]}>{d.data.body}</Markdown>
          </article>
        </>
      ) : null}
    </Panel>
  );
}

function Search({ onOpen }: { onOpen: (id: string) => void }) {
  const [draft, setDraft] = useState("");
  const [q, setQ] = useState("");
  const [kind, setKind] = useState("");
  const r = useKnowledgeSearch(q, kind);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    setQ(draft.trim());
  };
  return (
    <div className="flex flex-col gap-3">
      <form onSubmit={submit} className="flex flex-wrap items-center gap-2">
        <input
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          maxLength={300}
          placeholder="Describe the symptom, e.g. timeouts acquiring a database connection"
          aria-label="Search the knowledge base"
          className="h-8 min-w-0 flex-1 rounded-xs border border-line bg-surface-2 px-2 text-sm text-ink"
        />
        <select aria-label="Kind" value={kind} onChange={(e) => setKind(e.target.value)} className="h-8 rounded-xs border border-line bg-surface-2 px-2 text-xs text-ink">
          {KINDS.map((k) => (
            <option key={k} value={k}>
              {k ? humanise(k) : "All kinds"}
            </option>
          ))}
        </select>
        <Button type="submit" size="sm" disabled={draft.trim().length < 2}>
          Search
        </Button>
      </form>
      {!q ? (
        <EmptyState title="Search the runbooks and postmortems" description="The same index and retrieval mode the Knowledge agent uses during an investigation." />
      ) : r.isLoading ? (
        <Skeleton className="h-40" />
      ) : r.isError ? (
        <ErrorState error={r.error} onRetry={() => r.refetch()} />
      ) : r.data && r.data.results.length === 0 ? (
        <EmptyState title="No matching documents" description="Try describing the symptom differently, or search all kinds." />
      ) : r.data ? (
        <>
          <p className="text-xs text-ink-3">
            {r.data.results.length} document(s) · mode {r.data.mode} · {r.data.index.embedder} · {r.data.index.store}
            {r.data.index.reranker ? ` · reranker ${r.data.index.reranker}` : ""}
          </p>
          <ol className="flex flex-col gap-2">
            {r.data.results.map((c) => (
              <li key={c.chunk_id} className="rounded-xs border border-line bg-surface-2 p-3">
                <div className="flex flex-wrap items-center gap-2">
                  <button type="button" className="text-left text-sm text-ink hover:text-signal" onClick={() => onOpen(c.doc_id)}>
                    {c.title}
                  </button>
                  <Badge>{c.kind}</Badge>
                  {c.synthetic && <Badge tone="warning">synthetic</Badge>}
                  <span className="ml-auto font-mono text-xs text-ink-3">{c.score.toFixed(3)}</span>
                </div>
                <p className="mt-1 text-xs text-ink-3">§ {c.section}</p>
                <p className="mt-1 text-sm text-ink-2">{c.snippet}</p>
              </li>
            ))}
          </ol>
        </>
      ) : null}
    </div>
  );
}

function Corpus({ onOpen }: { onOpen: (id: string) => void }) {
  const docs = useKnowledgeDocs();
  if (docs.isLoading) return <Skeleton className="h-40" />;
  if (docs.isError) return <ErrorState error={docs.error} onRetry={() => docs.refetch()} />;
  if (!docs.data?.length) return <EmptyState title="The corpus is empty" description="No documents were found in the knowledge directory." />;
  return (
    <ul className="divide-y divide-line/50">
      {docs.data.map((d) => (
        <li key={d.id} className="flex flex-wrap items-center gap-2 py-2">
          <button type="button" className="text-left text-sm text-ink hover:text-signal" onClick={() => onOpen(d.id)}>
            {d.title}
          </button>
          <Badge>{d.kind}</Badge>
          {d.synthetic && <Badge tone="warning">synthetic</Badge>}
          <span className="text-xs text-ink-3">{d.services.join(", ")}</span>
        </li>
      ))}
    </ul>
  );
}

function Memory() {
  const m = useMemory();
  if (m.isLoading) return <Skeleton className="h-40" />;
  if (m.isError) return <ErrorState error={m.error} onRetry={() => m.refetch()} />;
  if (!m.data?.length)
    return (
      <EmptyState
        title="No validated memory yet"
        description="An incident is remembered only after a person confirms its root cause in the Investigation Workspace."
      />
    );
  return (
    <ul className="flex flex-col gap-2">
      {m.data.map((r) => (
        <li key={r.incident} className="rounded-xs border border-line bg-surface-2 p-3 text-sm">
          <div className="flex flex-wrap items-center gap-2">
            <Link to={`/incidents/${r.incident}`} className="font-mono text-ink hover:text-signal">
              {r.incident}
            </Link>
            <Badge tone="signal">{humanise(r.fault_class)}</Badge>
            <span className="text-xs text-ink-3">{r.service ?? "—"}</span>
            {r.action_type && (
              <Badge tone={r.action_succeeded ? "healthy" : "neutral"} mono>
                {r.action_type}
                {r.action_succeeded === null ? "" : r.action_succeeded ? " ✓" : " ✗"}
              </Badge>
            )}
            <span className="ml-auto text-xs text-ink-3">
              confirmed by {r.confirmed_by ?? "unknown"} · {fmtDateTime(r.created_at)}
            </span>
          </div>
          <p className="mt-1 text-ink-2">{r.root_cause}</p>
          <p className="mt-1 text-xs text-ink-3">Resolution: {r.resolution}</p>
        </li>
      ))}
    </ul>
  );
}

const TIER_TONE: Record<string, Tone> = { LOW: "healthy", MEDIUM: "warning", HIGH: "critical", CRITICAL: "critical" };

/** Runbooks' typed aegis-action steps as the compiler accepted them, with the approval each will need. */
function Compiled({ onOpen }: { onOpen: (id: string) => void }) {
  const c = useCompiledRunbooks();
  if (c.isLoading) return <Skeleton className="h-40" />;
  if (c.isError) return <ErrorState error={c.error} onRetry={() => void c.refetch()} />;
  if (!c.data?.length) return <EmptyState title="No runbooks" description="Runbooks live in knowledge/runbooks." />;
  return (
    <ol className="flex flex-col gap-3 text-xs" aria-label="Compiled runbooks">
      {c.data.map((rb) => (
        <li key={rb.id} className="rounded-xs border border-line/60 p-2">
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" className="text-left text-ink underline-offset-2 hover:underline" onClick={() => onOpen(rb.id)}>
              {rb.title}
            </button>
            {rb.ok ? <Badge tone="healthy">compiles</Badge> : <Badge tone="critical">{rb.errors.length} error(s)</Badge>}
            <span className="text-ink-3">{rb.steps.length ? `${rb.steps.length} typed step(s)` : "prose only"}</span>
          </div>
          {rb.steps.length > 0 && (
            <ol className="mt-1.5 flex flex-col gap-1">
              {rb.steps.map((st) => (
                <li key={st.id} className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-ink-3">{st.order}.</span>
                  <Badge mono>{st.action}{Object.values(st.params).some((v) => v !== null) ? ` ${JSON.stringify(st.params)}` : ""}</Badge>
                  <Badge tone={TIER_TONE[st.tier]}>{st.tier}</Badge>
                  <span className="text-ink-3">{st.required_role ? `needs ${st.required_role}` : "runs automatically"}</span>
                  <span className="text-ink-3">· when {st.when.map(humanise).join(", ")}</span>
                  <p className="w-full pl-4 text-ink-2">{st.why}</p>
                </li>
              ))}
            </ol>
          )}
          {[...rb.errors.map((e) => ["error", e]), ...rb.notes.map((n) => ["note", n])].map(([k, t]) => (
            <p key={t} className={k === "error" ? "mt-1 text-critical" : "mt-1 text-ink-3"}>
              {k}: {t}
            </p>
          ))}
        </li>
      ))}
    </ol>
  );
}

/** Runbooks, postmortems and validated incident memory. Read-only. */
export function KnowledgePage() {
  const [open, setOpen] = useState<string | null>(null);
  return (
    <Page title="Knowledge" lede="What the Knowledge agent can cite, and the incidents AEGIS remembers because a person confirmed their root cause.">
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <Panel title="Knowledge base">
          <Tabs.Root defaultValue="search">
            <Tabs.List className="mb-3 flex border-b border-line" aria-label="Knowledge views">
              <Tabs.Trigger value="search" className={tabCls}>
                Search
              </Tabs.Trigger>
              <Tabs.Trigger value="corpus" className={tabCls}>
                All documents
              </Tabs.Trigger>
              <Tabs.Trigger value="memory" className={tabCls}>
                Incident memory
              </Tabs.Trigger>
              <Tabs.Trigger value="compiled" className={tabCls}>
                Runbook steps
              </Tabs.Trigger>
            </Tabs.List>
            <Tabs.Content value="search">
              <Search onOpen={setOpen} />
            </Tabs.Content>
            <Tabs.Content value="corpus">
              <Corpus onOpen={setOpen} />
            </Tabs.Content>
            <Tabs.Content value="memory">
              <Memory />
            </Tabs.Content>
            <Tabs.Content value="compiled">
              <Compiled onOpen={setOpen} />
            </Tabs.Content>
          </Tabs.Root>
        </Panel>
        {open ? (
          <DocView id={open} onClose={() => setOpen(null)} />
        ) : (
          <Panel title="Document">
            <EmptyState title="No document open" description="Open a search result or a document from the list." />
          </Panel>
        )}
      </div>
    </Page>
  );
}
