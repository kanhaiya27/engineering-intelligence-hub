import { useState } from 'react'
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams, useSearchParams } from 'react-router-dom'
import { diffLines } from 'diff'
import YAML from 'yaml'
import { api } from '../api/client'
import type { Proposal } from '../api/types'
import { Empty, ErrorBox, Loading, ReviewerName, useIdentity } from '../components/common'

function Diff({ before, after }: { before: string; after: string }) {
  return (
    <pre className="diff">
      {diffLines(before, after).map((p, i) => (
        <span key={i} className={p.added ? 'add' : p.removed ? 'del' : ''}>{p.value}</span>
      ))}
    </pre>
  )
}

const doc = (fm: Record<string, unknown>, body: string) => `---\n${YAML.stringify(fm)}---\n\n${body}`

function ProposalReview({ bundle, id, reviewOnly = false }: { bundle: string; id: string; reviewOnly?: boolean }) {
  const { actor } = useIdentity()
  const qc = useQueryClient()
  const nav = useNavigate()
  const q = useQuery({ queryKey: ['proposals', bundle, id], queryFn: () => api.proposal(bundle, id) })
  const [note, setNote] = useState('')
  const [edit, setEdit] = useState<string | null>(null)
  const done = () => { qc.invalidateQueries({ queryKey: ['proposals'] }); qc.invalidateQueries({ queryKey: ['okf'] }) }
  const approve = useMutation({
    mutationFn: () => {
      let extra = {}
      if (edit !== null) {
        const m = edit.match(/^---\n([\s\S]*?)\n---\n?\n?([\s\S]*)$/)
        if (!m) throw new Error('Edited text must start with a --- frontmatter block ---')
        extra = { edited_frontmatter: YAML.parse(m[1]), edited_body: m[2] }
      }
      return api.approve(bundle, id, { reviewer: actor!, note, ...extra })
    },
    onSuccess: done,
  })
  const reject = useMutation({ mutationFn: () => api.reject(bundle, id, { reviewer: actor!, note }), onSuccess: done })
  if (q.isLoading) return <Loading />
  if (q.isError) return <ErrorBox error={q.error} />
  const { proposal: p, current, stale } = q.data!
  const proposed = doc(p.proposed_frontmatter, p.proposed_body)
  const before = current ? doc(Object.fromEntries(Object.entries(current.frontmatter).filter(([k]) => k !== 'generated' && k !== 'verified')), current.body) : ''
  return (
    <article className="proposal">
      <header>
        <div className="fine">{p.kind} · proposed by <code>{p.proposed_by}</code> · {new Date(p.created_at).toLocaleString()}</div>
        <h2><code>{p.concept_id}</code></h2>
        <span className={`badge status-${p.status}`}>{p.status}</span>
        {stale && p.status === 'pending' && <div className="state error">The concept changed after this proposal was made; approving will be refused as a conflict.</div>}
      </header>
      <h4>Rationale</h4>
      <p>{p.rationale}</p>
      {p.conflicts_with.length > 0 && <p className="state error">Agent says this conflicts with: {p.conflicts_with.map((c) => <code key={c}> {c}</code>)}</p>}
      <h4>Evidence the agent used</h4>
      <ul className="plain small">
        {p.evidence.map((e, i) => <li key={i}>{'okf' in e ? <Link to={`/knowledge?bundle=${bundle}&concept=${encodeURIComponent(String(e.okf))}`}>okf:{String(e.okf)}</Link>
          : 'src' in e && /^https:\/\//.test(String(e.resource ?? '')) ? <a href={String(e.resource)} target="_blank" rel="noreferrer noopener">src:{String(e.src)}</a>
          : <code>{JSON.stringify(e)}</code>}</li>)}
      </ul>
      <h4>{current ? 'Change (current → proposed)' : 'Proposed new concept'}</h4>
      {edit === null ? <Diff before={before} after={proposed} /> : <textarea className="mono" rows={18} value={edit} onChange={(e) => setEdit(e.target.value)} />}
      {p.status === 'pending' ? (
        actor ? (
          <div className="review-actions">
            <label>Review note<input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Required to reject" /></label>
            <div className="row">
              {reviewOnly ? null : edit === null ? <button onClick={() => setEdit(proposed)}>Edit before approving</button> : <button onClick={() => setEdit(null)}>Discard my edits</button>}
              <button className="primary" disabled={approve.isPending} onClick={() => approve.mutate()}>{edit === null ? 'Approve' : 'Approve with my edits'}</button>
              <button className="danger" disabled={!note.trim() || reject.isPending} onClick={() => reject.mutate()}>Reject</button>
            </div>
            {reviewOnly
              ? <p className="fine">Research bundle: approve as proposed or reject with a note. Edits are not allowed (ASK_ME Q5).</p>
              : <p className="fine">Approval writes the concept as <code>verified by {actor}</code>; with edits, you become its author.</p>}
          </div>
        ) : <div className="state error">Enter your reviewer name (left) to approve or reject.</div>
      ) : (
        <p className="fine">Reviewed by <code>{p.reviewed_by}</code> {p.reviewed_at && new Date(p.reviewed_at).toLocaleString()}{p.review_note ? `: ${p.review_note}` : ''}</p>
      )}
      {approve.data && (approve.data.status === 'conflict'
        ? <div className="state error">Conflict: {approve.data.reason}. Nothing was written.</div>
        : <div className="state ok">Approved and written to the bundle. <button onClick={() => nav(`/knowledge?bundle=${bundle}&concept=${encodeURIComponent(p.concept_id)}`)}>Open concept</button>
            {approve.data.sync_failures?.length ? ` Index sync failed: ${approve.data.sync_failures.map((f) => f.error).join('; ')}` : ''}</div>)}
      {(approve.isError || reject.isError) && <ErrorBox error={approve.error ?? reject.error} />}
    </article>
  )
}

const proposalType = (p: Proposal) => String(p.proposed_frontmatter?.type ?? '')

/** Approve or reject several pending proposals as-is. The API handles each one separately
 *  (own conflict check, own audit record); edits are only possible one at a time. */
function BatchBar({ bundle, ids, onDone }: { bundle: string; ids: string[]; onDone: () => void }) {
  const { actor } = useIdentity()
  const qc = useQueryClient()
  const [note, setNote] = useState('')
  const run = useMutation({
    mutationFn: (action: 'approve' | 'reject') => api.batchReview(bundle, { reviewer: actor!, action, ids, note }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ['proposals'] }); qc.invalidateQueries({ queryKey: ['okf'] }); onDone() },
  })
  if (!actor) return <div className="state error">Enter your reviewer name (left) to review in batch.</div>
  return (
    <div className="review-actions" aria-label="batch review">
      <label>Batch note<input value={note} onChange={(e) => setNote(e.target.value)} placeholder="Required to reject" /></label>
      <div className="row">
        <button className="primary" disabled={!ids.length || run.isPending} onClick={() => run.mutate('approve')}>Approve selected ({ids.length})</button>
        <button className="danger" disabled={!ids.length || !note.trim() || run.isPending} onClick={() => run.mutate('reject')}>Reject selected ({ids.length})</button>
      </div>
      {run.data && <p className="fine" role="status">{run.data.action}: {Object.entries(run.data.counts).map(([k, v]) => `${v} ${k}`).join(', ')}
        {run.data.results.filter((r) => r.status !== 'approved' && r.status !== 'rejected').map((r) => <span key={r.id}><br /><code>{r.id.slice(0, 8)}</code> {r.status}: {r.reason}</span>)}</p>}
      {run.isError && <ErrorBox error={run.error} />}
    </div>
  )
}

export default function ReviewPage() {
  const { proposalId } = useParams()
  const [params, setParams] = useSearchParams()
  const bundles = useQuery({ queryKey: ['okf', 'bundles'], queryFn: api.bundles })
  const bundle = params.get('bundle') ?? bundles.data?.find((b) => b.default)?.name ?? bundles.data?.[0]?.name
  const status = params.get('status') ?? 'pending'
  const reviewOnly = !!bundles.data?.find((b) => b.name === bundle)?.approve_reject_only
  const list = useQuery({ queryKey: ['proposals', bundle, status], queryFn: () => api.proposals(bundle!, status === 'all' ? undefined : status), enabled: !!bundle })
  const [actorFilter, setActorFilter] = useState('')
  const [typeFilter, setTypeFilter] = useState('')
  const [selected, setSelected] = useState<Set<string>>(new Set())
  if (bundles.isError) return <ErrorBox error={bundles.error} />
  const all = list.data ?? []
  const actors = [...new Set(all.map((p) => p.proposed_by))].sort()
  const types = [...new Set(all.map(proposalType).filter(Boolean))].sort()
  const shown = all.filter((p) => (!actorFilter || p.proposed_by === actorFilter) && (!typeFilter || proposalType(p) === typeFilter))
  const pendingShown = shown.filter((p) => p.status === 'pending')
  const chosen = pendingShown.filter((p) => selected.has(p.id)).map((p) => p.id)
  const toggle = (id: string) => setSelected((s) => { const n = new Set(s); if (n.has(id)) n.delete(id); else n.add(id); return n })
  return (
    <div className="kb-layout">
      <aside className="sidebar">
        <ReviewerName />
        <label>Bundle<select value={bundle ?? ''} onChange={(e) => setParams({ bundle: e.target.value, status })}>{bundles.data?.map((b) => <option key={b.name}>{b.name}</option>)}</select></label>
        <label>Status<select value={status} onChange={(e) => setParams({ bundle: bundle ?? '', status: e.target.value })}>
          {['pending', 'approved', 'rejected', 'conflict', 'all'].map((s) => <option key={s}>{s}</option>)}</select></label>
        <label>Proposed by<select aria-label="Proposed by" value={actorFilter} onChange={(e) => setActorFilter(e.target.value)}>
          <option value="">all</option>{actors.map((a) => <option key={a}>{a}</option>)}</select></label>
        <label>Type<select aria-label="Type" value={typeFilter} onChange={(e) => setTypeFilter(e.target.value)}>
          <option value="">all</option>{types.map((t) => <option key={t}>{t}</option>)}</select></label>
        {pendingShown.length > 0 && bundle && (
          <>
            <label className="row"><input type="checkbox" aria-label="select all shown"
              checked={chosen.length === pendingShown.length}
              onChange={(e) => setSelected(e.target.checked ? new Set(pendingShown.map((p) => p.id)) : new Set())} /> Select all shown ({pendingShown.length})</label>
            <BatchBar bundle={bundle} ids={chosen} onDone={() => setSelected(new Set())} />
          </>
        )}
        {list.isLoading ? <Loading /> : list.isError ? <ErrorBox error={list.error} /> : shown.length === 0 ? <Empty>No {status} proposals{actorFilter || typeFilter ? ' match the filters' : ''}.</Empty> : (
          <ul className="plain">
            {shown.map((p) => (
              <li key={p.id} className={p.id === proposalId ? 'active' : ''}>
                {p.status === 'pending' && <input type="checkbox" aria-label={`select ${p.concept_id}`} checked={selected.has(p.id)} onChange={() => toggle(p.id)} />}{' '}
                <Link to={`/review/${p.id}?bundle=${bundle}&status=${status}`}>{p.kind} <code>{p.concept_id}</code></Link>
                <div className="fine">{p.proposed_by}{proposalType(p) ? ` · ${proposalType(p)}` : ''} · {new Date(p.created_at).toLocaleString()}</div>
              </li>
            ))}
          </ul>
        )}
      </aside>
      <section className="kb-main">
        {proposalId && bundle ? <ProposalReview bundle={bundle} id={proposalId} reviewOnly={reviewOnly} /> : <Empty>Agent-proposed knowledge changes wait here for a person to approve, edit or reject. Nothing an agent writes reaches the bundle without approval.</Empty>}
      </section>
    </div>
  )
}
