import { useCallback, useState } from 'react'
import { ApiError } from '../api/client'

// ------------------------------------------------------------------ persisted UI settings

function readStored<T>(key: string, fallback: T): T {
  try {
    const raw = localStorage.getItem(key)
    return raw === null ? fallback : (JSON.parse(raw) as T)
  } catch {
    return fallback
  }
}

/** useState that is remembered in localStorage (UI preferences only, never data). */
export function usePersistedState<T>(key: string, initial: T | (() => T)) {
  const [value, setValue] = useState<T>(() => readStored(key, typeof initial === 'function' ? (initial as () => T)() : initial))
  const set = useCallback((v: T) => {
    setValue(v)
    try {
      localStorage.setItem(key, JSON.stringify(v))
    } catch {
      /* private mode */
    }
  }, [key])
  return [value, set] as const
}

// ------------------------------------------------------------------ progress stages

export const STAGES = ['Understanding question', 'Searching knowledge', 'Reading code evidence', 'Writing answer', 'Checking citations'] as const
export type StageState = 'done' | 'active' | 'todo' | 'skipped'

/** Which SSE events a turn has seen so far (client side, from /chat/stream). */
export interface StreamProgress {
  conversation?: boolean // `conversation`
  navigation?: boolean // `navigation`
  context?: boolean // `context`
  checking?: boolean // `checking` (model output complete, citation check running)
  answered?: boolean // `answer`
  mode?: string // smalltalk | followup | question | out_of_scope
  useCode?: boolean
}

/** Stage ticks driven only by the events the server sent: conversation -> navigation -> context -> delta ->
 *  checking -> answer. `checking` starts "Checking citations" when the text is complete; `answer` ticks it. */
export function stageStates(p: StreamProgress, pending: boolean): StageState[] {
  if (p.mode === 'smalltalk' || p.mode === 'out_of_scope') return ['done', 'skipped', 'skipped', p.answered ? 'done' : pending ? 'active' : 'todo', 'skipped']
  const reached = p.answered ? 5 : p.checking ? 4 : p.context ? 3 : p.navigation ? 2 : p.conversation ? 1 : 0
  return STAGES.map((_, i): StageState => {
    if (i === 2 && p.useCode === false && (reached > 2 || !pending)) return 'skipped'
    if (i < reached) return 'done'
    if (i === reached && pending) return 'active'
    return 'todo'
  })
}

export const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`

// ------------------------------------------------------------------ errors

export interface ChatErr {
  kind: 'service' | 'unreachable' | 'stream' | 'other'
  title: string
  fix?: string
  detail?: string
}

const FIX: Record<string, string> = {
  ollama: 'Start Ollama (open the Ollama app, or run "ollama serve" in a window), then press Retry.',
  qdrant: 'Run "docker compose up -d" in the project folder, then press Retry.',
  neo4j: 'Run "docker compose up -d" in the project folder, then press Retry.',
}

/** Turn whatever went wrong into a box a person can act on. */
export function classifyError(err: unknown, fromStream = false): ChatErr {
  const msg = err instanceof Error ? err.message : String(err)
  if (fromStream) return { kind: 'stream', title: 'The answer stopped with an error', detail: msg }
  if (err instanceof TypeError || (err instanceof ApiError && err.unreachable)) {
    return { kind: 'unreachable', title: 'API not reachable on port 8000, is the API window running?',
             fix: 'Start it from the project folder: uvicorn apps.api.main:app --port 8000', detail: msg }
  }
  if (err instanceof ApiError && err.status === 503) {
    const m = msg.match(/^(\w+) unavailable: ?(.*)$/s)
    const service = m?.[1] ?? 'A required service'
    const key = service.toLowerCase()
    if (key === 'model') {
      const model = msg.match(/'([^']+)'/)?.[1]
      return { kind: 'service', title: 'The answer model is not installed in Ollama',
               fix: model ? `Run "ollama pull ${model}", then press Retry.` : 'Pull the model with "ollama pull <model>", then press Retry.', detail: msg }
    }
    return { kind: 'service', title: `${service} is not running`, fix: FIX[key] ?? 'Start the service, then press Retry.', detail: msg }
  }
  if (err instanceof ApiError) return { kind: 'other', title: `Request failed (${err.status})`, detail: msg }
  return { kind: 'other', title: 'Something went wrong', detail: msg }
}

// ------------------------------------------------------------------ citations

/** The server's own pattern (knowledge/okf/agent.py _CITE_RX): [okf:<id>] or [code:<n>]. */
const CITE_RX = /\[(okf|code):([^\]\s]+)\]/g

/** Turn citations into `#cite=` links the answer renderer shows as chips; code spans and fences are left alone. */
export function linkCitations(text: string): string {
  return text
    .split(/(```[\s\S]*?(?:```|$)|`[^`\n]*`)/)
    .map((part, i) => (i % 2 ? part : part.replace(CITE_RX, (_m, kind: string, ref: string) => `[${kind}:${ref}](#cite=${encodeURIComponent(`${kind}:${ref}`)})`)))
    .join('')
}

export function parseCiteHref(href: string | undefined): { kind: 'code' | 'okf'; ref: string } | null {
  if (!href?.startsWith('#cite=')) return null
  const token = decodeURIComponent(href.slice(6))
  const i = token.indexOf(':')
  const kind = token.slice(0, i)
  return kind === 'code' || kind === 'okf' ? { kind, ref: token.slice(i + 1) } : null
}

// ------------------------------------------------------------------ formatting

/** "src/flask/…/app.py": keep both ends of a long path; the full path goes in a tooltip. */
export function middleEllipsis(s: string, max = 42): string {
  if (s.length <= max) return s
  const keep = max - 1
  const head = Math.ceil(keep * 0.4)
  return `${s.slice(0, head)}…${s.slice(s.length - (keep - head))}`
}

export function relativeTime(iso: string, now = Date.now()): string {
  const t = Date.parse(iso)
  if (Number.isNaN(t)) return ''
  const s = Math.max(0, (now - t) / 1000)
  if (s < 45) return 'just now'
  if (s < 3600) return `${Math.max(1, Math.round(s / 60))} min ago`
  if (s < 86400) return `${Math.round(s / 3600)} h ago`
  if (s < 7 * 86400) return `${Math.round(s / 86400)} d ago`
  return new Date(t).toLocaleDateString()
}

export async function copyText(text: string): Promise<boolean> {
  try {
    await navigator.clipboard.writeText(text)
    return true
  } catch {
    return false
  }
}

const LANG: Record<string, string> = {
  '.py': 'python', '.rst': 'rst', '.md': 'markdown', '.toml': 'toml', '.cfg': 'ini', '.ini': 'ini', '.txt': 'text',
  '.yaml': 'yaml', '.yml': 'yaml', '.json': 'json', '.js': 'javascript', '.ts': 'typescript', '.html': 'html', '.css': 'css',
}
export const languageOf = (ext?: string | null) => (ext ? LANG[ext.toLowerCase()] ?? ext.replace(/^\./, '') : 'text')

export const knowledgeHref = (id: string, bundle?: string | null) =>
  `/knowledge?${bundle ? `bundle=${encodeURIComponent(bundle)}&` : ''}concept=${encodeURIComponent(id)}`

export const STARTERS = [
  'How does Flask dispatch a request to a view function?',
  'How do I configure retries and timeouts in Requests?',
  'How do pytest fixtures work, and how do I share one across test files?',
  'How does FastAPI validate a request body?',
  'How do I document a module with Sphinx autodoc?',
  'How do I disable a Pylint check for one line only?',
]
