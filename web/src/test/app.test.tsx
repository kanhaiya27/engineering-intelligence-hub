import { describe, expect, it, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import type { ReactNode } from 'react'
import { parseSSE, streamChat } from '../api/client'
import { IdentityProvider, Markdown, MeasurementPanel, TrustBadge } from '../components/common'
import StatusPage from '../pages/StatusPage'
import { ChatTrace } from '../components/ChatTrace'
import { StalePanel } from '../components/StalePanel'
import type { OKFNavigation, StaleItem } from '../api/types'

const wrap = (ui: ReactNode) =>
  render(
    <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
      <MemoryRouter>
        <IdentityProvider>{ui}</IdentityProvider>
      </MemoryRouter>
    </QueryClientProvider>,
  )

afterEach(() => vi.restoreAllMocks())

describe('SSE', () => {
  it('parses one event block', () => {
    expect(parseSSE('event: delta\ndata: "Hel"')).toEqual({ event: 'delta', data: 'Hel' })
  })

  it('streams events split across network chunks', async () => {
    const chunks = ['event: conversation\ndata: {"conversation_id":"c1","bundle":"eih"}\n\nevent: del', 'ta\ndata: "A"\n\nevent: delta\ndata: "B"\n\n']
    const body = new ReadableStream({ start(c) { chunks.forEach((x) => c.enqueue(new TextEncoder().encode(x))); c.close() } })
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(body, { status: 200 }))
    const seen: string[] = []
    await streamChat({ question: 'q?' }, (e) => seen.push(e.event === 'delta' ? `delta:${e.data}` : e.event))
    expect(seen).toEqual(['conversation', 'delta:A', 'delta:B'])
  })

  it('surfaces a 503 from the API instead of an empty answer', async () => {
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({ detail: 'Ollama unavailable' }), { status: 503 }))
    await expect(streamChat({ question: 'q?' }, () => {})).rejects.toThrow('Ollama unavailable')
  })
})

describe('OKF rendering', () => {
  it('turns absolute and relative bundle links into in-app navigation', () => {
    const open = vi.fn()
    wrap(<Markdown text={'[abs](/tables/orders.md) [rel](../metrics/revenue.md) [web](https://x.org)'} conceptId="computations/revenue-ytd" onConcept={open} />)
    fireEvent.click(screen.getByText('abs'))
    fireEvent.click(screen.getByText('rel'))
    expect(open.mock.calls).toEqual([['tables/orders'], ['metrics/revenue']])
    expect(screen.getByText('web').getAttribute('target')).toBe('_blank')
  })

  it('labels trust tiers', () => {
    wrap(<TrustBadge tier="human-reviewed" />)
    expect(screen.getByText('Human-reviewed')).toBeInTheDocument()
  })
})

describe('measurements', () => {
  it('shows each value with its measurement tier and never invents missing energy', () => {
    wrap(<MeasurementPanel m={{ latency_ms: 2500, stage_ms: {}, input_tokens: 900, output_tokens: 120, gpu_energy_joules: null, energy_reliability: null, co2e_grams: null, carbon_intensity_gco2_per_kwh: 713, carbon_region: 'custom', cost_usd: 0, model_id: 'qwen2.5-coder:7b', model_digest: 'dae161e27b0e90dd', machine_id: 'laptop-a', tiers: { latency_ms: 'MEASURED', tokens: 'MEASURED', gpu_energy_joules: 'UNAVAILABLE', co2e_grams: 'UNAVAILABLE', cost_usd: 'ESTIMATED' } }} />)
    expect(screen.getByText('2.5 s')).toBeInTheDocument()
    expect(screen.getAllByText('UNAVAILABLE')).toHaveLength(2)
    expect(screen.getAllByText('—')).toHaveLength(2)
  })
})

describe('status page', () => {
  it('checks services once on demand (no polling of the GPU)', async () => {
    const fetchSpy = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(JSON.stringify({
      machine_id: 'laptop-a', checked_at: new Date().toISOString(),
      services: { qdrant: { ok: true, points: 53905 }, ollama: { ok: false, error: 'not reachable' } },
    }), { status: 200 }))
    wrap(<StatusPage />)
    await waitFor(() => expect(screen.getByText('53905')).toBeInTheDocument())
    expect(screen.getByText('DOWN')).toBeInTheDocument()
    await new Promise((r) => setTimeout(r, 50))
    expect(fetchSpy).toHaveBeenCalledTimes(1)
  })
})

const NAV: OKFNavigation = {
  question: 'q', mode: 'navigated', model_id: 'qwen2.5-coder:1.5b', model_digest: 'd7372fd828518a4d', seed_mode: 'semantic',
  stopped: 'enough', fallback_reason: null, concept_ids: ['auth/login', 'auth/tokens'],
  concepts: [
    { concept_id: 'auth/login', title: 'Login', type: 'API Endpoint', trust_tier: 'human-reviewed', status: 'stable', stale: false, reason: 'index', reasons: ['index', 'search'], depth: 2, via: 'auth/', score: null },
    { concept_id: 'auth/tokens', title: '<img src=x onerror=alert(1)>', type: 'Component', trust_tier: 'unverified', status: 'deprecated', stale: true, reason: 'link from auth/login', reasons: ['link from auth/login'], depth: 3, via: 'auth/login', score: null },
  ],
  steps: [
    { step: 0, action: 'index', target: '', via: null, reason: 'bundle root index.md' },
    { step: 0, action: 'search', target: 'auth/login', via: null, reason: 'semantic search hit' },
    { step: 1, action: 'index', target: 'auth/', via: '/', reason: 'index.md opened' },
    { step: 2, action: 'open', target: 'auth/login', via: 'auth/', reason: 'index' },
    { step: 3, action: 'link', target: 'auth/tokens', via: 'auth/login', reason: 'link from auth/login' },
  ],
  calls: [], rejected: [{ id: '../secret', step: '1', reason: 'path traversal refused' }],
  tokens: { input: 300, output: 20 }, ms: 812, llm_ms: 790, energy_joules: null,
}

describe('trace: sources used and navigation walk', () => {
  const trace = (nav: OKFNavigation, citations?: string[]) =>
    wrap(<ChatTrace turn={{ id: 't1', meta: citations ? { citations, invalid_citations: [] } : undefined, navigation: nav }} evidence={null} onEvidence={() => {}} />)

  it('shows the walk, trust/status/STALE flags and links to the Knowledge page, with bundle text escaped', () => {
    const { container } = trace(NAV, ['okf:auth/login'])
    const q = within(container)
    expect(q.getByText('Sources used')).toBeInTheDocument()
    expect(q.getByText('Navigation walk').closest('details')?.open).toBe(false) // closed by default
    expect(q.getByText('Knowledge concepts are machine-generated and not yet human-verified.')).toBeInTheDocument()
    expect(q.queryByText('Unverified')).toBeNull() // one note instead of a badge on every row
    const walk = q.getByLabelText('Navigation path')
    expect([...walk.querySelectorAll('li')].map((li) => li.getAttribute('data-action'))).toEqual(['index', 'index', 'open', 'link'])
    expect(walk.textContent).toContain('index.md (bundle root)')
    expect(walk.textContent).toContain('auth/index.md')
    expect(walk.textContent).toContain('← auth/login')
    expect(q.getAllByText('Login')[0].closest('a')?.getAttribute('href')).toBe('/knowledge?concept=auth%2Flogin')
    expect(q.getAllByText('<img src=x onerror=alert(1)>')[0].closest('li')?.className).toBe('uncited') // dimmed
    expect(q.getByText('STALE')).toBeInTheDocument()
    expect(q.getByText('deprecated')).toBeInTheDocument()
    expect(q.getByText('Human-reviewed')).toBeInTheDocument()
    expect(q.getByText('cited')).toBeInTheDocument()
    expect(container.querySelector('img')).toBeNull()  // untrusted title rendered as text
    expect(q.getAllByText('<img src=x onerror=alert(1)>').length).toBeGreaterThan(0)
    expect(container.textContent).toContain('../secret (path traversal refused)')
  })

  it('says so visibly when navigation fell back to search', () => {
    const { container } = trace({ ...NAV, mode: 'fallback', fallback_reason: 'invalid navigator reply (twice, round 1)' })
    expect(within(container).getByRole('alert').textContent).toContain('invalid navigator reply')
  })
})

describe('pipeline page: System E+OKF', () => {
  it('requests E+OKF as system E with okf_navigation (contract 1.1.0)', async () => {
    const { traceRequestBody } = await import('../pages/PipelinePage')
    expect(traceRequestBody('q?', 'E+OKF')).toEqual({ query: 'q?', system: 'E', okf_navigation: true })
    expect(traceRequestBody('q?', 'D')).toEqual({ query: 'q?', system: 'D' })
  })

  it('renders the navigation block as plain text', async () => {
    const { OKFNavigationBlock } = await import('../pages/PipelinePage')
    const metric = (value: number | null, unit: string) => ({ value, unit, provenance: value === null ? null : 'MEASURED', method: value === null ? 'not_available' : 'perf_counter' })
    const { container } = wrap(<OKFNavigationBlock nav={{
      bundle: 'eih', bundle_sha256: 'sha256:abcdef0123456789abcdef', mode: 'navigated', fallback_reason: null,
      navigator_model: 'qwen2.5-coder:7b', navigator_model_digest: 'dae161e27b0e90dd',
      steps: [{ step: 0, action: 'index', target: '', via: null }, { step: 1, action: 'index', target: 'flask/', via: '/' }, { step: 2, action: 'open', target: 'flask/dispatch', via: 'flask/' }],
      concepts: [{ concept_id: 'flask/dispatch', title: '<script>alert(1)</script>', trust_tier: 'unverified', status: 'deprecated', stale: true, reasons: ['index'], depth: 2 }],
      input_tokens: metric(66, 'tokens'), output_tokens: metric(14, 'tokens'), latency_ms: metric(812, 'ms'), energy_joules: metric(null, 'joules'),
    }} />)
    const q = within(container)
    expect(q.getByLabelText('OKF navigation').textContent).toContain('index.md (root)')
    expect(container.textContent).toContain('STALE')
    expect(container.textContent).toContain('<script>alert(1)</script>')
    expect(container.querySelector('script')).toBeNull()
    expect(q.getByText('n/a')).toBeInTheDocument() // unmeasured energy is not invented
  })
})

describe('review page: batch review', () => {
  const prop = (id: string, by: string, type: string) => ({
    id, bundle: 'eih', kind: 'update', concept_id: `code/demo/${id}.py`, proposed_frontmatter: { type }, proposed_body: 'x',
    rationale: 'r', proposed_by: by, created_at: '2026-11-29T00:00:00Z', base_hash: 'h', evidence: [], conflicts_with: [],
    status: 'pending', reviewed_by: null, reviewed_at: null, review_note: null,
  })

  it('filters by actor and sends the selected ids in one batch request', async () => {
    localStorage.setItem('eih.reviewer', 'ava')
    const calls: { url: string; body?: string }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      calls.push({ url, body: init?.body as string | undefined })
      if (url.endsWith('/okf/bundles')) return new Response(JSON.stringify([{ name: 'eih', default: true }]))
      if (url.includes('/proposals/batch')) return new Response(JSON.stringify({ action: 'approve', results: [{ id: 'a1', status: 'approved' }], counts: { approved: 1 } }))
      if (url.includes('/proposals')) return new Response(JSON.stringify([
        prop('a1', 'eih_enrichment/qwen2.5-coder-7b', 'Python Module'), prop('b2', 'eih_agent/qwen2.5-coder-7b', 'How-To')]))
      return new Response('{}')
    })
    const ReviewPage = (await import('../pages/ReviewPage')).default
    wrap(<ReviewPage />)
    await screen.findByLabelText('select code/demo/a1.py')
    fireEvent.change(screen.getByLabelText('Proposed by'), { target: { value: 'eih_enrichment/qwen2.5-coder-7b' } })
    expect(screen.queryByLabelText('select code/demo/b2.py')).toBeNull()
    fireEvent.click(screen.getByLabelText('select all shown'))
    expect(screen.getByText('Reject selected (1)')).toBeDisabled() // a rejection needs a note
    fireEvent.click(screen.getByText('Approve selected (1)'))
    await waitFor(() => expect(calls.some((c) => c.url.includes('/proposals/batch'))).toBe(true))
    const sent = JSON.parse(calls.find((c) => c.url.includes('/proposals/batch'))!.body!)
    expect(sent).toEqual({ reviewer: 'human:ava', action: 'approve', ids: ['a1'], note: '' })
    expect(await screen.findByRole('status')).toHaveTextContent('1 approved')
  })
})

describe('review page: research bundles are approve/reject only (ASK_ME Q5, C52)', () => {
  const proposal = (bundle: string) => ({
    proposal: { id: 'p1', bundle, kind: 'update', concept_id: 'code/demo/core', proposed_frontmatter: { type: 'Python Module' },
      proposed_body: 'enriched', rationale: 'r', proposed_by: 'eih_enrichment/qwen2.5-coder-7b', created_at: '2026-12-01T00:00:00Z',
      base_hash: 'h', evidence: [], conflicts_with: [], status: 'pending', reviewed_by: null, reviewed_at: null, review_note: null },
    current: null, stale: false,
  })
  const open = async (bundle: string) => {
    localStorage.setItem('eih.reviewer', 'ava')
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/okf/bundles')) return new Response(JSON.stringify([
        { name: 'eih', default: true, approve_reject_only: false }, { name: 'eih_research', default: false, approve_reject_only: true }]))
      if (url.includes('/proposals/p1')) return new Response(JSON.stringify(proposal(bundle)))
      if (url.includes('/proposals')) return new Response(JSON.stringify([proposal(bundle).proposal]))
      return new Response('{}')
    })
    const ReviewPage = (await import('../pages/ReviewPage')).default
    const view = render(
      <QueryClientProvider client={new QueryClient({ defaultOptions: { queries: { retry: false } } })}>
        <MemoryRouter initialEntries={[`/review/p1?bundle=${bundle}`]}>
          <IdentityProvider><Routes><Route path="/review/:proposalId" element={<ReviewPage />} /></Routes></IdentityProvider>
        </MemoryRouter>
      </QueryClientProvider>,
    )
    const ui = within(view.container)
    await ui.findByText('Approve')
    await ui.findByText(bundle === 'eih' ? /you become its author/ : /Edits are not allowed/) // bundle list loaded
    return { ui, unmount: view.unmount }
  }

  it('offers only approve and reject on a research bundle', async () => {
    const { ui, unmount } = await open('eih_research')
    expect(ui.queryByText('Edit before approving')).toBeNull()
    expect(ui.getByText('Reject')).toBeInTheDocument()
    unmount()
  })

  it('keeps the edit button on the app bundle', async () => {
    const { ui, unmount } = await open('eih')
    expect(ui.getByText('Edit before approving')).toBeInTheDocument()
    unmount()
  })
})

describe('knowledge page: stale concepts', () => {
  const ITEMS: StaleItem[] = [
    { concept_id: 'eih/docs/okf', title: '<img src=x onerror=alert(1)>', type: 'Project Document', generated_by: 'human:ava',
      generated_at: '2026-11-01T00:00:00Z', stale_after: null, action: 'refresh_proposal', pending_proposal: false,
      reasons: [{ kind: 'source_changed', detail: 'docs/okf.md changed at 2026-11-29T10:00:00+05:30' }] },
    { concept_id: 'notes/old', title: 'Old note', type: 'Note', generated_by: 'human:ava', generated_at: null,
      stale_after: '2026-01-01T00:00:00Z', action: 'review', pending_proposal: false,
      reasons: [{ kind: 'stale_after', detail: 'stale since 2026-01-01T00:00:00Z (§5.5)' }] },
  ]

  it('lists reasons as plain text and files a refresh proposal for the reviewer', async () => {
    localStorage.setItem('eih.reviewer', 'ava')
    const calls: { url: string; body?: string }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      calls.push({ url: String(input), body: init?.body as string | undefined })
      return new Response(JSON.stringify({ id: 'p1' }))
    })
    const { container } = wrap(<StalePanel bundle="eih" items={ITEMS} onOpen={() => {}} />)
    expect(container.querySelector('img')).toBeNull() // bundle text is never HTML
    const ui = within(container)
    expect(ui.getByText('<img src=x onerror=alert(1)>')).toBeInTheDocument()
    expect(ui.getByText('STALE')).toBeInTheDocument()
    expect(ui.getByText('SOURCE CHANGED')).toBeInTheDocument()
    expect(ui.getAllByText('Propose refresh')).toHaveLength(1) // only the refreshable one
    fireEvent.click(ui.getByText('Propose refresh'))
    await waitFor(() => expect(calls.length).toBe(1))
    expect(calls[0].url).toContain('/okf/bundles/eih/stale/eih/docs/okf/refresh')
    expect(JSON.parse(calls[0].body!)).toEqual({ requested_by: 'human:ava' })
    expect(await ui.findByText('review it')).toBeInTheDocument()
  })
})
