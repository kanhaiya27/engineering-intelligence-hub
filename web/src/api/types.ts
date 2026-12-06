// Shapes returned by the EIH API (apps/api/routers/okf.py, chat.py, health.py, results.py).

export type TrustTier = 'unverified' | 'machine-confirmed' | 'human-reviewed'

export interface ConceptSummary {
  id: string
  title: string
  type: string
  description: string
  tags: string[]
  status: string
  trust_tier: TrustTier
  stale: boolean
  generated_by: string | null
  generated_at: string | null
  score?: number
}

export interface Bundle {
  name: string
  concepts: number
  conformant: boolean
  errors: number
  broken_links: number
  declared_okf_version: string | null
  types: Record<string, number>
  pending_proposals: number
  default: boolean
  /** RQ9 research bundle: proposals are approved as-is or rejected; no edits (ASK_ME Q5, C52). */
  approve_reject_only?: boolean
}

export interface TreeNode {
  name: string
  path: string
  count: number
  dirs: TreeNode[]
  concepts: { id: string; title: string; type: string; trust_tier: TrustTier; status: string }[]
}

export interface ConceptLink {
  text: string
  target: string
  resolved: string | null
  external: boolean
  broken: boolean
}

export interface AuditEvent {
  at: string
  action: string
  actor: string
  [key: string]: unknown
}

export interface ConceptDetail extends ConceptSummary {
  frontmatter: Record<string, unknown>
  body: string
  content_hash: string
  path: string
  warnings: string[]
  errors: string[]
  links: ConceptLink[]
  backlinks: ConceptSummary[]
  sources: { id?: string; resource: string; title?: string }[]
  pending_proposals: string[]
  history: AuditEvent[]
}

export interface Proposal {
  id: string
  bundle: string
  kind: 'create' | 'update' | 'deprecate'
  concept_id: string
  proposed_frontmatter: Record<string, unknown>
  proposed_body: string
  rationale: string
  proposed_by: string
  created_at: string
  base_hash: string | null
  evidence: Record<string, unknown>[]
  conflicts_with: string[]
  status: 'pending' | 'approved' | 'rejected' | 'conflict'
  reviewed_by: string | null
  reviewed_at: string | null
  review_note: string | null
}

export interface BatchReviewResult {
  action: 'approve' | 'reject'
  results: { id: string; status: string; reason?: string | null }[]
  counts: Record<string, number>
}

export interface ProposalDetail {
  proposal: Proposal
  current: { frontmatter: Record<string, unknown>; body: string; content_hash: string } | null
  stale: boolean
}

export interface ContextConcept {
  concept_id: string
  title: string
  type: string
  trust_tier: TrustTier
  status: string
  stale: boolean
  reason: string
  score: number | null
}

export interface CodeEvidence {
  n: number
  chunk_id?: string
  repository: string | null
  source_path: string | null
  start_line: number | null
  end_line: number | null
  score: number
}

/** GET /chat/evidence/code/{chunk_id}: one chunk of the indexed corpus (read-only). */
export interface CodeChunk {
  chunk_id: string
  repository: string | null
  source_path: string | null
  start_line: number | null
  end_line: number | null
  extension: string | null
  commit_sha: string | null
  content: string
}

export interface Measurements {
  latency_ms: number
  stage_ms: Record<string, number>
  input_tokens: number
  output_tokens: number
  gpu_energy_joules: number | null
  energy_reliability: string | null
  co2e_grams: number | null
  carbon_intensity_gco2_per_kwh: number
  carbon_region: string
  cost_usd: number
  model_id: string
  model_digest: string | null
  machine_id: string
  tiers: Record<string, string>
}

export interface NavConcept {
  concept_id: string
  title: string
  type: string
  trust_tier: TrustTier
  status: string
  stale: boolean
  reason: string
  reasons: string[]
  depth: number
  via: string | null
  score: number | null
}

export interface NavStep {
  step: number
  action: 'index' | 'open' | 'link' | 'search' | 'auto' | 'fallback'
  target: string
  via: string | null
  reason: string
}

/** The OKF navigator's walk (index -> concept -> link), from /chat and the `navigation` stream event. */
export interface OKFNavigation {
  question: string
  mode: 'navigated' | 'fallback'
  model_id: string
  model_digest: string | null
  seed_mode: string
  stopped: string
  fallback_reason: string | null
  concept_ids: string[]
  concepts: NavConcept[]
  steps: NavStep[]
  calls: { step: number; ok: boolean; ms: number; input_tokens: number; output_tokens: number; error: string | null }[]
  rejected: { id: string; step: string; reason: string }[]
  tokens: { input: number; output: number }
  ms: number
  llm_ms: number
  energy_joules: number | null
}

export interface ChatAnswer {
  conversation_id: string
  message_id: string
  question: string
  answer: string
  insufficient_evidence: boolean
  citations: string[]
  invalid_citations: string[]
  concepts: ContextConcept[]
  code_evidence: CodeEvidence[]
  proposals: Proposal[]
  rejected_proposals: { gap: unknown; reason: string }[]
  retrieval_mode: string
  /** How the server handled the message: small talk / follow-up / new question / out of scope (no model call). */
  mode?: 'smalltalk' | 'followup' | 'question' | 'out_of_scope'
  /** Notes shown under the answer: asked for a file or email (no_files), no valid citation (no_sources). */
  notices?: { kind: 'no_files' | 'no_sources' | string; text: string }[]
  /** The scope check (top retrieval scores vs the app.chat thresholds), when it ran. */
  relevance?: { in_scope: boolean; decided: boolean; okf_top_score: number | null; code_top_score: number | null
                okf_min_score: number | null; code_min_score: number | null; forced: boolean; ms: number }
  followup_of?: string | null
  model_id: string
  measurements: Measurements
  okf_navigation?: OKFNavigation | null
  /** /chat/stream: true until the separate `proposals` event arrives (proposals never delay the answer). */
  proposals_pending?: boolean
  proposals_error?: string
  /** Which model / navigator / proposal setting ran, and whether it came from the client or the app config. */
  app_settings?: { model_id: string; navigate: boolean; navigator_model: string | null; propose_updates: boolean
                   k: number; code_k: number; use_code: boolean; source: Record<string, string> }
}

export interface Message {
  id: string
  role: 'user' | 'assistant'
  content: string
  meta: Partial<ChatAnswer> & { error?: string } | null
  created_at: string
  reply_to?: string | null
}

export interface Conversation {
  id: string
  title: string
  bundle: string | null
  created_at: string
  updated_at: string
  message_count?: number
  messages?: Message[]
}

export interface ServiceStatus {
  machine_id: string
  checked_at: string
  services: Record<string, { ok: boolean; error?: string; [k: string]: unknown }>
}

export interface ResultFile {
  path: string
  bytes: number
  group: string
  study?: string | null
  keys?: string[]
  provenance?: {
    recorded_at_utc: string | null
    machine_id: string | null
    gpu_driver: string | null
    git_sha: string | null
    git_dirty: boolean | null
  }
}

// GET /okf/bundles/{bundle}/stale (knowledge/okf/staleness.py, WORK_PLAN C47)
export interface StaleItem {
  concept_id: string
  title: string
  type: string
  generated_by: string | null
  generated_at: string | null
  stale_after: string | null
  reasons: { kind: 'stale_after' | 'source_changed' | 'source_missing'; detail: string }[]
  action: 'review' | 'producer' | 'refresh_proposal'
  pending_proposal: boolean
}

export interface StaleReport {
  bundle: string
  count: number
  items: StaleItem[]
}
