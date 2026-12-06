import { describe, expect, it, vi, afterEach } from 'vitest'
import { render, screen, fireEvent, waitFor, within, act, cleanup } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import ChatPage from '../pages/ChatPage'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const enc = new TextEncoder()
const sse = (event: string, data: unknown) => enc.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`)

interface Msg { id: string; role: 'user' | 'assistant'; content: string; meta: unknown; created_at: string }

/** A fake API that stores messages like apps/api does; each stream stays open until the test finishes it. */
function fakeServer() {
  const convs: Record<string, { id: string; title: string; messages: Msg[] }> = {}
  const streams: { body: { question: string; conversation_id: string | null }; send: (e: string, d: unknown) => void; finish: (answer: string) => void }[] = []
  let n = 0
  const fetchSpy = vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
    const url = String(input)
    if (url.endsWith('/chat/stream')) {
      const body = JSON.parse(init!.body as string)
      const cid: string = body.conversation_id ?? `c${++n}`
      convs[cid] ??= { id: cid, title: body.question, messages: [] }
      const q: Msg = { id: `m${++n}`, role: 'user', content: body.question, meta: null, created_at: '' }
      convs[cid].messages.push(q)
      let ctrl!: ReadableStreamDefaultController<Uint8Array>
      const stream = new ReadableStream<Uint8Array>({ start(c) { ctrl = c } })
      const s = {
        body,
        send: (e: string, d: unknown) => ctrl.enqueue(sse(e, d)),
        finish: (answer: string) => {
          const a: Msg = { id: `m${++n}`, role: 'assistant', content: answer, meta: { answer }, created_at: '' }
          convs[cid].messages.splice(convs[cid].messages.indexOf(q) + 1, 0, a) // stored after its question
          ctrl.enqueue(sse('delta', answer))
          ctrl.enqueue(sse('answer', { conversation_id: cid, message_id: a.id, answer, citations: [], concepts: [], code_evidence: [] }))
          ctrl.close()
        },
      }
      streams.push(s)
      queueMicrotask(() => s.send('conversation', { conversation_id: cid, bundle: 'eih', followup_of: body.question === 'continue' ? 'Q1?' : null }))
      return new Response(stream, { status: 200 })
    }
    const m = url.match(/\/conversations\/([^/?]+)$/)
    if (m) return new Response(JSON.stringify({ ...convs[m[1]], bundle: 'eih', created_at: '', updated_at: '' }))
    if (url.includes('/conversations')) {
      return new Response(JSON.stringify(Object.values(convs).map((c) => ({ id: c.id, title: c.title, bundle: 'eih', created_at: '', updated_at: new Date().toISOString(), message_count: c.messages.length }))))
    }
    return new Response('[]')
  })
  const streamCalls = () => fetchSpy.mock.calls.filter(([u]) => String(u).endsWith('/chat/stream')).length
  return { convs, streams, streamCalls }
}

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}

function renderChat(path = '/chat') {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/chat" element={<><ChatPage /><Where /></>} />
          <Route path="/chat/:conversationId" element={<><ChatPage /><Where /></>} />
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
  // the text of each bubble (progress, timing and Copy buttons are not part of the message)
  const messages = () => [...view.container.querySelectorAll('.messages .msg')].map((el) => `${el.classList.contains('user') ? 'user' : 'assistant'}:${el.querySelector('.msg-body')?.textContent ?? ''}`)
  const send = (text: string) => {
    fireEvent.change(screen.getByLabelText('Question'), { target: { value: text } })
    fireEvent.keyDown(screen.getByLabelText('Question'), { key: 'Enter' })
  }
  return { ...view, messages, send }
}

describe('chat: a new conversation', () => {
  it('shows the first question and its answer without a reload, and lists the chat in History at once', async () => {
    const srv = fakeServer()
    const ui = renderChat('/chat')
    ui.send('How does Flask dispatch a request?')
    // While the answer is streaming: the question is visible, the URL and History already have the new chat.
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/chat/c1'))
    expect(ui.messages()[0]).toBe('user:How does Flask dispatch a request?')
    expect(screen.getByText('Stop')).toBeInTheDocument()
    const history = ui.container.querySelector('.conv-list') as HTMLElement
    expect(within(history).getByText('How does Flask dispatch a request?').closest('a')?.getAttribute('href')).toBe('/chat/c1')
    expect(ui.messages()).toHaveLength(2) // busy did not wipe the pending turns

    await act(async () => srv.streams[0].finish('Flask calls dispatch_request.'))
    await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())
    expect(ui.messages()).toEqual(['user:How does Flask dispatch a request?', 'assistant:Flask calls dispatch_request.'])
    // after the refetch of the stored conversation the view is the same
    await waitFor(() => expect(ui.container.querySelector('.messages .msg .msg-body')?.textContent).toBe('How does Flask dispatch a request?'))
    expect(ui.messages()).toEqual(['user:How does Flask dispatch a request?', 'assistant:Flask calls dispatch_request.'])
  })
})

describe('chat: message order', () => {
  it('cannot send while an answer is streaming, so turns stay user, assistant, user, assistant', async () => {
    const srv = fakeServer()
    const ui = renderChat('/chat')
    ui.send('Q1?')
    await waitFor(() => expect(screen.getByTestId('where').textContent).toBe('/chat/c1'))
    await act(async () => srv.streams[0].finish('A1'))
    await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())

    ui.send('continue')
    await waitFor(() => expect(screen.getByText('Stop')).toBeInTheDocument())
    ui.send('hi bro') // Enter while busy: refused, the text stays in the box
    fireEvent.keyDown(screen.getByLabelText('Question'), { key: 'Enter' })
    expect(srv.streamCalls()).toBe(2)
    expect((screen.getByLabelText('Question') as HTMLTextAreaElement).value).toBe('hi bro')

    await act(async () => srv.streams[1].finish('A2'))
    await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())
    ui.send('hi bro')
    await waitFor(() => expect(srv.streamCalls()).toBe(3))
    await act(async () => srv.streams[2].finish('Hi!'))
    await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())
    const expected = ['user:Q1?', 'assistant:A1', 'user:continue', 'assistant:A2', 'user:hi bro', 'assistant:Hi!']
    await waitFor(() => expect(ui.messages()).toEqual(expected))
    expect(srv.convs.c1.messages.map((m) => m.content)).toEqual(['Q1?', 'A1', 'continue', 'A2', 'hi bro', 'Hi!'])
  })

  it('sends only once on a fast double Enter', async () => {
    const srv = fakeServer()
    renderChat('/chat')
    fireEvent.change(screen.queryByLabelText('Question')!, { target: { value: 'Q1?' } })
    const box = screen.getByLabelText('Question')
    act(() => {
      fireEvent.keyDown(box, { key: 'Enter' })
      fireEvent.keyDown(box, { key: 'Enter' })
    })
    await waitFor(() => expect(screen.getByText('Stop')).toBeInTheDocument())
    expect(srv.streamCalls()).toBe(1)
  })

  it('shows "follow-up of" in the trace for a follow-up', async () => {
    const srv = fakeServer()
    const ui = renderChat('/chat')
    ui.send('Q1?')
    await waitFor(() => expect(srv.streamCalls()).toBe(1))
    await act(async () => srv.streams[0].finish('A1'))
    await waitFor(() => expect(screen.getByText('Ask')).toBeInTheDocument())
    ui.send('continue')
    await waitFor(() => expect(screen.getByTestId('followup-of').textContent).toBe('follow-up of: Q1?'))
  })
})
