import { afterEach, describe, expect, it, vi } from 'vitest'
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import ProjectsPage from '../pages/ProjectsPage'
import ProjectMapPage from '../pages/ProjectMapPage'
import ProjectChatPage from '../pages/ProjectChatPage'

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
})

const project = {
  id: 'proj123456', name: 'Shop', path: 'C:\\code\\shop', status: 'ready', error: null,
  files: 12, chunks: 24, symbols: 8, refs: 20, modules: 2, indexing: false, progress: null,
  last_indexed_at: null, model: 'qwen2.5-coder:7b',
}

function renderRoutes(path: string) {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  const view = render(
    <QueryClientProvider client={queryClient}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route path="/projects" element={<ProjectsPage />} />
          <Route path="/projects/:projectId" element={<ProjectMapPage />} />
          <Route path="/projects/:projectId/chat" element={<ProjectChatPage />} />
          <Route path="/projects/:projectId/chat/:conversationId" element={<ProjectChatPage />} />
        </Routes>
        <Location />
      </MemoryRouter>
    </QueryClientProvider>,
  )
  return view
}

function Location() {
  return <div data-testid="location">{useLocation().pathname}</div>
}

describe('Project mode pages', () => {
  it('opens a local folder from Projects and routes into its chat', async () => {
    const calls: { url: string; method: string; body?: string }[] = []
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      calls.push({ url, method, body: init?.body as string | undefined })
      if (url.endsWith('/projects') && method === 'POST') return new Response(JSON.stringify(project), { status: 201 })
      if (url.endsWith('/projects')) return new Response(JSON.stringify([]))
      return new Response('{}')
    })
    renderRoutes('/projects')
    const path = 'C:\\Users\\ava\\source\\my-project'
    fireEvent.change(screen.getByLabelText('Project folder path'), { target: { value: path } })
    fireEvent.click(screen.getByRole('button', { name: 'Open project' }))
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/projects/proj123456/chat'))
    const request = calls.find((call) => call.url.endsWith('/projects') && call.method === 'POST')
    expect(JSON.parse(request?.body ?? '{}')).toEqual({ path })
  })

  it('shows module files and lets a selected module navigate to its dependencies', async () => {
    const map = {
      project_id: project.id,
      stats: { files: 2, modules: 2, edges: 1 },
      file_edges: 1,
      edges: [{ from: 'web', to: 'app', count: 1, examples: [{ file: 'web/client.ts', line: 1, imports: 'app/auth.py' }] }],
      modules: [
        { id: 'app', path: 'app', kind: 'package', files: [{ path: 'app/auth.py', language: 'python', kind: 'code', lines: 12, symbols: 2 }],
          file_count: 1, symbols: [], languages: { python: 1 }, lines: 12, imports: [], imported_by: ['web'], external: [] },
        { id: 'web', path: 'web', kind: 'folder', files: [{ path: 'web/client.ts', language: 'typescript', kind: 'code', lines: 9, symbols: 1 }],
          file_count: 1, symbols: [], languages: { typescript: 1 }, lines: 9, imports: ['app'], imported_by: [], external: ['react'] },
      ],
    }
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input)
      if (url.endsWith('/projects/proj123456/map')) return new Response(JSON.stringify(map))
      if (url.endsWith('/projects/proj123456')) return new Response(JSON.stringify(project))
      return new Response('{}')
    })
    const view = renderRoutes('/projects/proj123456')
    await screen.findByText('app/auth.py')
    fireEvent.click(screen.getByRole('button', { name: 'web/1 files' }))
    expect(within(view.container).getByText('web/client.ts')).toBeInTheDocument()
    fireEvent.click(within(view.container).getByRole('button', { name: 'app/' }))
    expect(within(view.container).getByText('app/auth.py')).toBeInTheDocument()
  })

  it('streams project answers, carries the conversation into follow-ups, and opens cited lines', async () => {
    const calls: { url: string; method: string; body?: string }[] = []
    const messages: { id: string; role: string; content: string; meta: unknown; created_at: string }[] = []
    let messageId = 0
    const encode = new TextEncoder()
    const event = (name: string, data: unknown) => encode.encode(`event: ${name}\ndata: ${JSON.stringify(data)}\n\n`)
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input, init) => {
      const url = String(input)
      const method = init?.method ?? 'GET'
      calls.push({ url, method, body: init?.body as string | undefined })
      if (url.endsWith('/projects/proj123456')) return new Response(JSON.stringify(project))
      if (url.includes('/projects/proj123456/conversations/c1')) {
        return new Response(JSON.stringify({ id: 'c1', title: 'How does login work?', project_id: project.id,
          created_at: '', updated_at: '', messages }))
      }
      if (url.includes('/projects/proj123456/conversations')) {
        return new Response(JSON.stringify([{ id: 'c1', title: 'How does login work?', created_at: '', updated_at: '', message_count: messages.length }]))
      }
      if (url.includes('/projects/proj123456/file?')) {
        return new Response(JSON.stringify({ project_id: project.id, path: 'app/auth.py', language: 'python',
          start_line: 21, end_line: 22, total_lines: 40, content: 'def login():\n    return True' }))
      }
      if (url.endsWith('/projects/proj123456/chat/stream')) {
        const body = JSON.parse(init?.body as string) as { question: string; conversation_id: string | null }
        const cid = body.conversation_id ?? 'c1'
        const user = { id: `m${++messageId}`, role: 'user', content: body.question, meta: null, created_at: '' }
        messages.push(user)
        const answerText = body.question === 'continue' ? 'It validates the password hash [code:1].' : '`login()` checks the password [code:1].'
        const answer = { conversation_id: cid, message_id: `m${++messageId}`, question: body.question, answer: answerText,
          mode: body.question === 'continue' ? 'followup' : 'question', intent: 'explain', citations: ['code:1'], invalid_citations: [],
          code_evidence: [{ n: 1, source_path: 'app/auth.py', start_line: 21, end_line: 22, repository: 'Shop' }],
          notices: [], model_id: 'qwen2.5-coder:7b', latency_ms: 10 }
        messages.push({ id: answer.message_id, role: 'assistant', content: answerText, meta: answer, created_at: '' })
        const stream = new ReadableStream<Uint8Array>({
          start(controller) {
            controller.enqueue(event('conversation', { conversation_id: cid, project_id: project.id, mode: answer.mode, followup_of: null }))
            controller.enqueue(event('context', { retrieval_mode: 'project', code_evidence: answer.code_evidence, stage_ms: {} }))
            controller.enqueue(event('delta', answerText))
            controller.enqueue(event('checking', {}))
            controller.enqueue(event('answer', answer))
            controller.close()
          },
        })
        return new Response(stream, { status: 200, headers: { 'Content-Type': 'text/event-stream' } })
      }
      return new Response('{}')
    })

    const view = renderRoutes('/projects/proj123456/chat')
    fireEvent.change(await screen.findByLabelText('Project question'), { target: { value: 'How does login work?' } })
    fireEvent.keyDown(screen.getByLabelText('Project question'), { key: 'Enter' })
    await screen.findByRole('button', { name: 'code 1' })
    await waitFor(() => expect(screen.getByTestId('location')).toHaveTextContent('/projects/proj123456/chat/c1'))
    fireEvent.click(screen.getByRole('button', { name: 'code 1' }))
    await screen.findByText('def login():')
    expect(view.container.textContent).toContain('21')

    fireEvent.change(screen.getByLabelText('Project question'), { target: { value: 'continue' } })
    fireEvent.keyDown(screen.getByLabelText('Project question'), { key: 'Enter' })
    await screen.findByText(/validates the password hash/)
    const chatCalls = calls.filter((call) => call.url.endsWith('/projects/proj123456/chat/stream'))
    expect(chatCalls).toHaveLength(2)
    expect(JSON.parse(chatCalls[1].body ?? '{}')).toMatchObject({ question: 'continue', conversation_id: 'c1' })
  })
})
