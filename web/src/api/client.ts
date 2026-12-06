import type {
  BatchReviewResult,
  Bundle,
  ChatAnswer,
  CodeChunk,
  ConceptDetail,
  ConceptSummary,
  Conversation,
  OKFNavigation,
  Proposal,
  ProposalDetail,
  ProjectChatRequest,
  ProjectChatStreamEvent,
  ProjectConversation,
  ProjectFile,
  ProjectMap,
  ProjectRecord,
  ResultFile,
  ServiceStatus,
  StaleReport,
  TreeNode,
} from './types'

export const API = '/api'

export class ApiError extends Error {
  status: number
  /** True when the answer did not come from the API itself (no JSON body on a 5xx: the dev
   *  proxy answering because nothing listens on port 8000). */
  unreachable: boolean
  constructor(status: number, message: string, unreachable = false) {
    super(message)
    this.status = status
    this.unreachable = unreachable
  }
}

/** Read `detail` from an error response; no JSON body on a 5xx means the API never answered. */
async function errorFrom(res: Response): Promise<ApiError> {
  let detail = res.statusText
  let json = false
  try {
    const body = await res.json()
    json = true
    detail = typeof body.detail === 'string' ? body.detail : JSON.stringify(body.detail ?? body)
  } catch {
    /* not JSON */
  }
  return new ApiError(res.status, detail, !json && res.status >= 500)
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(API + path, {
    ...init,
    headers: init?.body && !(init.body instanceof FormData) ? { 'Content-Type': 'application/json', ...init?.headers } : init?.headers,
  })
  if (!res.ok) throw await errorFrom(res)
  return res.json() as Promise<T>
}

const enc = encodeURIComponent
const cpath = (id: string) => id.split('/').map(enc).join('/')

export const api = {
  status: () => request<ServiceStatus>('/status'),
  bundles: () => request<Bundle[]>('/okf/bundles'),
  tree: (b: string) => request<TreeNode>(`/okf/bundles/${enc(b)}/tree`),
  search: (b: string, q: string, type?: string) =>
    request<{ results: ConceptSummary[]; types: Record<string, number>; tags: Record<string, number> }>(
      `/okf/bundles/${enc(b)}/concepts?q=${enc(q)}&limit=100${type ? `&type=${enc(type)}` : ''}`,
    ),
  semantic: (b: string, q: string) =>
    request<{ results: { id: string; title: string; type: string; section: string; trust_tier: string; score: number }[] }>(
      `/okf/bundles/${enc(b)}/semantic?q=${enc(q)}&limit=15`,
    ),
  concept: (b: string, id: string) => request<ConceptDetail>(`/okf/bundles/${enc(b)}/concept/${cpath(id)}`),
  saveConcept: (b: string, id: string, payload: { frontmatter: Record<string, unknown>; body: string; base_hash: string | null; actor: string; summary: string }) =>
    request<{ concept_id: string; hash: string; sync_failures: { error: string }[] }>(`/okf/bundles/${enc(b)}/concept/${cpath(id)}`, {
      method: 'PUT',
      body: JSON.stringify(payload),
    }),
  graph: (b: string, center?: string, hops = 1) =>
    request<{ nodes: ConceptSummary[]; edges: { source: string; target: string }[]; total_concepts: number }>(
      `/okf/bundles/${enc(b)}/graph?limit=300&hops=${hops}${center ? `&center=${enc(center)}` : ''}`,
    ),
  log: (b: string) => request<{ log: string; audit: Record<string, unknown>[] }>(`/okf/bundles/${enc(b)}/log`),
  conformance: (b: string) => request<Record<string, unknown>>(`/okf/bundles/${enc(b)}/conformance`),
  proposals: (b: string, status?: string) => request<Proposal[]>(`/okf/bundles/${enc(b)}/proposals${status ? `?status=${status}` : ''}`),
  proposal: (b: string, id: string) => request<ProposalDetail>(`/okf/bundles/${enc(b)}/proposals/${enc(id)}`),
  approve: (b: string, id: string, payload: { reviewer: string; note: string; edited_frontmatter?: Record<string, unknown>; edited_body?: string }) =>
    request<{ status: string; reason?: string; sync_failures?: { error: string }[] }>(`/okf/bundles/${enc(b)}/proposals/${enc(id)}/approve`, {
      method: 'POST',
      body: JSON.stringify(payload),
    }),
  reject: (b: string, id: string, payload: { reviewer: string; note: string }) =>
    request<Proposal>(`/okf/bundles/${enc(b)}/proposals/${enc(id)}/reject`, { method: 'POST', body: JSON.stringify(payload) }),
  batchReview: (b: string, payload: { reviewer: string; action: 'approve' | 'reject'; ids: string[]; note: string }) =>
    request<BatchReviewResult>(`/okf/bundles/${enc(b)}/proposals/batch`, { method: 'POST', body: JSON.stringify(payload) }),
  sync: (b: string) => request<Record<string, unknown>>(`/okf/bundles/${enc(b)}/sync`, { method: 'POST' }),
  stale: (b: string) => request<StaleReport>(`/okf/bundles/${enc(b)}/stale`),
  proposeRefresh: (b: string, id: string, requestedBy: string) =>
    request<Proposal>(`/okf/bundles/${enc(b)}/stale/${cpath(id)}/refresh`, { method: 'POST', body: JSON.stringify({ requested_by: requestedBy }) }),
  importBundle: (name: string, file: File) => {
    const fd = new FormData()
    fd.append('file', file)
    return request<{ imported_as: string; conformance: Record<string, unknown> }>(`/okf/import?name=${enc(name)}`, { method: 'POST', body: fd })
  },
  exportUrl: (b: string) => `${API}/okf/bundles/${enc(b)}/export`,
  conversations: (q?: string) => request<Conversation[]>(`/conversations${q ? `?q=${enc(q)}` : ''}`),
  conversation: (id: string) => request<Conversation>(`/conversations/${enc(id)}`),
  deleteConversation: (id: string) => request<unknown>(`/conversations/${enc(id)}`, { method: 'DELETE' }),
  renameConversation: (id: string, title: string) =>
    request<{ id: string; title: string }>(`/conversations/${enc(id)}`, { method: 'PATCH', body: JSON.stringify({ title }) }),
  projects: () => request<ProjectRecord[]>('/projects'),
  openProject: (path: string) =>
    request<ProjectRecord>('/projects', { method: 'POST', body: JSON.stringify({ path }) }),
  project: (id: string) => request<ProjectRecord>(`/projects/${enc(id)}`),
  projectMap: (id: string) => request<ProjectMap>(`/projects/${enc(id)}/map`),
  reindexProject: (id: string, full = false) =>
    request<ProjectRecord>(`/projects/${enc(id)}/reindex`, { method: 'POST', body: JSON.stringify({ full }) }),
  deleteProject: (id: string) => request<{ deleted: string }>(`/projects/${enc(id)}`, { method: 'DELETE' }),
  projectConversations: (id: string, q?: string) =>
    request<ProjectConversation[]>(`/projects/${enc(id)}/conversations${q ? `?q=${enc(q)}` : ''}`),
  projectConversation: (id: string, conversationId: string) =>
    request<ProjectConversation>(`/projects/${enc(id)}/conversations/${enc(conversationId)}`),
  renameProjectConversation: (id: string, conversationId: string, title: string) =>
    request<{ id: string; title: string }>(`/projects/${enc(id)}/conversations/${enc(conversationId)}`, {
      method: 'PATCH',
      body: JSON.stringify({ title }),
    }),
  deleteProjectConversation: (id: string, conversationId: string) =>
    request<{ deleted: string }>(`/projects/${enc(id)}/conversations/${enc(conversationId)}`, { method: 'DELETE' }),
  projectFile: (id: string, path: string, start: number, end: number) =>
    request<ProjectFile>(`/projects/${enc(id)}/file?path=${enc(path)}&start=${start}&end=${end}`),
  /** READ-ONLY: the code chunk a [code:N] citation points to (GET /chat/evidence/code/{chunk_id}). */
  codeChunk: (chunkId: string) => request<CodeChunk>(`/chat/evidence/code/${enc(chunkId)}`),
  results: () => request<ResultFile[]>('/results'),
  resultFile: (path: string) => request<unknown>(`/results/file?path=${enc(path)}`),
}

export interface ChatRequest {
  question: string
  conversation_id?: string | null
  bundle?: string | null
  use_code?: boolean
  /** Left out = the server's app default (configs/inference.yaml app.chat). */
  propose_updates?: boolean
  navigate?: boolean
  /** Skip the scope check ("Ask anyway" after an out-of-scope reply). */
  force?: boolean
}

export type StreamEvent =
  | { event: 'conversation'; data: { conversation_id: string; bundle: string; user_message_id?: string; mode?: string; followup_of?: string | null } }
  | { event: 'navigation'; data: OKFNavigation }
  | { event: 'context'; data: { concepts: ChatAnswer['concepts']; retrieval_mode: string; code_evidence: ChatAnswer['code_evidence']; stage_ms: Record<string, number> } }
  | { event: 'delta'; data: string }
  | { event: 'checking'; data: Record<string, never> }
  | { event: 'answer'; data: ChatAnswer }
  | { event: 'proposals'; data: { message_id: string; proposals: ChatAnswer['proposals']; rejected_proposals: ChatAnswer['rejected_proposals']; error?: string } }
  | { event: 'error'; data: { message: string } }

/** POST /chat/stream and parse server-sent events from the response body. */
export async function streamChat(req: ChatRequest, onEvent: (e: StreamEvent) => void, signal?: AbortSignal) {
  const res = await fetch(`${API}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
    signal,
  })
  if (!res.ok || !res.body) throw await errorFrom(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const raw = buf.slice(0, idx)
      buf = buf.slice(idx + 2)
      onEvent(parseSSE(raw))
    }
  }
}

export async function streamProjectChat(
  projectId: string,
  req: ProjectChatRequest,
  onEvent: (event: ProjectChatStreamEvent) => void,
  signal?: AbortSignal,
) {
  const res = await fetch(`${API}/projects/${enc(projectId)}/chat/stream`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(req),
    signal,
  })
  if (!res.ok || !res.body) throw await errorFrom(res)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  let buf = ''
  for (;;) {
    const { value, done } = await reader.read()
    if (done) break
    buf += decoder.decode(value, { stream: true })
    let idx
    while ((idx = buf.indexOf('\n\n')) >= 0) {
      const raw = buf.slice(0, idx)
      buf = buf.slice(idx + 2)
      onEvent(parseSSE(raw) as ProjectChatStreamEvent)
    }
  }
}

export function parseSSE(raw: string): StreamEvent {
  let event = 'message'
  const data: string[] = []
  for (const line of raw.split('\n')) {
    if (line.startsWith('event:')) event = line.slice(6).trim()
    else if (line.startsWith('data:')) data.push(line.slice(5).trimStart())
  }
  return { event, data: JSON.parse(data.join('\n')) } as StreamEvent
}
