import { Link } from 'react-router-dom'
import type { OKFNavigation, NavStep } from '../api/types'
import { knowledgeHref } from './chatUtils'

/**
 * The OKF navigator's walk (index -> concept -> linked concept), shown in the Trace under
 * "Navigation walk". Bundle text is untrusted, so every title, id and reason is rendered as a
 * plain React text node (escaped), never as HTML. The concepts themselves are listed under
 * "Sources used" (ChatTrace).
 */

const ACTION_LABEL: Record<NavStep['action'], string> = {
  index: 'index',
  auto: 'index',
  open: 'concept',
  link: 'linked concept',
  search: 'search hit',
  fallback: 'search (fallback)',
}

export function NavigationWalk({ nav }: { nav: OKFNavigation }) {
  const byId = new Map(nav.concepts.map((c) => [c.concept_id, c]))
  const walk = nav.steps.filter((s) => s.action !== 'search' || nav.mode === 'fallback')
  const searchHits = nav.steps.filter((s) => s.action === 'search')
  return (
    <div className="nav-panel">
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
    </div>
  )
}
