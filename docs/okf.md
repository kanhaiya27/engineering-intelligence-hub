# OKF knowledge layer (Open Knowledge Format)

EIH stores shared, portable knowledge as **OKF bundles**, the open format Google Cloud
published in its `knowledge-catalog` repository
(<https://github.com/GoogleCloudPlatform/knowledge-catalog/tree/main/okf>, Apache-2.0).
The specification there is **OKF v0.2** (v0.2 supersedes v0.1). EIH writes v0.2 and reads
v0.1 bundles through the spec's own fallbacks (§13). This is an **application feature**
(WORK_PLAN step 24a, change C33). It is not one of the research Systems A–E.

## 1. What a bundle is

A directory of Markdown files. Each non-reserved `.md` file is one **concept**: YAML
frontmatter plus a Markdown body. Its id is its path without `.md`. `index.md` and `log.md`
are reserved at every level. `type` is the only required field. Links between concepts are
ordinary Markdown links (`[orders](/tables/orders.md)` or relative). A bundle needs no EIH
code to read: `cat` or any Markdown viewer works.

| Field (frontmatter) | Meaning in EIH |
|---|---|
| `type` | required; e.g. `Python Module`, `Repository`, `API Endpoint`, `Project Document`, `Playbook` |
| `title`, `description`, `resource`, `tags` | optional, shown in the explorer and search |
| `generated: {by, at}` | who wrote the current text: `human:<id>`, `eih_agent/<model>`, `eih_okf_producer/0.1` |
| `verified: [{by, at}]` | who confirmed it; gives the trust tier (unverified / machine-confirmed / human-reviewed) |
| `status` | `draft` / `stable` / `deprecated` |
| `stale_after`, `sources` | freshness and provenance, used as-is |
| anything else | kept unchanged on round-trip (EIH's own extra key is `eih:`) |

## 2. Human ↔ agent workflow

```
person (UI) ──edit──────────────────────────► bundle files ◄──approve── person (Review page)
     │                                           │  ▲                          ▲
     └─ask──► OKF navigator ──walks index.md ────┤  │                          │
                 │  (small model, JSON only)     │  │                          │
                 └─knowledge brief──► EIH agent ─┘  └── nothing written ───────┘
                                        │ (+ code evidence)
                                        └─files proposals (pending) ───────────► Review queue
```

1. A person asks a question in **Chat**. The **navigator** (§2a) walks the bundle from the root
   `index.md` through directory indexes, concepts and their links to choose the concepts the
   question needs, seeded by the bundle search (semantic via Qdrant; lexical if Qdrant is down,
   and says so). It hands the agent a knowledge brief. The agent adds code evidence from the
   research corpus (System B's fixed hybrid retrieval, read-only) and answers with
   `[okf:<id>]` / `[code:n]` citations. Citations to anything it was not given (including a concept
   that exists but was not in the brief) are reported as **invalid**.
2. If the agent finds missing, outdated or conflicting knowledge, it files a **proposal**
   (create / update / deprecate) with its rationale, the evidence it used and the content hash
   of the concept it read. Proposals are stored outside the bundle
   (`okf_bundles/.eih_state/<bundle>/proposals/`).
3. A person reviews it on the **Review** page. They see a diff of current versus proposed text
   and can approve it, edit it and then approve, or reject it with a reason. Only `human:<id>`
   actors can approve or edit; the API refuses an agent actor.
4. On approval the concept is written with `generated.by` set to the agent (or to the reviewer
   if they edited it) and `verified` set to the reviewer. `log.md` and the indexes are updated,
   the audit trail records the approval, and the concept is re-indexed in Qdrant and Neo4j.
5. **No silent overwrite.** If the concept changed after the agent read it, approval is refused
   as a `conflict` and nothing is written. Direct human edits use the same check (HTTP 409).

People can also browse, search, create and edit concepts directly on the **Knowledge** page,
and import or export whole bundles as a zip.

## 2a. Navigation (index → concept → link)

`knowledge/okf/navigator.py` (`OKFNavigator.navigate(prompt, NavBudget)`, WORK_PLAN C44) puts OKF's
progressive disclosure between the question and the answering model:

1. **Root.** Read the bundle root `index.md`. A directory without an index is listed from its files
   (indexes are optional in the spec). A directory whose index lists exactly one sub-directory is
   descended automatically, without a model call (`auto` in the path).
2. **Choose.** Ask the navigator model, with a strict JSON-only prompt, which listed entries to
   open: `{"open": ["<id>", ...], "enough": true|false}`. The first round also offers the top bundle
   search hits, so a wrong first choice cannot strand the walk.
3. **Validate.** Every returned id must be one of the offered options, pass `validate_concept_id`
   and exist in the bundle (`bundle.get`). Anything else (`../` paths, backslashes, invented ids,
   concepts that exist but were not offered) is dropped and listed in `rejected` with the reason.
   Nothing outside the bundle root is read.
4. **Open and repeat.** Opened directories add their index entries to the next round; opened
   concepts are selected and add their outgoing links. This repeats until `max_depth` rounds
   (default 3), `max_concepts` (default 8, search seeds included) or `"enough": true`.
5. **Seeds.** The top `seed_k` (default 3) search hits are always kept. A concept found both ways
   keeps both reasons (`index`, `link from <id>`, `search`).
6. **Brief.** The agent gets a knowledge brief: short instructions (which concepts are
   human-reviewed and current, which are deprecated, stale, unverified or draft, what is missing),
   then one `[okf:<id>]` block per concept (description and body, trimmed to 2,500 characters).
7. **Fallback.** If a model call fails or the reply is invalid JSON twice in a row, the navigator
   stops and uses the old `discover()` (search + one link hop) with `mode="fallback"` and
   `fallback_reason`. The Chat page shows this as an error banner. It never falls back silently.

**Model.** `settings.okf.navigator_model` (`EIH_OKF_NAVIGATOR_MODEL`), by default the small routing
tier in `configs/inference.yaml` (`qwen2.5-coder:1.5b`). Temperature, seed, context size and output
limit come from that file only. If the model is not pulled, its call fails and the navigator falls
back, visibly.

**API and UI.** `/chat` returns `okf_navigation` (mode, steps, concepts with reason and depth,
rejected ids, per-call tokens and ms, model digest, and energy only if every call reported a
measured value). `measurements.navigation` reports the navigator's tokens and time separately from
the answer's, because it runs on a different model. `/chat/stream` sends a `navigation` event
before `context` and generation. `"navigate": false` in the request restores the old behaviour. The
Chat page's collapsible **Knowledge used** panel shows the walk, each concept's trust tier, status
and STALE flag, and links to the Knowledge page. Bundle text is rendered as plain text.

This is an application feature. **Systems A–E and the experiment harness do not use it.**

## 2b. Research System E+OKF (built, not run)

`system_e_okf` (WORK_PLAN C45) is **System E plus an OKF navigation brief**. It is an extra system with one
capability over E, like `system_e_routed`. It is **not** one of A–E, and A–E are unchanged
(`tests/test_experiments/test_system_e_okf.py` compares their prompts byte for byte with a capture from
before the change). Whether it is run at all is open (ASK_ME O1).

- **Prompt.** E's prompt, with `OKF KNOWLEDGE BRIEF (background …; cite only the evidence chunks below)`
  between the question and the retrieved evidence. The brief has the same content as in the app, but
  without `[okf:…]` tags: E's gate scores citations against the retrieved chunks only (ASK_ME O3).
- **When.** Navigated once per task, before the first attempt. Every escalation attempt reuses the same brief.
- **Navigator.** The fixed answering model (`qwen2.5-coder:7b`), so one model stays on the GPU (ASK_ME O2).
  Seeds come from lexical search over the bundle files (ASK_ME O4).
- **Frozen identity.** `ExperimentManifest.create_default(okf_bundle="eih", live=True)` stores
  `okf.bundle`, `okf.bundle_sha256` (`OKFBundle.content_hash()`: sha256 over the sorted concept files;
  `index.md` and `log.md` are left out because they are derived), `okf.concept_count`,
  `okf.navigator_model`, `okf.navigator_model_digest` and the navigation budget. `okf_preflight()` refuses
  to start if the bundle or the pulled model has changed since then. Manifests without E+OKF keep their old hash.
- **Accounting.** Navigator tokens are in the trial's `input_tokens` / `output_tokens` and also in
  `okf_navigation_input_tokens` / `okf_navigation_output_tokens`. Navigation energy is inside the
  whole-trial NVML counter window (read at start and end only), so it counts toward the system's
  total energy. The provider's per-call counter readings are in `okf_navigation_energy_joules` (None
  unless every call has one; calls this short are below the counter's resolution). Navigator model
  loads are counted with the other cold starts.
- **Running it** (only after ASK_ME O1): `python -m scripts.job_queue run --run-id … --split dev
  --systems system_e,system_e_okf --okf-bundle eih`. It is never in the default system list. Analysis
  reports Δ E → E+OKF only when both systems ran.
- **Pipeline page.** System "E+OKF" sends `system: "E", okf_navigation: true` (contract 1.1.0). The trace
  is a system-E trace with an `okf_navigation` block.

## 3. Where it lives in the code

| Module | Role |
|---|---|
| `knowledge/okf/document.py` | parse/serialize (timestamps kept as written), validation, trust tiers, staleness |
| `knowledge/okf/bundle.py` | discovery, link resolution, conformance report, search, `index.md` and `log.md` |
| `knowledge/okf/collaboration.py` | proposals, approve/reject/edit, optimistic concurrency, audit, change listeners |
| `knowledge/okf/producer.py` | deterministic bundle from wave-1 code (AST), the API contract and project docs |
| `knowledge/okf/sync.py` | Qdrant collection `eih_okf` and Neo4j `:OKFConcept` / `OKF_LINKS_TO` / `OKF_DESCRIBES` |
| `knowledge/okf/navigator.py` | navigation index → concept → link, knowledge brief, visible fallback (§2a) |
| `experiments/m5/manifest.py` (`OKFIdentity`), `runner.py`, `generation/quality_rag.py` | research System E+OKF (§2b) |
| `knowledge/okf/agent.py` | grounded answers, link following, citation check, gap proposals |
| `apps/api/routers/okf.py`, `chat.py` | HTTP API; `web/src/pages/KnowledgePage.tsx`, `ReviewPage.tsx`, `ChatPage.tsx` |

**Isolation from the research data.** OKF never writes to `eih_knowledge_v2`. Its Neo4j nodes
are not `:Entity`. The research edge count and the graph reset are scoped to `:Entity`, so the
manifest's graph identity (37,066 / 58,982) is unchanged by the OKF projection. This was
checked live on 2026-11-23: 62,704 relationships in the database, of which 58,982 are
research edges.

## 4. Commands

```powershell
python -m scripts.okf_produce produce                 # build/refresh okf_bundles/eih and index it
python -m scripts.okf_produce validate path\to\bundle # conformance report for any bundle
python -m scripts.okf_produce import path\to\bundle --name other
python -m scripts.okf_produce sync --bundle eih       # full re-projection into Qdrant + Neo4j
```

The producer only rewrites concepts it wrote itself (`generated.by` = `eih_okf_producer/…`).
It never overwrites a concept a person wrote or approved.

## 5. Conformance and tests

`tests/test_knowledge/test_okf.py` checks the spec section by section: required `type`,
optional and unknown fields, round-trip stability, trust tiers including the bare `verified`
mapping, staleness, v0.1 `timestamp`, links (absolute, relative, in code fences, broken,
escaping the bundle), reserved files, index frontmatter, log date headings, and versioning.
Two of Google's own sample bundles (`acme_retail`, `crypto_bitcoin`, vendored under
`tests/test_knowledge/fixtures/okf_external/` with their licence) are consumed as external
bundles. All four upstream samples (53 concepts) were also checked on 2026-11-22: all
conformant, 0 broken links, round-trip stable. The collaboration rules, producer, sync (one
live integration test against Qdrant and Neo4j), agent, navigator
(`tests/test_knowledge/test_okf_navigator.py`, a scripted fake model, also on both Google samples) and HTTP API
have their own tests.

## 6. Limits

- There is no login. The `human:<id>` you type in the UI is trusted, which suits a single-user
  local app bound to `127.0.0.1`. Put authentication in front before exposing it on a network.
- Bundles are data under `okf_bundles/` (gitignored). Keep a hand-edited bundle in its own git
  repository; OKF §3 recommends git for history and diffs.
- Attested Computation concepts (§10) are read, shown and validated, but EIH does not execute
  their executors or attesters. Running attesters needs their runtimes, such as BigQuery.
