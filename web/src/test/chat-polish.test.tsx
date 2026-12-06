import { describe, expect, it, vi, afterEach, beforeEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import App from '../App'
import ChatPage from '../pages/ChatPage'
import { IdentityProvider } from '../components/common'

const enc = new TextEncoder()
const sse = (event: string, data: unknown) => enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)
const json = (d: unknown, status = 200) => new Response(JSON.stringify(d), { status })

beforeEach(() => {
  localStorage.clear()
  Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1920 })
})
afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const CODE_EV = [{ n: 1, chunk_id: 'pallets/flask:src/flask/app.py:abc:chunk:7', repository: 'pallets/flask', source_path: 'src/flask/app.py', start_line: 880, end_line: 881, score: 0.9 }]
const CONCEPTS = [{ concept_id: 'flask/dispatch', title: 'Request dispatch', type: 'Concept', trust_tier: 'unverified', status: 'stable', stale: false, reason: 'search', score: 0.8 }]
const ANSWER = 'Flask calls `dispatch_request` [code:1] as described in [okf:flask/dispatch] and [code:9].\n\n```python\napp.dispatch_request()\n```'

type Stream = { send: (e: string, d: unknown) => void; close: () => void; body: { question: string; use_code: boolean; propose_updates?: boolean } }

/** Fake API: /chat/stream stays open until the test drives it; everything else answers from `routes`. */
function fakeApi(routes: Record<string, (init?: RequestInit) => Response | Promise<Response>> = {}) {
  const streams: Stream[] = []
  const calls: { url: string; method: string; body?: string }[] = []
  vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    calls.push({ url, method: init?.method ?? 'GET', body: init?.body as string | undefined })
    if (url.endsWith('/chat/stream') && !routes['/chat/stream']) {
      let ctrl!: ReadableStreamDefaultController<Uint8Array>
      const body = new ReadableStream<Uint8Array>({ start(c) { ctrl = c } })
      init?.signal?.addEventListener('abort', () => ctrl.error(new DOMException('aborted', 'AbortError')))
      streams.push({ send: (e, d) => ctrl.enqueue(sse(e, d)), close: () => ctrl.close(), body: JSON.parse(init!.body as string) })
      return new Response(body, { status: 200 })
    }
    for (const [k, fn] of Object.entries(routes)) if (url.includes(k)) return fn(init)
    if (url.includes('/conversations')) return json([])
    if (url.endsWith('/okf/bundles')) return json([{ name: 'eih', default: true }])
    return json({})
  })
  return { streams, calls }
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}

function renderChat(path = '/chat') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/chat" element={<><ChatPage /><Where /></>} />
          <Route path="/chat/:conversationId" element={<><ChatPage /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

const ask = (text: string) => {
  fireEvent.change(screen.getByLabelText('Question'), { target: { value: text } })
  fireEvent.keyDown(screen.getByLabelText('Question'), { key: 'Enter' })
}
const stages = () => [...document.querySelectorAll('.stages li')].map((li) => li.getAttribute('data-state'))

async function answered(api: ReturnType<typeof fakeApi>, answer = ANSWER, extra: Record<string, unknown> = {}) {
  ask('How does Flask dispatch?')
  await waitFor(() => expect(api.streams).toHaveLength(1))
  const s = api.streams[0]
  await act(async () => {
    s.send('conversation', { conversation_id: 'c1', bundle: 'eih', mode: 'question' })
    s.send('context', { concepts: CONCEPTS, retrieval_mode: 'navigated', code_evidence: CODE_EV, stage_ms: {} })
    s.send('delta', answer)
    s.send('answer', { conversation_id: 'c1', message_id: 'm2', answer, citations: ['code:1', 'okf:flask/dispatch'], invalid_citations: ['code:9'],
                       concepts: CONCEPTS, code_evidence: CODE_EV, proposals: [], rejected_proposals: [], retrieval_mode: 'navigated', mode: 'question', ...extra })
    s.close()
  })
  await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())
}

describe('progress while waiting', () => {
  it('ticks the stages from the SSE events, counts seconds, shows a cursor, then the real timings', async () => {
    let t = 1_000_000
    vi.spyOn(Date, 'now').mockImplementation(() => t)
    const api = fakeApi()
    renderChat()
    ask('How does Flask dispatch?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    expect(screen.getByLabelText('Progress')).toBeInTheDocument()
    expect(stages()).toEqual(['active', 'todo', 'todo', 'todo', 'todo'])
    expect(document.querySelector('.msg.streaming .typing-cursor')).not.toBeNull()
    expect(screen.getByText('Stop')).toBeInTheDocument()
    const s = api.streams[0]
    await act(async () => s.send('conversation', { conversation_id: 'c1', bundle: 'eih', mode: 'question' }))
    await waitFor(() => expect(stages()).toEqual(['done', 'active', 'todo', 'todo', 'todo']))
    await act(async () => s.send('navigation', { concepts: [], steps: [], mode: 'navigated', calls: [], rejected: [], tokens: { input: 0, output: 0 } }))
    await waitFor(() => expect(stages()).toEqual(['done', 'done', 'active', 'todo', 'todo']))
    t += 3_000
    await act(async () => s.send('context', { concepts: [], retrieval_mode: 'navigated', code_evidence: [], stage_ms: {} }))
    await waitFor(() => expect(stages()).toEqual(['done', 'done', 'done', 'active', 'todo']))
    await act(async () => { await new Promise((r) => setTimeout(r, 300)) }) // the elapsed counter ticks
    expect(screen.getByTestId('elapsed').textContent).toBe('3 s')
    t += 1_500
    await act(async () => s.send('delta', 'Hello'))
    await waitFor(() => expect(document.querySelector('.msg.streaming .msg-body')?.textContent).toBe('Hello'))
    t += 2_000
    await act(async () => {
      s.send('answer', { conversation_id: 'c1', message_id: 'm2', answer: 'Hello', citations: [], invalid_citations: [], concepts: [], code_evidence: [] })
      s.close()
    })
    await waitFor(() => expect(screen.getByText('answered in 6.5 s · first text after 4.5 s')).toBeInTheDocument())
    expect(screen.queryByLabelText('Progress')).toBeNull()
  })
})

describe('trace panel', () => {
  it('closes with its ✕, reopens from a small Trace toggle, and remembers the choice', async () => {
    fakeApi()
    renderChat()
    const trace = screen.getByRole('complementary', { name: 'Trace', hidden: true })
    expect(trace).toBeVisible()
    expect(screen.queryByText('Hide trace')).toBeNull() // the toolbar button is gone
    expect(screen.queryByRole('button', { name: 'Open trace' })).toBeNull() // no toggle while open
    const close = screen.getByRole('button', { name: 'Close trace' })
    expect(close).toHaveClass('trace-close') // 32 px hit area + hover style (index.css)
    expect(close.textContent).toBe('✕')
    fireEvent.click(close)
    expect(trace.hidden).toBe(true)
    expect(localStorage.getItem('eih.chat.traceOpen')).toBe('false')
    cleanup()
    renderChat()
    const open = screen.getByRole('button', { name: 'Open trace' }) // remembered: closed
    expect(open.textContent).toContain('Trace')
    fireEvent.click(open)
    expect(screen.getByRole('complementary', { name: 'Trace' })).toBeVisible()
    expect(screen.queryByRole('button', { name: 'Open trace' })).toBeNull()
  })

  it('is closed by default under 1400 px and shows the Trace toggle', () => {
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1366 })
    fakeApi()
    renderChat()
    expect(screen.getByRole('button', { name: 'Open trace' })).toBeInTheDocument()
    expect(screen.queryByText('Show trace')).toBeNull()
  })

})

describe('speed events', () => {
  it('ticks "Checking citations" on `checking`, and fills in proposals that arrive after the answer', async () => {
    const api = fakeApi()
    renderChat()
    ask('How does Flask dispatch?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    const s = api.streams[0]
    await act(async () => {
      s.send('conversation', { conversation_id: 'c1', bundle: 'eih', mode: 'question' })
      s.send('context', { concepts: CONCEPTS, retrieval_mode: 'navigated', code_evidence: CODE_EV, stage_ms: {} })
      s.send('delta', 'Text [code:1].')
    })
    await waitFor(() => expect(stages()).toEqual(['done', 'done', 'done', 'active', 'todo']))
    await act(async () => s.send('checking', {}))
    await waitFor(() => expect(stages()).toEqual(['done', 'done', 'done', 'done', 'active']))
    await act(async () => s.send('answer', {
      conversation_id: 'c1', message_id: 'm2', answer: 'Text [code:1].', citations: ['code:1'], invalid_citations: [], concepts: CONCEPTS,
      code_evidence: CODE_EV, proposals: [], rejected_proposals: [], retrieval_mode: 'navigated', mode: 'question', proposals_pending: true,
      app_settings: { model_id: 'qwen2.5-coder:7b', navigate: true, navigator_model: 'qwen2.5-coder:7b', propose_updates: true, k: 5, code_k: 4,
                      use_code: true, source: {} } }))
    // the answer shows at once, before the proposals
    await waitFor(() => expect(document.querySelector('.msg.assistant .msg-foot')).not.toBeNull())
    const trace = screen.getByRole('complementary', { name: 'Trace' })
    expect(within(trace).getByText(/Looking for knowledge gaps/)).toBeInTheDocument()
    expect(within(trace).getByTestId('ran-with').textContent).toBe('ran with qwen2.5-coder:7b · navigator on (qwen2.5-coder:7b) · proposals on')
    await act(async () => {
      s.send('proposals', { conversation_id: 'c1', message_id: 'm2', rejected_proposals: [], proposals: [
        { id: 'p1', bundle: 'eih', kind: 'create', concept_id: 'flask/refresh', proposed_frontmatter: {}, proposed_body: '', rationale: 'gap',
          proposed_by: 'eih_agent/x', created_at: '', base_hash: null, evidence: [], conflicts_with: [] }] })
      s.close()
    })
    await waitFor(() => expect(within(trace).getByText('gap', { exact: false })).toBeInTheDocument())
    expect(within(trace).queryByText(/Looking for knowledge gaps/)).toBeNull()
  })
})

describe('citations', () => {
  it('opens the code snippet with line numbers and a copy button, and the concept preview; invalid ones are red', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const api = fakeApi({
      '/chat/evidence/code/': () => json({ chunk_id: CODE_EV[0].chunk_id, repository: 'pallets/flask', source_path: 'src/flask/app.py', start_line: 880, end_line: 881,
                                           extension: '.py', commit_sha: 'x', content: 'def dispatch_request(self):\n    return view(**args)' }),
      '/concept/': () => json({ id: 'flask/dispatch', title: 'Request dispatch', type: 'Concept', body: Array.from({ length: 60 }, (_, i) => `line ${i + 1}`).join('\n') }),
    })
    Object.defineProperty(window, 'innerWidth', { configurable: true, value: 1366 }) // trace starts closed
    renderChat()
    await answered(api)
    const chips = [...document.querySelectorAll('.messages .cite-chip')] as HTMLButtonElement[]
    expect(chips.map((c) => `${c.dataset.cite}:${c.className.split(' ').pop()}`)).toEqual(['code:1:cite-valid', 'okf:flask/dispatch:cite-valid', 'code:9:cite-invalid'])
    expect(screen.getByText('dispatch_request').tagName).toBe('CODE') // citations next to code spans still work

    fireEvent.click(chips[0])
    expect(screen.getByRole('complementary', { name: 'Trace' })).toBeVisible() // a chip opens the trace
    const snippet = await screen.findByLabelText('Code snippet')
    expect([...snippet.querySelectorAll('td.ln')].map((td) => td.textContent)).toEqual(['880', '881'])
    expect(snippet.textContent).toContain('def dispatch_request(self):')
    expect(api.calls.some((c) => c.method === 'GET' && c.url.endsWith(`/chat/evidence/code/${encodeURIComponent(CODE_EV[0].chunk_id)}`))).toBe(true)
    fireEvent.click(screen.getByLabelText('Copy snippet'))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('def dispatch_request(self):\n    return view(**args)'))

    fireEvent.click(chips[1])
    const preview = await screen.findByTestId('evidence-okf')
    expect(await within(preview).findByText('Request dispatch')).toBeInTheDocument()
    expect(preview.querySelector('pre')?.textContent?.split('\n')).toHaveLength(41) // first 40 lines + …
    expect(within(preview).getByText('Open in Knowledge').getAttribute('href')).toBe('/knowledge?bundle=eih&concept=flask%2Fdispatch')

    fireEvent.click(chips[2])
    expect(await screen.findByText(/not in the evidence given to the model/)).toBeInTheDocument()
    // cited sources are marked, the unverified badge became one note
    const trace = screen.getByRole('complementary', { name: 'Trace' })
    expect(within(trace).getAllByText('cited').length).toBe(2)
    expect(within(trace).getByText('Knowledge concepts are machine-generated and not yet human-verified.')).toBeInTheDocument()
    expect(within(trace).queryByText('Unverified')).toBeNull()
  })

  it('copies a code block and the whole answer', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined)
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText } })
    const api = fakeApi()
    renderChat()
    await answered(api)
    const block = document.querySelector('.messages .codeblock') as HTMLElement
    expect(within(block).getByText('python')).toBeInTheDocument()
    fireEvent.click(within(block).getByLabelText('Copy code'))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('app.dispatch_request()'))
    expect(await within(block).findByText('Copied')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('Copy answer'))
    await waitFor(() => expect(writeText).toHaveBeenLastCalledWith(ANSWER))
  })
})

describe('errors', () => {
  it('turns a 503 into a box that names the service and the fix, with Retry', async () => {
    const api = fakeApi({ '/chat/stream': () => json({ detail: 'Ollama unavailable: not reachable at http://localhost:11434' }, 503) })
    renderChat()
    ask('How does Flask dispatch?')
    const box = await screen.findByRole('alert')
    expect(box.textContent).toContain('Ollama is not running')
    expect(box.textContent).toContain('Start Ollama')
    expect(within(box).getByText('Retry')).toBeInTheDocument()
    fireEvent.click(within(box).getByText('Retry'))
    await waitFor(() => expect(api.calls.filter((c) => c.url.endsWith('/chat/stream'))).toHaveLength(2))
  })

  it('names docker compose for Qdrant and says when the API is not reachable', async () => {
    fakeApi({ '/chat/stream': () => json({ detail: 'Qdrant unavailable: refused' }, 503) })
    renderChat()
    ask('q1')
    expect((await screen.findByRole('alert')).textContent).toContain('docker compose up -d')
    cleanup()
    vi.restoreAllMocks()
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      if (String(input).endsWith('/chat/stream')) return new Response('', { status: 500, statusText: 'Internal Server Error' }) // dev proxy, API down
      return json([])
    })
    renderChat()
    ask('q2')
    expect((await screen.findByRole('alert')).textContent).toContain('API not reachable on port 8000, is the API window running?')
  })

  it('shows a stream error with Retry', async () => {
    const api = fakeApi()
    renderChat()
    ask('q?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    await act(async () => { api.streams[0].send('error', { message: 'model crashed' }); api.streams[0].close() })
    const box = await screen.findByRole('alert')
    expect(box.textContent).toContain('model crashed')
    expect(within(box).getByText('Retry')).toBeInTheDocument()
  })

  it('shows "Stopped" after Stop', async () => {
    const api = fakeApi()
    renderChat()
    ask('q?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    fireEvent.click(screen.getByText('Stop'))
    expect(await screen.findByRole('status')).toHaveTextContent(/^Stopped/)
    expect(screen.getByText('Ask')).toBeInTheDocument()
  })
})

describe('header and reviewer name', () => {
  it('has no reviewer input in the header; Review shows "Reviewer name" with the same storage; chat works without it', async () => {
    fakeApi({ '/proposals': () => json([]) })
    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
    const ui = (path: string) => render(
      <QueryClientProvider client={qc}><MemoryRouter initialEntries={[path]}><IdentityProvider><App /></IdentityProvider></MemoryRouter></QueryClientProvider>)
    const v = ui('/chat')
    await screen.findByLabelText('Question')
    expect(v.container.querySelector('header input')).toBeNull()
    expect(screen.queryByLabelText('Reviewer name')).toBeNull()
    expect(screen.queryByText(/human:/)).toBeNull()
    ask('hi') // chat does not need a reviewer
    await waitFor(() => expect(screen.getByText('Stop')).toBeInTheDocument())
    cleanup()
    ui('/review')
    const input = await screen.findByLabelText('Reviewer name')
    fireEvent.change(input, { target: { value: 'ava' } })
    expect(localStorage.getItem('eih.reviewer')).toBe('ava')
  })
})

describe('composer', () => {
  it('sends a starter question with one click', async () => {
    const api = fakeApi()
    renderChat()
    expect(document.querySelectorAll('.starter')).toHaveLength(6)
    fireEvent.click(screen.getByText('How do I disable a Pylint check for one line only?'))
    await waitFor(() => expect(api.streams).toHaveLength(1))
    expect(api.streams[0].body.question).toBe('How do I disable a Pylint check for one line only?')
  })

  it('sends on Enter and keeps a new line on Shift+Enter', async () => {
    const api = fakeApi()
    renderChat()
    const box = screen.getByLabelText('Question')
    fireEvent.change(box, { target: { value: 'line 1' } })
    fireEvent.keyDown(box, { key: 'Enter', shiftKey: true })
    await act(async () => { await new Promise((r) => setTimeout(r, 20)) })
    expect(api.streams).toHaveLength(0)
    expect((box as HTMLTextAreaElement).value).toBe('line 1')
    fireEvent.keyDown(box, { key: 'Enter' })
    await waitFor(() => expect(api.streams).toHaveLength(1))
    expect((box as HTMLTextAreaElement).value).toBe('')
  })

  it('keeps the two options in an Advanced popover; proposals follow the server default until chosen', async () => {
    const api = fakeApi()
    renderChat()
    expect(screen.queryByLabelText('code evidence')).toBeNull()
    fireEvent.click(screen.getByText('Advanced'))
    const pop = screen.getByRole('dialog', { name: 'Advanced options' })
    const code = within(pop).getByLabelText('code evidence') as HTMLInputElement
    expect(code.checked).toBe(true)
    expect((within(pop).getByLabelText('allow knowledge proposals') as HTMLInputElement).checked).toBe(false)
    expect(within(pop).getByText(/server default/)).toBeInTheDocument()
    fireEvent.click(code)
    expect(localStorage.getItem('eih.chat.useCode')).toBe('false')
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(screen.queryByRole('dialog')).toBeNull()
    ask('q?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    expect(api.streams[0].body).toMatchObject({ use_code: false })
    expect(api.streams[0].body).not.toHaveProperty('propose_updates') // not chosen: the server's app default
  })

  it('sends propose_updates once the person ticks it, and remembers it', async () => {
    const api = fakeApi()
    renderChat()
    fireEvent.click(screen.getByText('Advanced'))
    fireEvent.click(within(screen.getByRole('dialog', { name: 'Advanced options' })).getByLabelText('allow knowledge proposals'))
    expect(localStorage.getItem('eih.chat.proposeUpdates')).toBe('true')
    fireEvent.keyDown(document, { key: 'Escape' })
    ask('q?')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    expect(api.streams[0].body).toMatchObject({ propose_updates: true })
  })
})

describe('history', () => {
  it('renames inline and deletes after a confirm', async () => {
    let convs = [{ id: 'c1', title: 'Old title', bundle: 'eih', created_at: '', updated_at: new Date(Date.now() - 2 * 3600_000).toISOString(), message_count: 2 },
                 { id: 'c2', title: 'Other chat', bundle: 'eih', created_at: '', updated_at: new Date().toISOString(), message_count: 2 }]
    const api = fakeApi({
      '/conversations/c1': (init) => {
        if (init?.method === 'PATCH') { convs = convs.map((c) => (c.id === 'c1' ? { ...c, title: JSON.parse(init.body as string).title } : c)); return json({ id: 'c1' }) }
        if (init?.method === 'DELETE') { convs = convs.filter((c) => c.id !== 'c1'); return json({ deleted: 'c1' }) }
        return json({ ...convs[0], messages: [] })
      },
      '/conversations': () => json(convs),
    })
    renderChat('/chat/c1')
    const history = await screen.findByRole('complementary', { name: 'History' })
    await within(history).findByText('Old title')
    expect(within(history).getByText('Old title').closest('li')?.className).toBe('active')
    expect(within(history).getByText(/2 h ago/)).toBeInTheDocument()

    fireEvent.click(within(history).getByLabelText('Rename Old title'))
    const input = within(history).getByLabelText('Chat title')
    fireEvent.change(input, { target: { value: 'Flask dispatch' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await within(history).findByText('Flask dispatch')
    expect(api.calls.filter((c) => c.method === 'PATCH')).toEqual([{ url: '/api/conversations/c1', method: 'PATCH', body: '{"title":"Flask dispatch"}' }])

    const confirm = vi.spyOn(window, 'confirm').mockReturnValueOnce(false).mockReturnValueOnce(true)
    fireEvent.click(within(history).getByLabelText('Delete Flask dispatch'))
    expect(api.calls.some((c) => c.method === 'DELETE')).toBe(false) // cancelled
    fireEvent.click(within(history).getByLabelText('Delete Flask dispatch'))
    await waitFor(() => expect(within(history).queryByText('Flask dispatch')).toBeNull())
    expect(confirm).toHaveBeenCalledTimes(2)
    expect(api.calls.filter((c) => c.method === 'DELETE').map((c) => c.url)).toEqual(['/api/conversations/c1'])
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/chat')) // the open chat was deleted
  })

  it('searches with ?q=', async () => {
    const api = fakeApi()
    renderChat()
    fireEvent.change(screen.getByLabelText('Search chats'), { target: { value: 'pytest' } })
    await waitFor(() => expect(api.calls.some((c) => c.url.endsWith('/conversations?q=pytest'))).toBe(true))
  })
})

describe('off-topic guard and notices (2026-12-06)', () => {
  const MEAS = { latency_ms: 300, input_tokens: 0, output_tokens: 0, tiers: {} }
  const OOS = 'I can only answer questions about the indexed code (Flask, FastAPI, Requests, pytest, Pylint, Sphinx) and the EIH project. Try: …'

  it('shows an out-of-scope reply with "Ask anyway", which resends with force=true; the Trace shows the mode', async () => {
    const api = fakeApi()
    renderChat()
    ask('how to make gajar ka halwa')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    const s = api.streams[0]
    expect(s.body).not.toHaveProperty('force')
    await act(async () => {
      s.send('conversation', { conversation_id: 'c1', bundle: 'eih', mode: 'out_of_scope' })
      s.send('delta', OOS)
      s.send('answer', { conversation_id: 'c1', message_id: 'm1', question: 'how to make gajar ka halwa', answer: OOS,
                         mode: 'out_of_scope', citations: [], invalid_citations: [], concepts: [], code_evidence: [],
                         notices: [], measurements: MEAS,
                         relevance: { in_scope: false, decided: true, okf_top_score: 0.5688, code_top_score: 0.4399,
                                      okf_min_score: 0.64, code_min_score: 0.65, forced: false, ms: 250 } })
      s.close()
    })
    await screen.findByText(/I can only answer questions/)
    expect(screen.getByTestId('trace-mode')).toHaveTextContent('mode: out_of_scope')
    expect(screen.getByTestId('trace-relevance')).toHaveTextContent('not relevant · knowledge 0.57 (min 0.64) · code 0.44 (min 0.65)')
    expect(screen.queryByText(/No source found/)).toBeNull()
    fireEvent.click(await screen.findByRole('button', { name: 'Ask anyway' }))
    await waitFor(() => expect(api.streams).toHaveLength(2))
    expect(api.streams[1].body).toMatchObject({ question: 'how to make gajar ka halwa', force: true })
  })

  it('shows the notices under the answer and the follow-up mode in the Trace', async () => {
    const api = fakeApi()
    renderChat()
    ask('continue')
    await waitFor(() => expect(api.streams).toHaveLength(1))
    const s = api.streams[0]
    await act(async () => {
      s.send('conversation', { conversation_id: 'c1', bundle: 'eih', mode: 'followup', followup_of: 'How does Flask dispatch?' })
      s.send('delta', 'More text.')
      s.send('answer', { conversation_id: 'c1', message_id: 'm1', question: 'continue', answer: 'More text.', mode: 'followup',
                         followup_of: 'How does Flask dispatch?', citations: [], invalid_citations: [], concepts: [],
                         code_evidence: [], measurements: MEAS,
                         notices: [{ kind: 'no_files', text: "EIH only answers here in the chat: it can't create files (PDF, documents, slides) or send email." },
                                   { kind: 'no_sources', text: "No source found in the indexed code; this may be from the model's general knowledge." }] })
      s.close()
    })
    expect(await screen.findByText(/No source found in the indexed code; this may be from the model's general knowledge\./)).toHaveAttribute('role', 'note')
    expect(screen.getByText(/can't create files/)).toBeInTheDocument()
    expect(screen.getByTestId('trace-mode')).toHaveTextContent('mode: follow-up')
    expect(screen.queryByRole('button', { name: 'Ask anyway' })).toBeNull()
  })
})
