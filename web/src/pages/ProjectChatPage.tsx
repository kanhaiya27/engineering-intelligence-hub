import { useEffect, useLayoutEffect, useRef, useState, type FormEvent, type KeyboardEvent } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { Link, useNavigate, useParams } from 'react-router-dom'
import { api, streamProjectChat } from '../api/client'
import type { ProjectChatAnswer, ProjectConversation, ProjectFile, ProjectMessage } from '../api/types'
import { AnswerMarkdown, CopyButton, type CiteStatus } from '../components/ChatMarkdown'
import { Empty, ErrorBox, Loading } from '../components/common'
import { classifyError, relativeTime, secs, stageStates, type ChatErr, type StreamProgress } from '../components/chatUtils'

interface Timing {
  startedAt: number
  firstTextAt?: number
  endedAt?: number
}

interface Turn {
  id: string
  role: 'user' | 'assistant'
  content: string
  meta?: Partial<ProjectChatAnswer> & { error?: string }
  pending?: boolean
  stopped?: boolean
  question?: string
  progress?: StreamProgress
  timing?: Timing
  error?: ChatErr
}

interface SnippetSelection {
  turnId: string
  citation: string
}

let turnSequence = 0

function TurnProgress({ turn, now }: { turn: Turn; now: number }) {
  const states = stageStates(turn.progress ?? {}, !!turn.pending)
  const elapsed = turn.timing ? Math.max(0, now - turn.timing.startedAt) : 0
  return (
    <div className="progress">
      <ol className="stages" aria-label="Project chat progress">
        {['Understanding question', 'Finding project code', 'Reading code evidence', 'Writing answer', 'Checking citations'].map((label, index) => (
          <li key={label} data-state={states[index]}>
            <span className="tick" aria-hidden="true">{states[index] === 'done' ? '✓' : states[index] === 'skipped' ? '–' : states[index] === 'active' ? '' : '○'}</span>
            {label}{states[index] === 'skipped' ? <span className="fine"> (skipped)</span> : null}
          </li>
        ))}
      </ol>
      <span className="elapsed">{Math.floor(elapsed / 1000)} s</span>
    </div>
  )
}

function toTurns(messages: ProjectMessage[]): Turn[] {
  return messages.map((message) => ({
    id: message.id,
    role: message.role,
    content: message.content,
    meta: message.meta ?? undefined,
    error: message.meta?.error ? classifyError(message.meta.error, true) : undefined,
  }))
}

export default function ProjectChatPage() {
  const { projectId = '', conversationId } = useParams()
  const navigate = useNavigate()
  const queryClient = useQueryClient()
  const basePath = `/projects/${encodeURIComponent(projectId)}/chat`
  const [turns, setTurns] = useState<Turn[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const [historyOpen, setHistoryOpen] = useState(false)
  const [historySearch, setHistorySearch] = useState('')
  const [actionError, setActionError] = useState<unknown>(null)
  const [snippetSelection, setSnippetSelection] = useState<SnippetSelection | null>(null)
  const abort = useRef<AbortController | null>(null)
  const busyRef = useRef(false)
  const shown = useRef<string | undefined>(conversationId)
  const created = useRef<string | null>(null)
  const timings = useRef(new Map<string, Timing>())
  const input = useRef<HTMLTextAreaElement>(null)

  const project = useQuery({
    queryKey: ['project', projectId],
    queryFn: () => api.project(projectId),
    refetchInterval: (query) => query.state.data?.indexing ? 1000 : false,
  })
  const history = useQuery({
    queryKey: ['project-conversations', projectId, historySearch],
    queryFn: () => api.projectConversations(projectId, historySearch || undefined),
  })
  const conversation = useQuery({
    queryKey: ['project-conversation', projectId, conversationId],
    queryFn: () => api.projectConversation(projectId, conversationId!),
    enabled: !!conversationId,
  })

  useEffect(() => {
    if (conversationId === shown.current) return
    shown.current = conversationId
    if (conversationId && conversationId === created.current) {
      created.current = null
      return
    }
    abort.current?.abort()
    abort.current = null
    busyRef.current = false
    setBusy(false)
    setTurns([])
    setSnippetSelection(null)
  }, [conversationId])

  useEffect(() => {
    if (!conversation.data || conversation.data.id !== conversationId || busyRef.current) return
    setTurns(toTurns(conversation.data.messages ?? []).map((turn) => ({
      ...turn,
      timing: timings.current.get(turn.id),
    })))
  }, [conversation.data, conversationId])

  useEffect(() => {
    if (!busy) return
    const timer = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(timer)
  }, [busy])

  useLayoutEffect(() => {
    const el = input.current
    if (!el) return
    el.style.height = 'auto'
    if (el.scrollHeight) el.style.height = `${el.scrollHeight + 2}px`
  }, [question])

  const selectedTurn = snippetSelection ? turns.find((turn) => turn.id === snippetSelection.turnId) : undefined
  const evidenceNumber = snippetSelection ? Number(snippetSelection.citation) : NaN
  const selectedEvidence = selectedTurn?.meta?.code_evidence?.find((item) => item.n === evidenceNumber)
  const snippetQuery = useQuery<ProjectFile>({
    queryKey: ['project-file', projectId, selectedEvidence?.source_path, selectedEvidence?.start_line, selectedEvidence?.end_line],
    queryFn: () => api.projectFile(projectId, selectedEvidence!.source_path!, selectedEvidence!.start_line!, selectedEvidence!.end_line!),
    enabled: !!selectedEvidence?.source_path && selectedEvidence.start_line !== null && selectedEvidence.end_line !== null,
  })

  async function send(text: string, force = false) {
    if (!text.trim() || busyRef.current || !projectId) return
    busyRef.current = true
    setBusy(true)
    setActionError(null)
    const startedAt = Date.now()
    setNow(startedAt)
    const pendingId = `project-pending-${++turnSequence}`
    setTurns((existing) => [...existing,
      { id: `user-${pendingId}`, role: 'user', content: text },
      { id: pendingId, role: 'assistant', content: '', pending: true, question: text, timing: { startedAt },
        progress: { useCode: true } },
    ])
    setSnippetSelection(null)
    let liveId = pendingId
    const update = (fn: (turn: Turn) => Turn) => {
      const currentId = liveId
      setTurns((existing) => existing.map((turn) => turn.id === currentId ? fn(turn) : turn))
    }
    const controller = new AbortController()
    abort.current = controller
    let cid: string | null = conversationId ?? null
    let answered = false
    let failed = false
    let firstTextAt: number | undefined
    try {
      await streamProjectChat(projectId, { question: text, conversation_id: conversationId ?? null, ...(force ? { force: true } : {}) },
        (event) => {
          if (event.event === 'conversation') {
            cid = event.data.conversation_id
            update((turn) => ({ ...turn, progress: { ...turn.progress, conversation: true, mode: event.data.mode } }))
            if (!conversationId && abort.current === controller) {
              created.current = cid
              const at = new Date().toISOString()
              queryClient.setQueryData<ProjectConversation[]>(['project-conversations', projectId, historySearch], (old) => [
                { id: cid!, title: text.slice(0, 80), project_id: projectId, created_at: at, updated_at: at, message_count: 1 },
                ...(old ?? []).filter((item) => item.id !== cid),
              ])
              navigate(`${basePath}/${encodeURIComponent(cid)}`, { replace: true })
              void queryClient.invalidateQueries({ queryKey: ['project-conversations', projectId] })
            }
          } else if (event.event === 'context') {
            update((turn) => ({ ...turn, progress: { ...turn.progress, context: true } }))
          } else if (event.event === 'checking') {
            update((turn) => ({ ...turn, progress: { ...turn.progress, checking: true } }))
          } else if (event.event === 'delta') {
            firstTextAt ??= Date.now()
            const first = firstTextAt
            update((turn) => ({ ...turn, content: turn.content + event.data,
              timing: { ...turn.timing!, firstTextAt: turn.timing?.firstTextAt ?? first } }))
          } else if (event.event === 'answer') {
            answered = true
            const timing: Timing = { startedAt, firstTextAt, endedAt: Date.now() }
            if (event.data.message_id) timings.current.set(event.data.message_id, timing)
            update((turn) => ({ ...turn, id: event.data.message_id ?? turn.id, content: event.data.answer,
              meta: event.data, pending: false, timing, progress: { ...turn.progress, answered: true, mode: event.data.mode } }))
            if (event.data.message_id) liveId = event.data.message_id
          } else if (event.event === 'error') {
            failed = true
            update((turn) => ({ ...turn, pending: false, meta: { error: event.data.message },
              error: classifyError(event.data.message, true) }))
          }
        }, controller.signal)
      if (!answered && !failed && !controller.signal.aborted) {
        update((turn) => ({ ...turn, pending: false, error: classifyError('The connection closed before the answer was complete.', true) }))
      }
    } catch (error) {
      if (controller.signal.aborted) update((turn) => ({ ...turn, pending: false, stopped: true }))
      else update((turn) => ({ ...turn, pending: false, error: classifyError(error) }))
    } finally {
      update((turn) => turn.pending ? { ...turn, pending: false } : turn)
      if (abort.current === controller) {
        abort.current = null
        busyRef.current = false
        setBusy(false)
      }
      void queryClient.invalidateQueries({ queryKey: ['project-conversations', projectId] })
      if (answered && cid) void queryClient.invalidateQueries({ queryKey: ['project-conversation', projectId, cid] })
    }
  }

  function submit(e: FormEvent | KeyboardEvent) {
    e.preventDefault()
    const text = question.trim()
    if (!text || busyRef.current || project.data?.status !== 'ready') return
    setQuestion('')
    void send(text)
  }

  function citation(turn: Turn, ref: string) {
    const number = Number(ref)
    if (!Number.isInteger(number)) return
    const match = turn.meta?.code_evidence?.find((item) => item.n === number)
    if (match?.source_path && match.start_line !== null && match.end_line !== null) {
      setSnippetSelection({ turnId: turn.id, citation: ref })
    }
  }

  function citeStatus(turn: Turn): (kind: 'code' | 'okf', ref: string) => CiteStatus {
    return (kind, ref) => {
      if (kind !== 'code' || !turn.meta?.citations) return 'unchecked'
      return turn.meta.invalid_citations?.includes(`${kind}:${ref}`) ? 'invalid' : 'valid'
    }
  }

  async function rename(item: ProjectConversation) {
    const title = window.prompt('Rename this conversation', item.title)?.trim()
    if (!title || title === item.title) return
    try {
      setActionError(null)
      await api.renameProjectConversation(projectId, item.id, title)
      await queryClient.invalidateQueries({ queryKey: ['project-conversations', projectId] })
    } catch (error) {
      setActionError(error)
    }
  }

  async function removeConversation(item: ProjectConversation) {
    if (!window.confirm(`Delete the conversation "${item.title}"? This cannot be undone.`)) return
    try {
      setActionError(null)
      await api.deleteProjectConversation(projectId, item.id)
      await queryClient.invalidateQueries({ queryKey: ['project-conversations', projectId] })
      queryClient.removeQueries({ queryKey: ['project-conversation', projectId, item.id] })
      if (item.id === conversationId) navigate(basePath)
    } catch (error) {
      setActionError(error)
    }
  }

  const title = conversation.data?.title ?? turns.find((turn) => turn.role === 'user')?.content ?? 'New project chat'
  const noConversation = !conversationId && turns.length === 0

  if (project.isLoading) return <Loading what="Loading project" />
  if (project.isError) return <div className="page"><ErrorBox error={project.error} /></div>
  if (!project.data) return <Loading what="Loading project" />
  const projectRecord = project.data
  const projectReady = projectRecord.status === 'ready' && !projectRecord.indexing

  return (
    <div className={`project-chat-layout ${historyOpen ? 'history-open' : ''}`}>
      <aside className="project-chat-history" aria-label="Project chat history">
        <Link to="/projects" className="project-back-link">← All projects</Link>
        <button type="button" className="primary block" onClick={() => { setHistoryOpen(false); navigate(basePath) }}>New chat</button>
        <input type="search" className="history-search" value={historySearch} onChange={(e) => setHistorySearch(e.target.value)}
               placeholder="Search project chats" aria-label="Search project chats" />
        <h4>History · {projectRecord.name}</h4>
        {history.isError && <ErrorBox error={history.error} />}
        {history.data?.length === 0 && <Empty>No project conversations yet.</Empty>}
        <ul className="conv-list">
          {history.data?.map((item) => (
            <li key={item.id} className={item.id === conversationId ? 'active' : ''}>
              <Link to={`${basePath}/${encodeURIComponent(item.id)}`} onClick={() => setHistoryOpen(false)} title={item.title}>{item.title}</Link>
              <span className="conv-actions">
                <button type="button" className="ghost small" aria-label={`Rename ${item.title}`} onClick={() => void rename(item)}>✎</button>
                <button type="button" className="ghost small" aria-label={`Delete ${item.title}`} onClick={() => void removeConversation(item)}>🗑</button>
              </span>
              <span className="fine">{relativeTime(item.updated_at)}{item.message_count !== undefined ? ` · ${item.message_count} msgs` : ''}</span>
            </li>
          ))}
        </ul>
        {actionError !== null && <ErrorBox error={actionError} />}
      </aside>
      {historyOpen && <div className="backdrop project-history-backdrop" onClick={() => setHistoryOpen(false)} />}

      <section className="project-chat-main">
        <div className="chat-toolbar">
          <button type="button" className="ghost menu-button" aria-label="Open project history" onClick={() => setHistoryOpen(true)}>☰</button>
          <span className="chat-title" title={title}>{projectRecord.name} · {title}</span>
          <span className="spacer" />
          <Link className="button small" to={`/projects/${encodeURIComponent(projectId)}`}>Module map</Link>
        </div>

        {!projectReady && (
          <div className="project-chat-indexing" role="status">
            {projectRecord.indexing ? `Indexing project: ${String(projectRecord.progress?.phase ?? 'working')}` :
              projectRecord.error ? `Indexing failed: ${projectRecord.error}` : `Project status: ${projectRecord.status}`}
            {projectRecord.progress?.files_total ? ` · ${String(projectRecord.progress.files_done ?? 0)} / ${String(projectRecord.progress.files_total)} files` : ''}
          </div>
        )}
        {conversationId && conversation.isLoading && <div className="state">Loading conversation…</div>}
        {conversationId && conversation.isError && <div className="state error" role="alert">{conversation.error.message}</div>}

        <div className="messages">
          <div className="chat-column">
            {noConversation && (
              <div className="welcome">
                <h2>Ask about {projectRecord.name}</h2>
                <p className="lead">Answers use this project's indexed code and include clickable file:line citations.</p>
                <div className="starters">
                  {[
                    'How does the main flow work?',
                    'Where is this function called?',
                    'What would I need to change to add a feature?',
                  ].map((starter) => <button key={starter} type="button" className="starter" disabled={!projectReady}
                                             onClick={() => { setQuestion(starter); input.current?.focus() }}>{starter}</button>)}
                </div>
              </div>
            )}
            {turns.map((turn) => turn.role === 'user' ? (
              <div key={turn.id} className="msg user"><div className="msg-body">{turn.content}</div></div>
            ) : (
              <div key={turn.id} className={`msg assistant ${turn.pending ? 'streaming' : ''}`}>
                {turn.pending && <TurnProgress turn={turn} now={now} />}
                {turn.meta?.followup_of && <p className="fine">Follow-up of: {turn.meta.followup_of}</p>}
                {!turn.error && (turn.content || turn.pending) && (
                  <div className="msg-body">
                    <AnswerMarkdown text={turn.content} citeStatus={citeStatus(turn)} onCite={(kind, ref) => kind === 'code' && citation(turn, ref)} />
                    {turn.pending && !turn.content && <span className="typing-cursor" aria-hidden="true" />}
                  </div>
                )}
                {turn.meta?.insufficient_evidence && <div className="badge status-deprecated">Insufficient evidence</div>}
                {!turn.pending && turn.meta?.notices?.map((notice) => (
                  <p key={notice.kind} className={`answer-notice notice-${notice.kind}`} role="note">{notice.text}</p>
                ))}
                {!turn.pending && turn.meta?.mode === 'out_of_scope' && (turn.meta.question ?? turn.question) && (
                  <div className="row ask-anyway">
                    <button type="button" className="small" disabled={busy}
                            onClick={() => void send((turn.meta?.question ?? turn.question)!, true)}>Ask anyway</button>
                    <span className="fine">answer from project retrieval even though the scope check was low</span>
                  </div>
                )}
                {turn.error && <div className="error-box" role="alert">
                  <strong>{turn.error.title}</strong><p>{turn.error.detail ?? turn.error.fix}</p>
                  {turn.question && <button type="button" disabled={busy} onClick={() => void send(turn.question!)}>Retry</button>}
                </div>}
                {turn.stopped && <p className="stopped" role="status">Stopped · the server may still finish this answer.</p>}
                {!turn.pending && !turn.error && turn.content && (
                  <div className="msg-foot">
                    {turn.timing?.endedAt && <span className="fine timing">answered in {secs(turn.timing.endedAt - turn.timing.startedAt)}
                      {turn.timing.firstTextAt ? ` · first text after ${secs(turn.timing.firstTextAt - turn.timing.startedAt)}` : ''}</span>}
                    <span className="spacer" /><CopyButton text={turn.content} label="Copy answer" />
                  </div>
                )}
              </div>
            ))}
          </div>
        </div>

        {snippetSelection && (
          <section className="project-snippet" aria-label="Cited project code">
            <div className="row">
              <strong>{selectedEvidence?.source_path ?? 'Citation'}</strong>
              {selectedEvidence?.start_line && <span className="fine">lines {selectedEvidence.start_line}–{selectedEvidence.end_line}</span>}
              <span className="spacer" />
              <button type="button" className="ghost small" aria-label="Close snippet" onClick={() => setSnippetSelection(null)}>Close</button>
            </div>
            {!selectedEvidence && <p className="state error">This citation has no matching indexed code evidence.</p>}
            {snippetQuery.isLoading && <Loading what="Loading cited lines" />}
            {snippetQuery.isError && <ErrorBox error={snippetQuery.error} />}
            {snippetQuery.data && (
              <table className="numbered"><tbody>
                {snippetQuery.data.content.split('\n').map((line, index) => (
                  <tr key={snippetQuery.data.start_line + index}>
                    <td className="ln">{snippetQuery.data.start_line + index}</td><td className="src">{line}</td>
                  </tr>
                ))}
              </tbody></table>
            )}
          </section>
        )}

        <form className="ask" onSubmit={submit}>
          <div className="chat-column ask-inner">
            <textarea ref={input} value={question} onChange={(e) => setQuestion(e.target.value)} rows={1}
                      placeholder={projectReady ? 'Ask about this project (Enter sends, Shift+Enter for a new line)' : 'Chat is available after indexing finishes'}
                      aria-label="Project question" disabled={!projectReady}
                      onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) submit(e) }} />
            <div className="ask-bar">
              <span className="fine">{projectRecord.model ?? 'Local Ollama model'} · local project index</span>
              <span className="spacer" />
              {busy ? <button type="button" onClick={() => abort.current?.abort()}>Stop</button>
                : <button className="primary" type="submit" disabled={!question.trim() || !projectReady}>Ask</button>}
            </div>
          </div>
        </form>
      </section>
    </div>
  )
}
