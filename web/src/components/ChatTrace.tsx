import { useQuery } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { ChatAnswer, CodeEvidence, OKFNavigation, TrustTier } from '../api/types'
import { CopyButton } from './ChatMarkdown'
import { knowledgeHref, languageOf, middleEllipsis } from './chatUtils'
import { ErrorBox, Loading, MeasurementPanel, StatusBadge, TrustBadge } from './common'
import { NavigationWalk } from './NavigationPanel'

const MODE_LABEL: Record<string, string> = {
  question: 'question', followup: 'follow-up', smalltalk: 'smalltalk', out_of_scope: 'out_of_scope',
}
const fmtScore = (s: number | null | undefined) => (s == null ? 'n/a' : s.toFixed(2))

/** What the Trace needs from one assistant turn (live stream or stored message). */
export interface TraceTurn {
  id: string
  meta?: Partial<ChatAnswer> & { error?: string }
  context?: { concepts: ChatAnswer['concepts']; retrieval_mode: string; code_evidence: CodeEvidence[] }
  navigation?: OKFNavigation
  followupOf?: string | null
}

export interface EvidenceRef {
  kind: 'code' | 'okf'
  ref: string
}

interface SourceRow {
  concept_id: string
  title: string
  type: string
  trust_tier: TrustTier
  status: string
  stale: boolean
  why: string
}

/** Paths can be long: shortened in the middle, never wider than the panel, full text on hover. */
export function Path({ text, max = 40 }: { text: string; max?: number }) {
  return <code className="path" title={text}>{middleEllipsis(text, max)}</code>
}

function Section({ title, count, open = false, children }: { title: string; count?: string; open?: boolean; children: React.ReactNode }) {
  return (
    <details className="trace-section" open={open}>
      <summary>{title}{count ? <span className="fine"> {count}</span> : null}</summary>
      <div className="trace-section-body">{children}</div>
    </details>
  )
}

export function SourcesList({ rows, cited, bundle, nav }: { rows: SourceRow[]; cited: string[] | null; bundle?: string | null; nav?: OKFNavigation }) {
  return (
    <>
      {nav?.mode === 'fallback' && (
        <div className="state error" role="alert">
          Navigation failed, so these concepts come from search only: {nav.fallback_reason ?? 'unknown reason'}
        </div>
      )}
      <ul className="plain sources">
        {rows.map((c) => {
          const isCited = cited?.includes(`okf:${c.concept_id}`)
          return (
            <li key={c.concept_id} className={cited && !isCited ? 'uncited' : ''}>
              <Link to={knowledgeHref(c.concept_id, bundle)}>{c.title}</Link>{' '}
              {isCited && <span className="badge cited">cited</span>}
              {c.trust_tier !== 'unverified' && <TrustBadge tier={c.trust_tier} />}
              <StatusBadge status={c.status} />
              {c.stale && <span className="badge status-stale" title="now ≥ stale_after (OKF §5.5)">STALE</span>}
              <div className="fine"><Path text={c.concept_id} /> · {c.type} · via {c.why}</div>
            </li>
          )
        })}
        {rows.length === 0 && <li className="fine">No concept found in the bundle.</li>}
      </ul>
    </>
  )
}

function CodeViewer({ ev }: { ev: CodeEvidence }) {
  const q = useQuery({ queryKey: ['code-chunk', ev.chunk_id], queryFn: () => api.codeChunk(ev.chunk_id!), enabled: !!ev.chunk_id, staleTime: Infinity })
  const path = q.data?.source_path ?? ev.source_path ?? ''
  const start = q.data?.start_line ?? ev.start_line ?? 1
  const end = q.data?.end_line ?? ev.end_line
  return (
    <div className="evidence" data-testid="evidence-code">
      <div className="evidence-head">
        <strong>[code:{ev.n}]</strong> <span>{q.data?.repository ?? ev.repository}</span>
        <div><Path text={`${path}${start ? `:${start}${end ? `-${end}` : ''}` : ''}`} max={46} /></div>
      </div>
      {!ev.chunk_id && <p className="fine">This answer was stored before code evidence kept its chunk id, so the snippet cannot be loaded.</p>}
      {q.isLoading && <Loading what="Loading snippet" />}
      {q.isError && <ErrorBox error={q.error} />}
      {q.data && (
        <div className="codeblock">
          <div className="codeblock-head">
            <span className="codeblock-lang">{languageOf(q.data.extension)}</span>
            <CopyButton text={q.data.content} label="Copy snippet" />
          </div>
          <table className="numbered" aria-label="Code snippet"><tbody>
            {q.data.content.split('\n').map((line, i) => (
              <tr key={i}><td className="ln">{start + i}</td><td className="src">{line || ' '}</td></tr>
            ))}
          </tbody></table>
        </div>
      )}
    </div>
  )
}

function ConceptViewer({ id, bundle }: { id: string; bundle: string }) {
  const q = useQuery({ queryKey: ['chat-concept', bundle, id], queryFn: () => api.concept(bundle, id), staleTime: 60_000 })
  const lines = q.data?.body.split('\n') ?? []
  return (
    <div className="evidence" data-testid="evidence-okf">
      {q.isLoading && <Loading what="Loading concept" />}
      {q.isError && <ErrorBox error={q.error} />}
      {q.data && (
        <>
          <div className="evidence-head">
            <strong>{q.data.title}</strong> <span className="badge">{q.data.type}</span>
            <div><Path text={id} max={46} /></div>
          </div>
          <pre className="concept-preview">{lines.slice(0, 40).join('\n')}{lines.length > 40 ? '\n…' : ''}</pre>
          <Link to={knowledgeHref(id, bundle)}>Open in Knowledge</Link>
        </>
      )}
    </div>
  )
}

function EvidenceViewer({ sel, turn, bundle, invalid, onClose }: { sel: EvidenceRef; turn: TraceTurn; bundle?: string | null; invalid: boolean; onClose: () => void }) {
  const code = turn.meta?.code_evidence ?? turn.context?.code_evidence ?? []
  const ev = sel.kind === 'code' ? code.find((c) => String(c.n) === sel.ref) : undefined
  return (
    <section className="trace-evidence" aria-label="Evidence">
      <div className="row">
        <h4>Evidence <code>{sel.kind}:{sel.ref}</code></h4>
        <span className="spacer" />
        <button type="button" className="ghost small" onClick={onClose} aria-label="Close evidence">×</button>
      </div>
      {invalid || (sel.kind === 'code' && !ev) ? (
        <div className="state error">This citation is not in the evidence given to the model, so it cannot be checked.</div>
      ) : sel.kind === 'code' ? <CodeViewer ev={ev!} />
        : bundle ? <ConceptViewer id={sel.ref} bundle={bundle} /> : <Loading />}
    </section>
  )
}

export function ChatTrace({ turn, bundle, evidence, onEvidence }: {
  turn?: TraceTurn
  bundle?: string | null
  evidence: EvidenceRef | null
  onEvidence: (e: EvidenceRef | null) => void
}) {
  const meta = turn?.meta
  const nav = meta?.okf_navigation ?? turn?.navigation ?? undefined
  const cited = meta?.citations ?? null // null while the answer is still being written
  const invalid = meta?.invalid_citations ?? []
  const rows: SourceRow[] = nav
    ? nav.concepts.map((c) => ({ ...c, why: c.reasons.join('; ') }))
    : (meta?.concepts ?? turn?.context?.concepts ?? []).map((c) => ({ ...c, why: c.reason }))
  const code = meta?.code_evidence ?? turn?.context?.code_evidence ?? []
  const followup = meta?.followup_of ?? turn?.followupOf
  const hasAny = !!(meta || turn?.context || nav)
  return (
    <div className="trace-body">
      {rows.some((r) => r.trust_tier === 'unverified') && (
        <p className="trace-note">Knowledge concepts are machine-generated and not yet human-verified.</p>
      )}
      {followup && <p className="fine" data-testid="followup-of">follow-up of: {followup}</p>}
      {meta?.mode && <p className="fine" data-testid="trace-mode">mode: {MODE_LABEL[meta.mode] ?? meta.mode}</p>}
      {meta?.mode === 'smalltalk' && <p className="fine">Small talk: answered instantly, no retrieval, 0 tokens.</p>}
      {meta?.mode === 'out_of_scope' && <p className="fine">Out of scope: nothing relevant was found, so the model was not called (0 tokens).</p>}
      {meta?.relevance && (
        <p className="fine" data-testid="trace-relevance">
          scope check: {meta.relevance.in_scope ? 'relevant' : 'not relevant'}
          {' '}· knowledge {fmtScore(meta.relevance.okf_top_score)} (min {fmtScore(meta.relevance.okf_min_score)})
          {' '}· code {fmtScore(meta.relevance.code_top_score)} (min {fmtScore(meta.relevance.code_min_score)})
          {meta.relevance.forced ? ' · asked anyway' : ''}
        </p>
      )}
      {meta?.app_settings && (
        <p className="fine" data-testid="ran-with">
          ran with {meta.app_settings.model_id} · navigator {meta.app_settings.navigate ? `on (${meta.app_settings.navigator_model})` : 'off'}
          {' '}· proposals {meta.app_settings.propose_updates ? 'on' : 'off'}
        </p>
      )}
      {!hasAny && <div className="state empty">Select an answer to see its sources and measurements.</div>}
      {turn && evidence && (
        <EvidenceViewer key={`${turn.id}-${evidence.kind}-${evidence.ref}`} sel={evidence} turn={turn} bundle={bundle}
                        invalid={invalid.includes(`${evidence.kind}:${evidence.ref}`)} onClose={() => onEvidence(null)} />
      )}
      {invalid.length > 0 && (
        <div className="state error">Invalid citations (not in the evidence): {invalid.join(', ')}</div>
      )}
      {hasAny && meta?.mode !== 'smalltalk' && meta?.mode !== 'out_of_scope' && (
        <Section title="Sources used" open count={`(${cited ? `${rows.filter((r) => cited.includes(`okf:${r.concept_id}`)).length} cited of ` : ''}${rows.length}${meta?.retrieval_mode || turn?.context?.retrieval_mode ? `, ${meta?.retrieval_mode ?? turn?.context?.retrieval_mode}` : ''})`}>
          <SourcesList rows={rows} cited={cited} bundle={bundle} nav={nav} />
        </Section>
      )}
      {code.length > 0 && (
        <Section title="Code evidence" open count={`(${code.length})`}>
          <ul className="plain sources">
            {code.map((c) => {
              const isCited = cited?.includes(`code:${c.n}`)
              return (
                <li key={c.n} className={cited && !isCited ? 'uncited' : ''}>
                  <button type="button" className="cite-chip cite-valid" onClick={() => onEvidence({ kind: 'code', ref: String(c.n) })}
                          title="Show the snippet">code {c.n}</button>{' '}
                  {isCited && <span className="badge cited">cited</span>}
                  <span className="small">{c.repository}</span>
                  <div><Path text={`${c.source_path ?? ''}${c.start_line ? `:${c.start_line}-${c.end_line}` : ''}`} /></div>
                </li>
              )
            })}
          </ul>
        </Section>
      )}
      {nav && (
        <Section title="Navigation walk" count={`(${nav.steps.length} steps, ${nav.mode})`}>
          <NavigationWalk nav={nav} />
        </Section>
      )}
      {meta?.measurements && (
        <Section title="Measurements">
          <MeasurementPanel m={meta.measurements} />
        </Section>
      )}
      {meta?.proposals_pending ? (
        <p className="fine" role="status">Looking for knowledge gaps to propose (after the answer)…</p>
      ) : null}
      {meta?.proposals_error ? <p className="fine">Proposal step failed: {meta.proposals_error}</p> : null}
      {(meta?.proposals?.length || meta?.rejected_proposals?.length) ? (
        <Section title="Proposals" open count={`(${meta?.proposals?.length ?? 0})`}>
          <ul className="plain">
            {meta?.proposals?.map((p) => (
              <li key={p.id}>
                <Link to={`/review/${p.id}`}>{p.kind} <Path text={p.concept_id} /></Link> — {p.rationale}
              </li>
            ))}
          </ul>
          {meta?.rejected_proposals?.length ? (
            <p className="fine">{meta.rejected_proposals.length} malformed proposal(s) discarded: {meta.rejected_proposals.map((r) => r.reason).join('; ')}</p>
          ) : null}
        </Section>
      ) : null}
    </div>
  )
}
