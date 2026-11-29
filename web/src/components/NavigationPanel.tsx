import { Link } from 'react-router-dom'
import type { OKFNavigation, NavStep } from '../api/types'
import { StatusBadge, TrustBadge } from './common'

/**
 * "Knowledge used": the OKF navigator's walk (index -> concept -> linked concept) and the
 * concepts it handed to the answering model. Bundle text is untrusted, so every title, id and
 * reason is rendered as a plain React text node (escaped), never as HTML.
 */

const ACTION_LABEL: Record<NavStep['action'], string> = {
  index: 'index',
  auto: 'index',
  open: 'concept',
  link: 'linked concept',
  search: 'search hit',
  fallback: 'search (fallback)',
}

const knowledgeHref = (id: string) => `/knowledge?concept=${encodeURIComponent(id)}`

export function NavigationPanel({ nav, cited = [] }: { nav: OKFNavigation; cited?: string[] }) {
  const byId = new Map(nav.concepts.map((c) => [c.concept_id, c]))
  const walk = nav.steps.filter((s) => s.action !== 'search' || nav.mode === 'fallback')
  const searchHits = nav.steps.filter((s) => s.action === 'search')
  return (
    <details className="nav-panel" open>
      <summary>
        Knowledge used <span className="fine">({nav.concepts.length} concept{nav.concepts.length === 1 ? '' : 's'}, {nav.mode})</span>
      </summary>
      {nav.mode === 'fallback' && (
        <div className="state error" role="alert">
          Navigation failed, so these concepts come from search only: {nav.fallback_reason ?? 'unknown reason'}
        </div>
      )}
      <h4>Walk</h4>
      <ol className="plain nav-walk" aria-label="Navigation path">
        {walk.map((s, i) => {
          const c = byId.get(s.target)
          const label = s.target === '' ? 'index.md (bundle root)' : s.target.endsWith('/') ? `${s.target}index.md` : s.target
          return (
            <li key={i} style={{ paddingLeft: `${Math.min(s.step, 6) * 0.75}rem` }} data-action={s.action}>
              <span className="fine">{s.step > 0 ? `round ${s.step} · ` : ''}{ACTION_LABEL[s.action]}</span>{' '}
              {c ? <Link to={knowledgeHref(c.concept_id)}>{c.title}</Link> : <code>{label}</code>}
              {s.via && s.action === 'link' && <span className="fine"> ← {s.via}</span>}
            </li>
          )
        })}
      </ol>
      <h4>Concepts in the brief</h4>
      <ul className="plain">
        {nav.concepts.map((c) => (
          <li key={c.concept_id}>
            <Link to={knowledgeHref(c.concept_id)}>{c.title}</Link>{' '}
            <TrustBadge tier={c.trust_tier} /> <StatusBadge status={c.status} />
            {c.stale && <span className="badge status-stale" title="now ≥ stale_after (OKF §5.5)">STALE</span>}
            {cited.includes(`okf:${c.concept_id}`) && <span className="badge cited">cited</span>}
            <div className="fine"><code>{c.concept_id}</code> · {c.type} · via {c.reasons.join('; ')}</div>
          </li>
        ))}
        {nav.concepts.length === 0 && <li className="fine">No concept found in the bundle.</li>}
      </ul>
      {searchHits.length > 0 && nav.mode !== 'fallback' && (
        <p className="fine">Search seeds ({nav.seed_mode}): {searchHits.map((s) => s.target).join(', ')}</p>
      )}
      {nav.rejected.length > 0 && (
        <p className="fine">Dropped {nav.rejected.length} id(s) the model returned: {nav.rejected.map((r) => `${r.id} (${r.reason})`).join('; ')}</p>
      )}
      <p className="fine">
        Navigator {nav.model_id}{nav.model_digest ? ` (${nav.model_digest.slice(0, 12)})` : ''} · {nav.calls.length} call(s) ·{' '}
        {nav.tokens.input} in / {nav.tokens.output} out tokens · {Math.round(nav.ms)} ms · stopped: {nav.stopped}
      </p>
    </details>
  )
}
