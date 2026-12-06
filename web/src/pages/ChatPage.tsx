import { useEffect, useLayoutEffect, useRef, useState } from 'react'
import { useQuery, useQueryClient } from '@tanstack/react-query'
import { useNavigate, useParams } from 'react-router-dom'
import { api, streamChat } from '../api/client'
import type { Conversation, Message } from '../api/types'
import { AnswerMarkdown, CopyButton, type CiteStatus } from '../components/ChatMarkdown'
import { ChatHistory } from '../components/ChatHistory'
import { ChatTrace, type EvidenceRef, type TraceTurn } from '../components/ChatTrace'
import {
  classifyError, secs, STAGES, stageStates, STARTERS, usePersistedState, type ChatErr, type StreamProgress,
} from '../components/chatUtils'

interface Timing {
  startedAt: number
  firstTextAt?: number
  endedAt?: number
}

interface Turn extends TraceTurn {
  role: 'user' | 'assistant'
  content: string
  pending?: boolean
  stopped?: boolean
  question?: string // the question an assistant turn answers (Retry)
  progress?: StreamProgress
  timing?: Timing
  error?: ChatErr
}

let turnSeq = 0
const wideDefault = () => typeof window === 'undefined' || window.innerWidth >= 1400

function Progress({ t, now }: { t: Turn; now: number }) {
  const states = stageStates(t.progress ?? {}, !!t.pending)
  const elapsed = t.timing ? Math.max(0, now - t.timing.startedAt) : 0
  return (
    <div className="progress">
      <ol className="stages" aria-label="Progress">
        {STAGES.map((s, i) => (
          <li key={s} data-state={states[i]}>
            <span className="tick" aria-hidden="true">{states[i] === 'done' ? '✓' : states[i] === 'skipped' ? '–' : states[i] === 'active' ? '' : '○'}</span>
            {s}{states[i] === 'skipped' ? <span className="fine"> (skipped)</span> : null}
          </li>
        ))}
      </ol>
      <span className="elapsed" data-testid="elapsed" aria-label="Elapsed seconds">{Math.floor(elapsed / 1000)} s</span>
    </div>
  )
}

function ChatErrorBox({ err, onRetry }: { err: ChatErr; onRetry?: () => void }) {
  return (
    <div className={`error-box error-${err.kind}`} role="alert">
      <strong>{err.title}</strong>
      {err.fix && <p>{err.fix}</p>}
      {err.detail && err.detail !== err.title && <p className="fine">{err.detail}</p>}
      {onRetry && <button type="button" onClick={(e) => { e.stopPropagation(); onRetry() }}>Retry</button>}
    </div>
  )
}

export default function ChatPage() {
  const { conversationId } = useParams()
  const nav = useNavigate()
  const qc = useQueryClient()
  const [turns, setTurns] = useState<Turn[]>([])
  const [question, setQuestion] = useState('')
  const [busy, setBusy] = useState(false)
  const [now, setNow] = useState(() => Date.now())
  const [useCode, setUseCode] = usePersistedState('eih.chat.useCode', true)
  // null = not chosen here: the server's app default applies (configs/inference.yaml app.chat.propose_updates)
  const [propose, setPropose] = usePersistedState<boolean | null>('eih.chat.proposeUpdates', null)
  const [traceOpen, setTraceOpen] = usePersistedState('eih.chat.traceOpen', wideDefault)
  const [historyOpen, setHistoryOpen] = useState(false)
  const [advanced, setAdvanced] = useState(false)
  const [selected, setSelected] = useState<string | null>(null)
  const [evidence, setEvidence] = useState<(EvidenceRef & { turnId: string }) | null>(null)
  const [liveBundle, setLiveBundle] = useState<string | null>(null)
  const abort = useRef<AbortController | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const box = useRef<HTMLTextAreaElement>(null)
  const advRef = useRef<HTMLDivElement>(null)
  // Set synchronously: a second Enter before React re-renders must not send a second question.
  const busyRef = useRef(false)
  // The conversation `turns` belong to, and the one our own stream just created (/chat -> /chat/<id>).
  const shown = useRef<string | undefined>(conversationId)
  const created = useRef<string | null>(null)
  // Client timings of answers given in this tab, kept when the stored conversation replaces the live turns.
  const timings = useRef(new Map<string, Timing>())

  const conv = useQuery({
    queryKey: ['conversation', conversationId],
    queryFn: () => api.conversation(conversationId!),
    enabled: !!conversationId,
  })
  const bundles = useQuery({ queryKey: ['chat-bundles'], queryFn: api.bundles, staleTime: Infinity })
  const bundle = conv.data?.bundle ?? liveBundle ?? bundles.data?.find((b) => b.default)?.name ?? null

  // A real switch (History link, New chat) clears the view; the switch from /chat to the
  // id our stream created keeps the question and the answer being written.
  useEffect(() => {
    if (conversationId === shown.current) return
    shown.current = conversationId
    if (conversationId && conversationId === created.current) {
      created.current = null // adopted once; a later History click to it is a real switch
      return
    }
    abort.current?.abort() // leaving mid-answer stops reading it (the server still stores it)
    abort.current = null
    busyRef.current = false
    setBusy(false)
    setTurns([])
    setSelected(null)
    setEvidence(null)
    setLiveBundle(null)
  }, [conversationId])

  // Server copy replaces the local turns only when new server data arrives, never while an
  // answer is streaming and never because `busy` changed (a stale copy would hide the new turn).
  useEffect(() => {
    if (!conv.data || conv.data.id !== conversationId || busyRef.current) return
    setTurns((conv.data.messages ?? []).map((m: Message): Turn => ({
      id: m.id, role: m.role, content: m.content, meta: m.meta ?? undefined, timing: timings.current.get(m.id),
      error: m.meta?.error ? classifyError(m.meta.error, true) : undefined,
    })))
  }, [conv.data, conversationId])
  useEffect(() => { end.current?.scrollIntoView?.({ behavior: 'smooth', block: 'end' }) }, [turns])
  useEffect(() => {
    if (!busy) return
    const t = setInterval(() => setNow(Date.now()), 250)
    return () => clearInterval(t)
  }, [busy])
  // The box grows with its text up to 6 lines (CSS max-height), then scrolls.
  useLayoutEffect(() => {
    const el = box.current
    if (!el) return
    el.style.height = 'auto'
    if (el.scrollHeight) el.style.height = `${el.scrollHeight + 2}px`
  }, [question])
  useEffect(() => {
    if (!advanced) return
    const close = (e: MouseEvent | KeyboardEvent) => {
      if (e instanceof KeyboardEvent ? e.key === 'Escape' : !advRef.current?.contains(e.target as Node)) setAdvanced(false)
    }
    document.addEventListener('mousedown', close)
    document.addEventListener('keydown', close)
    return () => { document.removeEventListener('mousedown', close); document.removeEventListener('keydown', close) }
  }, [advanced])

  async function send(q: string, force = false) {
    if (!q || busyRef.current) return
    busyRef.current = true
    setBusy(true)
    const startedAt = Date.now()
    setNow(startedAt)
    const aid = `pending-${++turnSeq}`
    setTurns((t) => [...t, { id: `u-${aid}`, role: 'user', content: q },
      { id: aid, role: 'assistant', content: '', pending: true, question: q, timing: { startedAt }, progress: { useCode } }])
    setSelected(aid) // the trace follows the answer being written
    setEvidence(null)
    let liveId = aid
    const update = (fn: (t: Turn) => Turn) => {
      const id = liveId // read now: the updater runs later, after `answer` may have renamed the turn
      setTurns((ts) => ts.map((t) => (t.id === id ? fn(t) : t)))
    }
    const ctrl = new AbortController()
    abort.current = ctrl
    let cid: string | null = conversationId ?? null
    let answered = false
    let failed = false
    let firstText: number | undefined
    try {
      await streamChat(
        { question: q, conversation_id: conversationId ?? null, use_code: useCode, ...(force ? { force: true } : {}),
          ...(propose === null ? {} : { propose_updates: propose }) },
        (ev) => {
          if (ev.event === 'conversation') {
            cid = ev.data.conversation_id
            setLiveBundle(ev.data.bundle)
            update((t) => ({ ...t, followupOf: ev.data.followup_of ?? null, progress: { ...t.progress, conversation: true, mode: ev.data.mode } }))
            if (!conversationId && abort.current === ctrl) {
              // New conversation: show it in History now and move to its URL without clearing the view.
              created.current = cid
              void qc.cancelQueries({ queryKey: ['conversations'] }) // an older list must not overwrite the new entry
              const at = new Date().toISOString()
              qc.setQueryData<Conversation[]>(['conversations', ''], (old) => [
                { id: cid!, title: q.slice(0, 80), bundle: ev.data.bundle, created_at: at, updated_at: at, message_count: 1 },
                ...(old ?? []).filter((c) => c.id !== cid),
              ])
              nav(`/chat/${cid}`, { replace: true })
              qc.invalidateQueries({ queryKey: ['conversations'] })
            }
          } else if (ev.event === 'navigation') update((t) => ({ ...t, navigation: ev.data, progress: { ...t.progress, navigation: true } }))
          else if (ev.event === 'context') update((t) => ({ ...t, context: ev.data, progress: { ...t.progress, context: true } }))
          else if (ev.event === 'checking') update((t) => ({ ...t, progress: { ...t.progress, checking: true } }))
          else if (ev.event === 'proposals') {
            // Sent after the answer: attach to it (its id is the answer's message_id by now).
            update((t) => ({ ...t, meta: { ...t.meta, proposals: ev.data.proposals, rejected_proposals: ev.data.rejected_proposals,
                                           proposals_pending: false, ...(ev.data.error ? { proposals_error: ev.data.error } : {}) } }))
            qc.invalidateQueries({ queryKey: ['proposals'] })
          }
          else if (ev.event === 'delta') {
            firstText ??= Date.now()
            const at = firstText
            update((t) => ({ ...t, content: t.content + ev.data, timing: { ...t.timing!, firstTextAt: t.timing?.firstTextAt ?? at } }))
          } else if (ev.event === 'answer') {
            answered = true
            const timing: Timing = { startedAt, firstTextAt: firstText, endedAt: Date.now() }
            const mid = ev.data.message_id
            if (mid) timings.current.set(mid, timing)
            update((t) => ({ ...t, id: mid || t.id, content: ev.data.answer, meta: ev.data, pending: false, timing,
                             progress: { ...t.progress, answered: true, mode: ev.data.mode ?? t.progress?.mode } }))
            if (mid) { liveId = mid; setSelected(mid) }
          } else if (ev.event === 'error') {
            failed = true
            update((t) => ({ ...t, pending: false, meta: { error: ev.data.message }, error: classifyError(ev.data.message, true) }))
          }
        },
        ctrl.signal,
      )
      if (!answered && !failed && !ctrl.signal.aborted) {
        update((t) => ({ ...t, pending: false, error: classifyError('The connection closed before the answer was complete.', true) }))
      }
    } catch (err) {
      if (ctrl.signal.aborted) update((t) => ({ ...t, pending: false, stopped: true }))
      else update((t) => ({ ...t, pending: false, error: classifyError(err) }))
    } finally {
      update((t) => (t.pending ? { ...t, pending: false } : t))
      if (abort.current === ctrl) { // not already replaced by a conversation switch
        abort.current = null
        busyRef.current = false
        setBusy(false)
      }
      qc.invalidateQueries({ queryKey: ['conversations'] })
      qc.invalidateQueries({ queryKey: ['proposals'] })
      // After an answer, load the stored conversation (same order: question, answer, ...).
      if (answered && cid) qc.invalidateQueries({ queryKey: ['conversation', cid] })
    }
  }

  function ask(e: React.FormEvent | React.KeyboardEvent) {
    e.preventDefault()
    const q = question.trim()
    if (!q || busyRef.current) return
    setQuestion('')
    void send(q)
  }

  function retry(t: Turn) {
    if (!t.question || busyRef.current) return
    setTurns((ts) => {
      const i = ts.findIndex((x) => x.id === t.id)
      return i > 0 && ts[i - 1].role === 'user' ? [...ts.slice(0, i - 1), ...ts.slice(i + 1)] : ts.filter((x) => x.id !== t.id)
    })
    void send(t.question)
  }

  function cite(t: Turn, kind: 'code' | 'okf', ref: string) {
    setSelected(t.id)
    setEvidence({ turnId: t.id, kind, ref })
    setTraceOpen(true)
  }

  const citeStatus = (t: Turn) => (kind: 'code' | 'okf', ref: string): CiteStatus => {
    if (!t.meta?.citations) return 'unchecked'
    return t.meta.invalid_citations?.includes(`${kind}:${ref}`) ? 'invalid' : 'valid'
  }

  const detail = turns.find((t) => t.id === selected) ?? [...turns].reverse().find((t) => t.role === 'assistant' && t.meta)
  const title = conv.data?.title ?? (turns.length ? turns[0].content.slice(0, 80) : 'New chat')
  const empty = turns.length === 0 && (!conversationId || conv.isSuccess)

  return (
    <div className={`chat-layout ${traceOpen ? 'trace-open' : ''} ${historyOpen ? 'history-open' : ''}`}>
      <aside className="sidebar history" aria-label="History">
        <ChatHistory activeId={conversationId}
                     onNew={() => { setHistoryOpen(false); nav('/chat') }}
                     onPick={() => setHistoryOpen(false)}
                     onDeletedActive={() => nav('/chat')} />
      </aside>
      {historyOpen && <div className="backdrop history-backdrop" onClick={() => setHistoryOpen(false)} />}

      <section className="chat-main">
        <div className="chat-toolbar">
          <button type="button" className="ghost menu-button" aria-label="Open history" onClick={() => setHistoryOpen(true)}>☰</button>
          <span className="chat-title" title={title}>{title}</span>
          <span className="spacer" />
          {!traceOpen && (
            <button type="button" className="ghost trace-toggle" aria-label="Open trace" title="Open trace" onClick={() => setTraceOpen(true)}>
              <span aria-hidden="true">▤</span> Trace
            </button>
          )}
        </div>

        <div className="messages">
          <div className="chat-column">
            {empty && (
              <div className="welcome">
                <h2>Ask an engineering question</h2>
                <p className="lead">Answers come from the knowledge bundle and the indexed repositories (Flask, FastAPI,
                  Requests, pytest, Pylint, Sphinx), with citations you can click to check.</p>
                <div className="starters">
                  {STARTERS.map((s) => <button key={s} type="button" className="starter" onClick={() => void send(s)}>{s}</button>)}
                </div>
              </div>
            )}
            {conversationId && conv.isLoading && <div className="state">Loading chat…</div>}
            {conversationId && conv.isError && turns.length === 0 && <ChatErrorBox err={classifyError(conv.error)} />}
            {turns.map((t) => t.role === 'user' ? (
              <div key={t.id} className="msg user"><div className="msg-body">{t.content}</div></div>
            ) : (
              <div key={t.id} className={`msg assistant ${t.id === detail?.id ? 'selected' : ''} ${t.pending ? 'streaming' : ''}`}
                   onClick={() => setSelected(t.id)}>
                {t.pending && <Progress t={t} now={now} />}
                {!t.error && (t.content || t.pending) && (
                  <div className="msg-body">
                    <AnswerMarkdown text={t.content} citeStatus={citeStatus(t)} onCite={(k, r) => cite(t, k, r)} />
                    {t.pending && !t.content && <span className="typing-cursor" aria-hidden="true" />}
                  </div>
                )}
                {t.meta?.insufficient_evidence && <div className="badge status-deprecated">Insufficient evidence</div>}
                {!t.pending && t.meta?.notices?.map((n) => (
                  <p key={n.kind} className={`answer-notice notice-${n.kind}`} role="note">{n.text}</p>
                ))}
                {!t.pending && t.meta?.mode === 'out_of_scope' && (t.meta.question ?? t.question) && (
                  <div className="row ask-anyway">
                    <button type="button" className="small" disabled={busy}
                            onClick={(e) => { e.stopPropagation(); void send((t.meta?.question ?? t.question)!, true) }}>
                      Ask anyway
                    </button>
                    <span className="fine">answers from the model even though nothing relevant was found</span>
                  </div>
                )}
                {t.error && <ChatErrorBox err={t.error} onRetry={t.question && !busy ? () => retry(t) : undefined} />}
                {t.stopped && (
                  <div className="stopped" role="status">Stopped <span className="fine">· the server may still finish this answer; it appears after a reload.</span></div>
                )}
                {!t.pending && !t.error && !t.stopped && t.content && (
                  <div className="msg-foot">
                    {t.timing?.endedAt && (
                      <span className="fine timing">
                        answered in {secs(t.timing.endedAt - t.timing.startedAt)}
                        {t.timing.firstTextAt ? ` · first text after ${secs(t.timing.firstTextAt - t.timing.startedAt)}` : ''}
                      </span>
                    )}
                    <span className="spacer" />
                    <CopyButton text={t.content} label="Copy answer" />
                  </div>
                )}
              </div>
            ))}
            <div ref={end} />
          </div>
        </div>

        <form className="ask" onSubmit={ask}>
          <div className="chat-column ask-inner">
            <textarea ref={box} value={question} onChange={(e) => setQuestion(e.target.value)} rows={1}
                      placeholder="Ask a question (Enter sends, Shift+Enter for a new line)" aria-label="Question"
                      onKeyDown={(e) => { if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) ask(e) }} />
            <div className="ask-bar">
              <div className="advanced" ref={advRef}>
                <button type="button" className="ghost small" aria-expanded={advanced} aria-haspopup="true" onClick={() => setAdvanced(!advanced)}>
                  Advanced
                </button>
                {advanced && (
                  <div className="popover" role="dialog" aria-label="Advanced options">
                    <label><input type="checkbox" checked={useCode} onChange={(e) => setUseCode(e.target.checked)} /> code evidence</label>
                    <label><input type="checkbox" checked={propose === true} onChange={(e) => setPropose(e.target.checked)} /> allow knowledge proposals</label>
                    <p className="fine">{propose === null ? 'Proposals: server default (off unless configured).' : 'Proposals come after the answer, never before it.'}</p>
                  </div>
                )}
              </div>
              <span className="spacer" />
              {busy ? <button type="button" onClick={() => abort.current?.abort()}>Stop</button>
                    : <button className="primary" type="submit" disabled={!question.trim()}>Ask</button>}
            </div>
          </div>
        </form>
      </section>

      <aside className="trace" aria-label="Trace" hidden={!traceOpen}>
        <div className="row trace-head">
          <h3>Trace</h3>
          <span className="spacer" />
          <button type="button" className="trace-close" aria-label="Close trace" title="Close trace" onClick={() => setTraceOpen(false)}>✕</button>
        </div>
        <ChatTrace turn={detail} bundle={bundle}
                   evidence={evidence && evidence.turnId === detail?.id ? evidence : null}
                   onEvidence={(e) => setEvidence(e && detail ? { ...e, turnId: detail.id } : null)} />
      </aside>
      {traceOpen && <div className="backdrop trace-backdrop" onClick={() => setTraceOpen(false)} />}
    </div>
  )
}
