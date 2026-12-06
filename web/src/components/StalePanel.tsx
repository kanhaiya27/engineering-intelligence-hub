import { useMutation, useQueryClient } from '@tanstack/react-query'
import { Link } from 'react-router-dom'
import { api } from '../api/client'
import type { StaleItem } from '../api/types'
import { Empty, ErrorBox, ReviewerName, useIdentity } from './common'

const ACTION_TEXT: Record<StaleItem['action'], string> = {
  producer: 'The producer rewrites it on its next run (`python -m scripts.okf_produce produce`).',
  refresh_proposal: 'Can be refreshed from its source file as a proposal you then review.',
  review: 'Needs a person: re-verify it or edit it.',
}

/** Concepts past `stale_after` or whose source changed since `generated.at` (WORK_PLAN C47).
 *  All bundle text is rendered as plain text. */
export function StalePanel({ bundle, items, onOpen }: { bundle: string; items: StaleItem[]; onOpen: (id: string) => void }) {
  const { actor } = useIdentity()
  const qc = useQueryClient()
  const refresh = useMutation({
    mutationFn: (id: string) => api.proposeRefresh(bundle, id, actor!),
    onSuccess: () => qc.invalidateQueries({ queryKey: ['okf', bundle] }),
  })
  if (items.length === 0) return <Empty>No stale concepts: nothing is past its stale_after, and no checked source changed after its concept was written.</Empty>
  return (
    <div>
      {items.some((it) => it.action === 'refresh_proposal' && !it.pending_proposal) && <ReviewerName />}
      {refresh.isError && <ErrorBox error={refresh.error} />}
      {refresh.data && <div className="state">Proposal filed: <Link to={`/review/${refresh.data.id}`}>review it</Link>.</div>}
      <table className="data">
        <thead><tr><th>Concept</th><th>Why</th><th>Next step</th></tr></thead>
        <tbody>
          {items.map((it) => (
            <tr key={it.concept_id}>
              <td>
                <a href="#" onClick={(e) => { e.preventDefault(); onOpen(it.concept_id) }}>{it.title}</a>
                <div className="fine"><code>{it.concept_id}</code> · {it.type}</div>
              </td>
              <td>
                <ul className="plain">
                  {it.reasons.map((r, i) => <li key={i}><span className="badge status-deprecated">{r.kind === 'stale_after' ? 'STALE' : r.kind === 'source_missing' ? 'SOURCE MISSING' : 'SOURCE CHANGED'}</span> <span className="small">{r.detail}</span></li>)}
                </ul>
              </td>
              <td className="small">
                {ACTION_TEXT[it.action]}
                {it.action === 'refresh_proposal' && (
                  it.pending_proposal ? <div className="fine">A proposal is already pending.</div> :
                  !actor ? <div className="fine">Enter your reviewer name above to request a refresh proposal.</div> :
                  <div><button onClick={() => refresh.mutate(it.concept_id)} disabled={refresh.isPending}>Propose refresh</button></div>
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}
