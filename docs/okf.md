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
| `generated: {by, at}` | who wrote the current text: `human:<id>`, `eih_agent/<model>`, `eih_enrichment/<model>`, `eih_okf_producer/0.1` |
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
- **Running it** (RQ9, only after C52 and the bundle freeze): freeze a manifest with
  `python -m scripts.okf_manifest freeze …` (§2f), then `python -m scripts.job_queue run --run-id … --split dev
  --systems system_e,system_e_okf --manifest <frozen.json>`. A real `system_e_okf` run refuses to start without
  such a manifest (C51). It is never in the default system list. Analysis reports Δ E → E+OKF only when both
  systems ran.
- **Pipeline page.** System "E+OKF" sends `system: "E", okf_navigation: true` (contract 1.1.0). The trace
  is a system-E trace with an `okf_navigation` block.
- **Research question (approved 2026-12-01, exploratory, C48, C49).** E+OKF is used for RQ9, added after the
  original plan was frozen. The question, the ablations, the navigation-off control, the metrics and the threats
  to validity are in `EXPERIMENT_PLAN.md` ("RQ9 (approved 2026-12-01, exploratory)"; ASK_ME Q1–Q6, Decided).
  Nothing has been run.

## 2c. Enrichment agent (two passes, proposals only)

`knowledge/okf/enrichment.py` (`OKFEnricher`, WORK_PLAN C46) follows Google's reference producer:
a deterministic draft for every entity, then LLM passes over the authoritative sources. EIH's
`producer.py` stays deterministic; enrichment sits on top of it and **only files proposals**.

1. **Select.** Producer-owned `Python Module` concepts with a thin body: no real description (the
   producer's fallback `Python module X of owner/name.`) or a body under 300 characters. Concepts a
   person or an approved proposal wrote, concepts with a `verified` entry and concepts with a pending
   enrichment proposal are skipped. Other types are refused (not supported yet).
2. **Pass 1, draft.** The model gets the concept, its AST facts (top-level signatures and line
   ranges) and the module's numbered source lines (up to 400), read with `git show <pinned sha>:<path>`
   from the wave-1 checkout (`.corpus_cache/`, read-only; the SHA is the registry's `selected_commit`
   and must equal the concept's `eih.commit`). It drafts Purpose, Key behaviour, Inputs and outputs,
   Gotchas and Related concepts (links only to listed bundle concepts).
3. **Pass 2, cite.** `git grep` at the same SHA finds the repository's own Markdown/RST/text docs
   (README, `docs/`, CHANGELOG/CHANGES/HISTORY; tests excluded) that mention the module or its public
   names; the top 4 excerpts (up to 60 lines each), the module's docstrings and the code are offered
   as sources with headers `[src:<repo>/<path>#L<a>-L<b>]`. The model rewrites the draft so every
   sentence ends with such a tag.
4. **Deterministic check** (`CitationChecker`). A sentence is kept only if it has at least one
   citation; every cited file exists at the pinned SHA; the cited range is inside the file **and**
   inside an excerpt the model was shown; and every Markdown link resolves to a concept in the bundle
   (external links are refused). A related-concept item without a tag is kept only if it points at a
   link the producer already derived from the code. Failing sentences are **dropped, never kept**, and
   listed with the reason. The `# Sources` section and the `sources:` frontmatter are built from the
   surviving citations; the model's own "Sources" text is discarded. The producer's text is kept as is.
   **Width cap (C50, ASK_ME Q6):** a tag may cover at most `max_citation_lines` lines
   (`EIH_OKF_ENRICHMENT_MAX_CITATION_LINES`, CLI `--max-citation-lines`, default 40; pass 2's system
   prompt states the cap). A wider tag is **rejected, not split** (a split range is no more specific), so its
   sentence is dropped with the reason `invalid citation: too wide: … covers N lines > max M`. Every tag the
   checker evaluates is recorded with its width and verdict (`check.citation_tags`, `tags_total`,
   `tags_invalid`, `tags_too_wide`); every rejection is listed in the run report's `width_rejections`, counted
   in the `enrichment_run` audit record and logged.
   **Blocks (C50a):** the 2026-12-01 dry run showed the 7B copying the whole code-excerpt header (`#L1-L400`)
   despite the instruction, so pass 2 now shows the module source (the code and docstring excerpts) in
   consecutive blocks of at most `max_citation_lines` lines, each under its own `[src:<repo>/<path>#La-Lb]`
   header (`code_blocks()`; the last block may be shorter). A copied header is then already within the cap. The
   cap stays 40 and wider tags are still rejected, never split. A citation is accepted when every cited line was
   shown, also across two adjacent blocks (before the split this was one excerpt). Doc-file excerpts (README,
   `docs/`, changelog; up to 60 lines) are not module source and stay whole. Pass 1 still sees one numbered
   listing. An empty module is skipped (`… is empty at the pinned commit`), no longer a crash.
   **Known limitation (decided 2026-12-01: the cap stays at 40):** a citation often means somewhere in this
   ≤40-line block (38 of 71 in the 20-concept dry run); human approve/reject is the check that the block supports
   the sentence. For RQ9 the distribution of cited-range widths and the share of whole-block citations (an accepted
   citation equal to a whole block as shown) are reported as metrics with the enriched bundle (`EXPERIMENT_PLAN.md`).
   Both are computed automatically (C51): each citation tag record carries `whole_block` and `sentence_kept`, and the
   run report has `citation_widths` (`citation_width_metrics`; unit = distinct accepted citations per concept).
5. **Propose.** One `update` proposal per concept through `KnowledgeWorkspace.propose()`, actor
   `eih_enrichment/<model>` (e.g. `eih_enrichment/qwen2.5-coder-7b`), with the checker report and every
   cited source as evidence. The bundle is not written. Approval on the Review page sets
   `generated.by: eih_enrichment/<model>` and `verified: [{by: human:<id>, at}]` (if the reviewer edits
   first, the reviewer becomes the author, as for every proposal). The producer never rewrites such a
   concept (`producer_may_rewrite`: only its own text, and never one with a `verified` entry).
6. **Prompt token budget (C50, ASK_ME Q6).** Both prompts are counted before they are sent, with the
   real Qwen2.5-Coder tokenizer and chat template (`generation/tokens.py`, the counter the Ollama provider
   uses in `check_context`), as `[system, user]`. Each must satisfy prompt + `max_output_tokens` (2,048) ≤
   `num_ctx` (12,288), i.e. ≤ 10,240 prompt tokens, all from `configs/inference.yaml`. If a prompt is
   longer, every excerpt is cut to its first *L* lines with the largest *L* that fits (binary search), so the
   module source, the longest excerpt, is cut first. In pass 2 the cut code is then split into blocks and the
   prompt is counted **with every block header** (C50a). Pass 2 shows at most the code lines pass 1 saw, and the
   checker accepts citations only inside the excerpts **as shown**. If even *L* = 1 does not fit, or no
   tokenizer can count the prompt, the concept fails with `over token budget: …` and no model call is made.
   The concept record's `budget` holds, per pass, the full and sent token counts, whether it was trimmed,
   *L*, and the planned and shown excerpts. Before C50, `fastapi/applications.py` was refused by the provider
   (12,087 + 2,048 > 12,288 on 2026-11-29).
7. **Model and measurement.** The fixed model in `configs/inference.yaml` (the 7B), with that file's
   temperature and output limit. Tokens and latency per concept and pass; GPU energy per batch with
   `NvmlEnergyMeter` (counter at batch start and end only, never polled); default batch = 1 concept.
   Each run writes a report outside the bundle (`okf_bundles/.eih_state/<bundle>/enrichment_runs/`,
   with `machine_id` and the model digest) and one `enrichment_run` audit record.
   **Temperature pause:** the thermal gate (`scripts/okf_dryrun_thermal.py`; the job queue's `ThermalGuard` for
   measured runs) runs only between model calls, not during one: it checks before and after each concept (unit), so a
   single call can run above 85 °C until it ends, and the pause comes after it.
8. **Contamination guard.** Enrichment reads only the bundle and the pinned repository checkouts. It
   never imports or reads `benchmark/` (questions, answers, retrieval labels, splits): `PinnedSource`
   refuses any path inside it, and `tests/test_knowledge/test_okf_enrichment.py` fails if the module
   imports or names it, if importing it loads a `benchmark` module, or if a run opens any path under it.

**Batch review.** The Review page filters proposals by actor (`proposed_by`) and type, and approves or
rejects several pending ones at once (`POST /okf/bundles/{bundle}/proposals/batch`). Each proposal still
goes through the single-proposal path: its own conflict check and its own audit record. A batch
rejection needs a note; edits are only possible one proposal at a time.

Not run on the real `eih` bundle yet: no enrichment proposal exists, and nothing here is a measured result.

## 2d. Spec coverage, indexes, visualizer, snapshot, staleness (C47)

`docs/okf_spec_coverage.md` maps every section, MUST and SHOULD of the OKF v0.2 spec to the code and
the test that implements it, and lists what is not implemented and why.

- **Progressive disclosure.** `regenerate_indexes` writes an `index.md` in every directory that holds
  concepts, with one line per child grouped by type: the concept's description, else the first sentence
  of its body. A module without a docstring gets an AST summary from the producer ("Defines 2 classes
  (A, B) and 1 function (f)."). A subdirectory gets its concept count, its types and a few entries. The
  navigator (§2a) decides what to open from these lines. `conformance()` reports `index_gaps`
  (a missing index, or an index that leaves out a child) as soft guidance (§11).
- **log.md.** Every producer run (also one that changed nothing), every approval and every direct human
  edit appends a dated entry. **Enrichment runs do not write log.md** (Avaneesh, 2026-11-29): an enriched
  concept reaches it only through its approval entry.
- **§10.3.** Agent proposals cannot create an Attested Computation or change its contract keys or its
  `# Computation` section. People write computations directly.
- **Visualizer.** `visualize` writes one self-contained HTML file: the concept graph (coloured by type,
  sized by links), search, click to read. No backend, no network (CSP `default-src 'none'`). Bundle text
  is escaped JSON and set with `textContent` only.
- **Bundle as code.** `snapshot` records the content hash and concept count in
  `experiments/results/okf/<date>/bundle_snapshot.json` (versioned; the bundle stays gitignored). A
  System E+OKF run refuses to start unless a snapshot with its manifest's bundle hash exists, and cites it.
- **Staleness.** `stale` (CLI, `GET /okf/bundles/{bundle}/stale`, Knowledge page overview) lists concepts
  past `stale_after`, or whose source changed after `generated.at`, with the next step for each. For a
  Project Document copied from one file, **Propose refresh** files an `update` proposal
  (`eih_okf_refresh/0.1`, no model) with the file's current text, which a person then reviews.

## 2e. RQ9 research bundle: wave-1 code only (C50)

ASK_ME Q4 = (b) (2026-12-01): the bundle used for RQ9 is built from the wave-1 repositories only.
`python -m scripts.okf_produce produce --source code-only --no-sync` writes `okf_bundles/eih_research`
(`EIH_OKF_RESEARCH_BUNDLE`): `repositories/` and `code/` concepts only. **No EIH project document and no
EIH API contract** enters it, since they describe EIH, not the benchmark repositories, and are a possible
leakage path. The producer refuses `code-only` with project documents, and refuses to write code-only output
into a bundle that already holds anything else (e.g. the app's `eih` bundle). Its `log.md` entry says
"code-only research bundle". The app keeps the full `eih` bundle (`--source full`, the default), unchanged.
Tests: `tests/test_knowledge/test_okf_producer_sync.py` (`test_code_only_bundle_contains_no_eih_document_or_api_contract`
checks every file of the produced tree for a sentinel planted in the EIH docs and the contract).
The research bundle is not frozen here: freezing (snapshot + manifest) comes after C51 and C52.

**Review of research enrichment is approve/reject only (ASK_ME Q5, C52).** For `eih_research` and every
`eih_research_*` bundle, `KnowledgeWorkspace.approve_reject_only` is on: approving with edits, direct
human edits and direct creation are refused (API 400, audited as `edit_refused`), and the web UI hides
those controls. A proposal is accepted exactly as the model wrote it or rejected with a note.
Navigation labels for RQ9 are made against the producer-only bundle's hash (`benchmark/nav_labels.py`,
`docs/REVIEW_GUIDE.md`); they live under `benchmark/` and never enter a bundle.

## 2f. RQ9 ablation harness and the navigation-off control (C51)

ASK_ME Q2 = (a) (2026-12-01). One frozen manifest per configuration, all with the system id `system_e_okf` (no new
id; A–E, `system_e_routed` and their prompts are unchanged). The navigation-off control runs on **both** arms:

| Configuration | `okf.arm` | `okf.navigation` | Bundle | Concepts in the brief |
|---|---|---|---|---|
| Producer-only | `producer_only` | `true` | `okf_bundles/eih_research` (`--source code-only`, §2e) | chosen by the walk |
| Enriched | `enriched` | `true` | its own directory (e.g. `okf_bundles/eih_research_enriched`) | chosen by the walk |
| Producer-only, navigation off | `producer_only` | `false` | `eih_research` | top k of search, k matched |
| Enriched, navigation off | `enriched` | `false` | the enriched directory | top k of search, k matched |

**Order:** each arm's navigated run comes first; its control is frozen from that run's trial records.

```powershell
python -m scripts.okf_manifest freeze --arm producer_only --out <dir>/rq9_producer_only.json
python -m scripts.okf_manifest freeze --arm enriched --bundle eih_research_enriched --out <dir>/rq9_enriched.json
# after the navigated run of that arm has finished:
python -m scripts.okf_manifest freeze --arm producer_only --navigation off `
    --navigated-run experiments/results/queue/machine_A/<navigated-run-id> --out <dir>/rq9_producer_only_off.json
python -m scripts.okf_manifest freeze --arm enriched --bundle eih_research_enriched --navigation off `
    --navigated-run experiments/results/queue/machine_A/<navigated-run-id> --out <dir>/rq9_enriched_off.json
```

- **Own hash per manifest.** Each manifest stores its own `okf.bundle_sha256` (and concept count, navigator
  digest). `okf_preflight` refuses to start when the bundle on disk has another hash, or no committed snapshot
  records it (C45, C47); `job_queue run` calls it before any unit. A frozen file is never overwritten.
- **Code-only check.** Freezing refuses a bundle with concepts outside `repositories/` and `code/`.
- **Enriched = producer + approved enrichment only.** The enriched bundle lives in its own directory, so both
  bundles stay on disk at their frozen hashes. Freezing compares it with the producer-only bundle (default
  `eih_research`): the same concept ids; every concept whose file differs must have `generated.by:
  eih_enrichment/…` and a `verified` entry by `human:…`; a reviewer-edited approval (`generated.by: human:…`) is
  refused (ASK_ME Q5). At least one concept must differ. The manifest records `okf.producer_bundle_sha256` and
  `okf.enriched_concept_count`. How the enriched directory is made (copy of the frozen `eih_research`, enrichment
  proposals filed and approved there) is part of the enrichment run, not of this PR.
- **Hash compatibility.** The new `OKFIdentity` fields (`arm`, `navigation`, `producer_bundle_sha256`,
  `enriched_concept_count`, `matched_k`, `matched_k_source`) are left out of the manifest hash while unset, so
  manifests frozen before C51 keep their hash.

**Matched k (decided 2026-12-01).** For each task and trial, the control uses the same number of concepts *k* as the
navigated run of the same arm for that task and trial.

- **Where k comes from.** Freezing the control (`--navigation off --navigated-run <run dir>`) reads the navigated
  run's frozen job-queue records: `run.json` must hold the control's OKF identity with navigation on (same arm,
  bundle, bundle hash, concept count, navigator model and navigation budget), and every planned `system_e_okf` unit
  must have finished `ok` with a recorded k (`okf_k`; `okf_navigation_concepts` in records written before it
  existed). Otherwise freezing is refused. The manifest stores the k of every unit (`okf.matched_k`, keyed
  `task_id|trial_index`) and the source (`okf.matched_k_source`: run id and directory, the navigated manifest hash,
  split, unit count, sha256 of `results.jsonl`). The k values are therefore part of the control's manifest hash.
- **Refusals.** `okf_preflight` refuses the control if `okf.matched_k` is missing, or if the navigated
  `results.jsonl` is gone or no longer has the frozen sha256. `job_queue run` refuses before the first unit if any
  planned control unit has no k (e.g. a task or trial the navigated run did not have). A single trial without k
  raises before its measurement window opens. So navigated runs must come first.
- **What k counts.** The concepts in the brief: for a navigated trial, what the walk (or its visible search fallback)
  chose; for the control, the top k hits of the search. If the search finds fewer than k matching concepts, the
  control gets those (`okf_k` < `okf_k_target`, recorded, not hidden).
- **Recorded in every E+OKF trial:** `okf_k` (concepts in the brief), `okf_k_mode` (`navigated`, `matched`, or
  `max_concepts`) and `okf_k_target` (the control's matched k; None when navigated). These fields, like the other
  `okf_*` fields, are left out of other systems' records.
- **Fallback, not used for RQ9.** `search_only` with no k takes the top `max_concepts` (8) hits
  (`okf_k_mode = "max_concepts"`). It is reachable only from a manifest without an RQ9 arm; an RQ9 control without
  matched k refuses to run.

**Exactly what the navigation-off control receives** (`OKFNavigator.search_only`, `okf.navigation: false`):

1. **Concepts:** the top *k* (matched, above) hits of `bundle.search(question)`, the lexical search over the frozen
   bundle's concept files (title ×3, description ×2, tags ×2, type, id, body ×0.5) that also seeds the navigated walk
   (where the top `seed_k` = 3 are always kept), in search order.
2. **Not done:** no `index.md` is read, no navigator model call is made, no Markdown link is followed. So the trial
   has 0 navigation calls, 0 navigation tokens and no navigation energy (`okf_navigation_mode = "search_only"`).
3. **Rendering:** the same `brief(…, citable=False)` as E+OKF: the same trust/status/stale instruction lines, one
   block per concept with title, type, trust tier, status, description and body cut at `max_concept_chars` (2,500).
4. **Placement:** the same wrapper (`OKF KNOWLEDGE BRIEF (background … cite only the evidence chunks below)`), at the
   same place before E's retrieved evidence, in every attempt; E's retrieval, gate, escalation and model are unchanged.

**What still differs, besides navigation itself:** (a) the brief's first line names the method
(`KNOWLEDGE BRIEF (OKF search only; N concept(s))` instead of `(OKF navigation, index -> concept -> link; N
concept(s))`); (b) each concept's `via …` label says `search` instead of `index` / `link from …`; (c) *which* k
concepts: the walk can choose concepts the search ranks lower, so brief length in characters can still differ.
(a) and (b) describe the selection path; (c) is the effect being measured. Both conditions record `okf_k`,
`okf_brief_chars` and `okf_brief_sha256` per trial, so any size difference is measured, not assumed. Tests:
`tests/test_experiments/test_okf_ablation_harness.py` (control on both arms; control k equals the navigated k per task
and trial; for the same concepts and reasons, a control brief and a navigated brief differ only in the first line).

## 3. Where it lives in the code

| Module | Role |
|---|---|
| `knowledge/okf/document.py` | parse/serialize (timestamps kept as written), validation, trust tiers, staleness |
| `knowledge/okf/bundle.py` | discovery, link resolution, conformance report, search, `index.md` and `log.md` |
| `knowledge/okf/collaboration.py` | proposals, approve/reject/edit, optimistic concurrency, audit, change listeners |
| `knowledge/okf/producer.py` | deterministic bundle from wave-1 code (AST), the API contract and project docs |
| `knowledge/okf/enrichment.py` | two-pass LLM enrichment of thin producer concepts, citation checker, proposals only (§2c) |
| `knowledge/okf/sync.py` | Qdrant collection `eih_okf` and Neo4j `:OKFConcept` / `OKF_LINKS_TO` / `OKF_DESCRIBES` |
| `knowledge/okf/navigator.py` | navigation index → concept → link, knowledge brief, visible fallback (§2a) |
| `knowledge/okf/visualize.py`, `snapshot.py`, `staleness.py` | static HTML visualizer, bundle snapshot, staleness report and refresh proposals (§2d) |
| `experiments/m5/manifest.py` (`OKFIdentity`), `runner.py`, `generation/quality_rag.py` | research System E+OKF (§2b) |
| `experiments/m5/manifest.py` (`create_okf_research`), `scripts/okf_manifest.py` | RQ9 manifests: two arms and the navigation-off control (§2f) |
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
python -m scripts.okf_produce produce --source code-only --no-sync   # RQ9 research bundle okf_bundles/eih_research (§2e)
python -m scripts.okf_produce validate path\to\bundle # conformance report for any bundle
python -m scripts.okf_produce import path\to\bundle --name other
python -m scripts.okf_produce sync --bundle eih       # full re-projection into Qdrant + Neo4j
python -m scripts.okf_produce enrich --bundle eih [--types "Python Module"] [--limit N] [--concept ID] [--dry-run]
                                      [--max-citation-lines N]
                                                      # two-pass enrichment -> proposals only (§2c)
python -m scripts.okf_produce visualize --bundle eih --out okf_eih.html   # self-contained HTML graph (§2d)
python -m scripts.okf_produce snapshot --bundle eih   # hash -> experiments/results/okf/<date>/bundle_snapshot.json
python -m scripts.okf_produce stale --bundle eih      # stale concepts and the next step for each
```

The producer only rewrites concepts it wrote itself (`generated.by` = `eih_okf_producer/…`) and that
nobody has verified. It never overwrites a concept a person wrote or approved, including approved
enrichment (`eih_enrichment/…`). `enrich --dry-run` runs both passes and the checker but files nothing.

## 5. Conformance and tests

The full requirement-by-requirement table is `docs/okf_spec_coverage.md`.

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
have their own tests. `tests/test_knowledge/test_okf_spec_coverage.py` covers the C47 items: complete indexes
at every level, log entries for every write path, §10.3, the visualizer, the snapshot and the staleness report.

## 6. Limits

- There is no login. The `human:<id>` you type in the UI is trusted, which suits a single-user
  local app bound to `127.0.0.1`. Put authentication in front before exposing it on a network.
- Bundles are data under `okf_bundles/` (gitignored). Keep a hand-edited bundle in its own git
  repository; OKF §3 recommends git for history and diffs.
- Attested Computation concepts (§10) are read, shown and validated, but EIH does not execute
  their executors or attesters. Running attesters needs their runtimes, such as BigQuery. EIH's
  agents cannot author or edit a computation (§10.3); only people can.
