# OKF v0.2 spec coverage

Where EIH implements each requirement of the Open Knowledge Format specification, and what it does
not implement and why. Written for WORK_PLAN change C47 (step 24a). OKF is an application feature
(C33); nothing here changes Systems A–E.

**Source read:** `okf/SPEC.md` in <https://github.com/GoogleCloudPlatform/knowledge-catalog>
(branch `main`; the file was last changed upstream in commit `62432a0`, 2026-08-21), re-read
on 2026-11-29. "Version 0.2". Section numbers below are the spec's.

**How to read the table.** *Level* is the spec's own wording (MUST / MUST NOT / SHOULD / MAY, or
"rule" for a plain normative statement). *Where* names the code; *Test* names the test that checks
it (file `::` test, all under `tests/`). Paths are relative to the repository root.

**Result.** Every MUST and MUST NOT is implemented and tested. One MUST was missing before C47 and
is now fixed: §10.3, an agent must not author or edit a computation. Two defects found while
writing this table are also fixed: `str.splitlines()` rewrote U+2028/U+2029 inside concept text
(§4.1 round-trip), and directory indexes gave no useful one-line summary (§8). The gaps that
remain are SHOULD/MAY-level. Two are decided and listed in [Known deviations](#known-deviations-decided);
the rest are listed in [Not implemented](#not-implemented).

## Requirements

| § | Requirement | Level | Where in EIH | Test |
|---|---|---|---|---|
| 3 | A bundle is a directory tree of Markdown files | rule | `knowledge/okf/bundle.py` `OKFBundle` (discovery skips `.git`, dot-dirs) | `test_knowledge/test_okf.py::test_discovery_skips_reserved_files` |
| 3 | Distributed as a git repo, a zip, or a subdirectory | MAY | zip export/import `apps/api/routers/okf.py` (`/export`, `/import`); bundles are plain directories | `test_api/test_okf_api.py::test_export_is_plain_markdown_and_import_validates` |
| 3.1 | `index.md` and `log.md` are reserved at every level and are not concepts | MUST NOT | `OKFBundle.reload`, `validate_concept_id` refuses `index`/`log`; the producer keeps `.py` in ids so `index.py` → `index.py.md` | `test_okf.py::test_discovery_skips_reserved_files`, `::test_concept_id_validation`, `test_okf_producer_sync.py::test_producer_extracts_modules_skips_tests_and_unparseable` |
| 3.1 | Tag views are synthesized from frontmatter, no tag file format | rule | `OKFBundle.tags()`, tag filter in `search` and the API | `test_okf.py::test_search_neighbours_types_tags` |
| 4 | UTF-8 file: `---` frontmatter block, then a Markdown body | rule | `knowledge/okf/document.py` `OKFDocument.parse` (BOM tolerated) | `test_okf.py::test_unterminated_or_non_mapping_frontmatter_raises` |
| 4.1 | `type` is required; a concept with only `type` is conformant | rule (REQUIRED) | `OKFDocument.validate` | `test_okf.py::test_minimal_concept_with_only_type_is_conformant`, `::test_missing_type_or_frontmatter_is_an_error` |
| 4.1 | Producers pick descriptive, self-explanatory types | SHOULD | producer types: `Repository`, `Python Module`, `API Endpoint`, `Project Document` | `test_okf_producer_sync.py::test_producer_extracts_modules_skips_tests_and_unparseable` |
| 4.1 | Consumers tolerate unknown types (treat them as generic) | MUST | no type registry anywhere; index sections, search, navigator and UI group by whatever `type` says | `test_okf.py::test_external_google_bundles_are_consumed` (`BigQuery Table`, `Attested Computation`, …) |
| 4.1 | `title` may be derived from the filename | MAY | `Concept.title` | `test_okf.py::test_search_neighbours_types_tags` |
| 4.1 | `description` is used by index generators, search snippets, previews | rule | `regenerate_indexes`, `search`, Knowledge page | `test_okf_spec_coverage.py::test_index_summaries_by_type_with_ast_fallback_and_directory_breakdown` |
| 4.1 | Unknown keys preserved on round-trip | SHOULD | `parse` / `serialize` keep key order and values; timestamps stay strings | `test_okf.py::test_unknown_keys_and_timestamps_round_trip_unchanged`; C47: `test_okf_spec_coverage.py::test_unicode_line_separators_in_text_survive_a_round_trip` |
| 4.1 | Documents with unrecognized fields are not rejected | MUST NOT | `validate` checks `type` only | `test_okf.py::test_unknown_keys_and_timestamps_round_trip_unchanged` |
| 4.2 | Structural Markdown (headings, lists, tables, code fences) over prose | SHOULD | producer bodies are headings + tables (`# Classes`, `# Functions`, `# Depends on`, `# Responses`) | `test_okf_producer_sync.py::test_producer_extracts_modules_skips_tests_and_unparseable` |
| 4.2 | Conventional headings `# Schema`, `# Examples`, `# Computation` when applicable | SHOULD | `# Computation` is read and protected (§10.3 row). EIH produces no data assets, so `# Schema` does not apply; `# Examples` is not produced | — |
| 4.2, 5.1 | Per-claim attribution by footnotes keyed to `sources[].id` | rule | **known deviation (decided)**: inline `[src:…]` tags, see [Known deviations](#known-deviations-decided) | — |
| 5 | Every timestamp is ISO 8601 with an explicit UTC offset | rule | `utc_now_iso()` writes `…Z`; `stale_after` without an offset is warned about and ignored, not guessed | `test_okf.py::test_staleness_and_lifecycle_defaults` |
| 5.1 | `sources[].resource` is required within an entry | REQUIRED | producer, enrichment and refresh proposals always write it; `OKFDocument.warnings` flags entries without it | `test_okf_enrichment.py::test_draft_cite_check_propose_approve_and_producer_rerun` |
| 5.1 | `sources[].id` present when the body cites the source | SHOULD | producer ids `source`/`registry`/`contract`/`file`; enrichment `src-<n>` | `test_okf_enrichment.py::test_draft_cite_check_propose_approve_and_producer_rerun` |
| 5.1 | Credibility signals (`author`, `usage_count`, `last_modified`, `usage_window`) | optional | read and kept on round-trip, shown as metadata; EIH produces none and never turns them into a score | `test_okf.py::test_external_google_bundles_are_consumed` |
| 5.1 | Read `usage_count` as liveness and trend, not as a score | SHOULD | EIH does not interpret `usage_count` at all | — |
| 5.1 | Lineage through links: a consumer may recurse into a source concept | MAY | C47 staleness: a concept whose `/…md` source concept was rewritten later is reported | `test_okf_spec_coverage.py::test_stale_report_covers_stale_after_changed_sources_and_lineage` |
| 5.2 | `generated.by` required within `generated`; an actor | REQUIRED | every EIH write sets it (`write_produced`, `approve`, `human_edit`); proposers cannot set it (stripped in `propose`) | `test_okf.py::test_proposed_trust_fields_are_ignored`, `::test_reviewer_edit_makes_reviewer_the_author` |
| 5.2 | `generated.at` = last meaningful change | rule | the producer keeps `generated.at` when nothing changed | `test_okf_producer_sync.py::test_produced_bundle_is_conformant_and_rerun_is_idempotent` |
| 5.2 | `verified` is a list of `{by, at}` events, independent of `generated` | rule | approval and human edits append a `human:` event; a rewrite drops the old events (they verified other text) | `test_okf.py::test_proposal_does_not_touch_bundle_until_approved` |
| 5.2, 11 | A bare `verified` mapping is a one-element list | MUST | `normalize_verified` | `test_okf.py::test_trust_tiers_and_bare_verified_mapping` |
| 5.3 | Trust tier from `verified` only: unverified / machine-confirmed / human-reviewed | rule | `trust_tier()` | `test_okf.py::test_trust_tiers_and_bare_verified_mapping` |
| 5.3, 11 | A concept without trust frontmatter is not rejected | MUST NOT | `validate` | `test_okf.py::test_minimal_concept_with_only_type_is_conformant` |
| 5.4 | `status` draft / stable / deprecated; absent ⇒ stable | rule | `OKFDocument.status`; deprecation proposals keep the concept | `test_okf.py::test_staleness_and_lifecycle_defaults`, `::test_deprecation_keeps_concept_and_marks_status` |
| 5.5 | Stale when `now >= stale_after` | rule | `is_stale()`; STALE flag in the navigator brief and UI; C47 stale report | `test_okf.py::test_staleness_and_lifecycle_defaults`, `test_okf_spec_coverage.py::test_stale_report_covers_stale_after_changed_sources_and_lineage` |
| 6.1 | Absolute (`/…`) and relative links | rule | `OKFBundle.resolve_link` | `test_okf.py::test_absolute_and_relative_links_resolve` |
| 6.1 | Links are directed, untyped edges | rule | `concept_edges`; Neo4j `OKF_LINKS_TO` (`knowledge/okf/sync.py`); visualizer | `test_okf.py::test_search_neighbours_types_tags` |
| 6.1 | Broken links are tolerated (not-yet-written knowledge) | MUST | reported in `conformance().broken_links`, never an error | `test_okf.py::test_broken_links_are_reported_not_rejected` |
| 6.1 | A link escaping the bundle root is never followed | (EIH rule) | `resolve_link` returns `None`; navigator and writers refuse paths outside the root | `test_okf.py::test_link_escaping_bundle_is_broken`, `test_okf_navigator.py` |
| 6.2 | Path-valued fields accept a URL, `/bundle-path` or a relative path | rule | consumer: shown and kept. Producer: **known deviation (decided)**, repo-relative `sources` paths, see [Known deviations](#known-deviations-decided) | — |
| 6.3 | `references/` convention | convention | read like any directory; EIH writes none | `test_okf.py::test_external_google_bundles_are_consumed` (crypto_bitcoin has `references/`) |
| 7 | Actors: `<producer>/<version>`, `human:<id>`, `process:<id>` | rule | `is_valid_actor`; EIH actors `eih_okf_producer/0.1`, `eih_agent/<model>`, `eih_enrichment/<model>`, `eih_okf_refresh/0.1`, `process:eih-okf-sync` | `test_okf.py::test_actor_convention` |
| 7 | `human:` prefix for hand-authored or human-confirmed content | MUST | `human_edit` and `approve` require `human:<id>` (API pattern `^human:`); a reviewer's edit makes the reviewer the author | `test_okf.py::test_agent_cannot_approve_and_human_cannot_propose`, `::test_reviewer_edit_makes_reviewer_the_author`, `test_api/test_okf_api.py::test_human_edit_create_conflict_and_actor_validation` |
| 8 | `index.md` may appear in any directory (progressive disclosure) | MAY | `regenerate_indexes` writes one in every directory holding concepts, after every producer run, approval and human edit | `test_okf_spec_coverage.py::test_every_directory_has_an_index_listing_all_its_children` |
| 8 | No frontmatter in `index.md`, except `okf_version` in the root one | rule | `_check_index` (an error, §11.3) | `test_okf.py::test_index_regeneration_is_conformant_and_declares_version` |
| 8 | Body: headings grouping `* [Title](url) - description` entries | rule | sections by type plus `# Directories` | `test_okf_spec_coverage.py::test_every_directory_has_an_index_listing_all_its_children` |
| 8 | Entries include the linked concept's description | SHOULD | C47: description, else the first sentence of the body; modules without a docstring get an AST summary; directories get count, types and example entries | `test_okf_spec_coverage.py::test_index_summaries_by_type_with_ast_fallback_and_directory_breakdown`, `::test_description_less_concepts_get_their_first_body_sentence` |
| 8 | Producers may generate indexes; consumers may synthesize one when absent | MAY | generated (above); the navigator builds a file listing for a directory without an index; `index_gaps()` reports missing or incomplete indexes as soft guidance | `test_okf_navigator.py`, `test_okf_spec_coverage.py::test_index_gaps_are_reported_but_never_make_a_bundle_non_conformant`, `::test_google_samples_have_complete_indexes` |
| 9 | `log.md` at any level, date-grouped, newest first | MAY | `OKFBundle.append_log` | `test_okf.py::test_log_entries_newest_first` |
| 9 | Date headings are `YYYY-MM-DD` | MUST | `append_log` writes ISO dates; `_check_log` reports others as errors | `test_okf.py::test_log_entries_newest_first` |
| 9 | Leading bold word (`**Update**`, …) | convention | `**Update**`, `**Check**`, `**Creation**`, `**Deprecation**` | `test_okf_spec_coverage.py::test_every_producer_run_and_approval_appends_a_dated_log_entry` |
| 10.1–10.2 | Attested Computation is its own concept; `runtime` required for this type; `parameters`, `computation`, `executor`, `attester` | REQUIRED (`runtime`) | read, shown, kept on round-trip; a missing `runtime` is a warning (consumer side). EIH produces no computations | `test_okf.py::test_external_bundle_trust_and_computation_fields` |
| 10.3 | The agent may only supply parameter values; it must not author or edit the computation | MUST NOT | **C47:** `collaboration.py` `_refuse_computation_edit`: agent proposals cannot create an Attested Computation, change a contract key or the `# Computation` section, or change a concept's type to or from it. Deprecation and other edits stay allowed; people write computations directly | `test_okf_spec_coverage.py::test_agents_cannot_author_or_edit_a_computation`, `::test_agents_may_still_describe_or_deprecate_a_computation` |
| 10.5 | Discover, load, parameterize, execute, attest, gate | informative | **not implemented**, see below | — |
| 11.1–3 | Conformant: parseable frontmatter, non-empty `type`, reserved files follow §8/§9 | rule | `OKFBundle.conformance()`; `python -m scripts.okf_produce validate PATH` | `test_okf.py::test_non_conformant_files_reported_not_dropped`, `::test_index_regeneration_is_conformant_and_declares_version`, `::test_log_entries_newest_first` |
| 11 | Missing optional families are not rejected | MUST NOT | as §5.3 | `test_okf.py::test_minimal_concept_with_only_type_is_conformant` |
| 11 | Trust tiers and staleness derived only from the specified fields | SHOULD | `trust_tier()` reads `verified` only; the STALE flag reads `stale_after` only. The C47 report's "source changed" findings are labelled separately and never set STALE | `test_okf.py::test_trust_tiers_and_bare_verified_mapping`, `test_okf_spec_coverage.py::test_stale_report_covers_stale_after_changed_sources_and_lineage` |
| 11 | Surface, not silently drop, a failing attestation | SHOULD | not applicable: EIH runs no attestations and never claims one passed | — |
| 11 | Not rejected for missing optional fields, unknown types or keys, broken links, missing `index.md` | MUST NOT | `conformance()` makes none of these an error; non-conformant files are reported, not dropped | `test_okf.py::test_broken_links_are_reported_not_rejected`, `::test_non_conformant_files_reported_not_dropped`, `test_okf_spec_coverage.py::test_index_gaps_are_reported_but_never_make_a_bundle_non_conformant` |
| 12 | `okf_version: "0.2"` in the root `index.md` | MAY | `regenerate_indexes(declare_version=True)` | `test_okf.py::test_index_regeneration_is_conformant_and_declares_version` |
| 12 | An unknown declared version is consumed best-effort | SHOULD | a warning in the conformance report, never a refusal | `test_okf.py::test_index_regeneration_is_conformant_and_declares_version` |
| 13.1 | `timestamp` superseded by `generated.at`; fall back to it | MAY | `OKFDocument.generated_at` falls back; a warning suggests `generated.at` | `test_okf.py::test_v01_timestamp_fallback` |
| 13.1 | Read `sources`; may parse a legacy `# Citations` list | SHOULD / MAY | `sources` read and shown; `# Citations` stays body text (not parsed) | — |

## log.md: which writes are logged (task item 3)

| Write path | log.md entry | Where | Test |
|---|---|---|---|
| Producer run | **every run**, also one that changed nothing (`**Check**: … wrote 0 concepts (N unchanged)`). Before C47 only a run that wrote something was logged | `producer.py` `produce_eih_bundle` | `test_okf_spec_coverage.py::test_every_producer_run_and_approval_appends_a_dated_log_entry` |
| Approval of a proposal (agent, enrichment, refresh) | `**Creation**` / `**Update**` / `**Deprecation**`, with proposer and approver | `collaboration.py` `approve` | same test; `test_okf_enrichment.py::test_enrichment_run_never_writes_log_md` |
| Direct human edit | `**Creation**` / `**Update**`, with the editor | `collaboration.py` `human_edit` | same test |
| Enrichment run | **none, by decision** (below) | `enrichment.py` writes no bundle file | `test_okf_enrichment.py::test_enrichment_run_never_writes_log_md`, `::test_draft_cite_check_propose_approve_and_producer_rerun` (bundle byte-identical) |
| Rejection, conflict, refresh request | none (the bundle does not change); recorded in the audit trail | `collaboration.py` `_audit` | `test_okf.py::test_reject_needs_reason_and_leaves_bundle` |

**Decision (Avaneesh, 2026-11-29): enrichment runs do NOT write `log.md`.** Enriched concepts reach
`log.md` only through the normal human approval entry. Reason: §9 says `log.md` records changes to the
bundle, and an enrichment run changes nothing in it. It only files proposals, and most of them may
be rejected. The run itself is recorded outside the bundle: the run report in
`okf_bundles/.eih_state/<bundle>/enrichment_runs/` and the audit trail.

## Tooling that matches Google's reference (not spec requirements)

| Google reference | EIH | Where |
|---|---|---|
| Producer (one concept per entity) | deterministic producer from the pinned wave-1 code, the API contract and project docs | `knowledge/okf/producer.py` |
| Enrichment agent (second LLM pass with citations) | two-pass enrichment, deterministic citation checker, proposals only (C46) | `knowledge/okf/enrichment.py` |
| Static visualizer | `python -m scripts.okf_produce visualize --bundle eih --out okf_eih.html`: one HTML file, concept graph, click to read, no backend, CSP `default-src 'none'`, bundle text escaped and set with `textContent` only (C47) | `knowledge/okf/visualize.py`; `test_okf_spec_coverage.py::test_visualizer_is_self_contained_and_makes_no_network_calls`, `::test_visualizer_embeds_the_bundle_as_escaped_json` |
| Agents navigate the bundle | navigator index → concept → link (C44) | `knowledge/okf/navigator.py` |

EIH additions with no spec counterpart: the bundle snapshot (`snapshot`, below) and the staleness
report (`stale`, below).

## Bundle as code and staleness (task items 5 and 6)

- `python -m scripts.okf_produce snapshot --bundle eih` writes
  `experiments/results/okf/<date>/bundle_snapshot.json`: the content hash (sha256 over the concept
  files sorted by id; `index.md`/`log.md` are derived and not included), the concept count, types,
  writers, trust tiers, `machine_id` and the EIH commit. It never overwrites a different hash for
  the same day. The file is versioned (`.gitignore` exception); the bundle stays gitignored.
  **A System E+OKF run refuses to start unless a snapshot with the manifest's bundle hash exists**
  (`M5BenchmarkRunner.okf_preflight`), and the preflight result names the snapshot file, so every
  such run cites it. (`knowledge/okf/snapshot.py`; `test_okf_spec_coverage.py::test_snapshot_records_hash_and_count_and_never_overwrites`,
  `test_experiments/test_system_e_okf.py::test_preflight_refuses_a_changed_bundle_or_model`.)
- `python -m scripts.okf_produce stale --bundle eih`, `GET /okf/bundles/{bundle}/stale` and the
  Knowledge page overview list concepts past `stale_after`, or whose source changed after their
  `generated.at`: a project file (git commit time, or modification time when uncommitted), a
  code module whose repository checkout is now at another commit with that file changed, or a
  source concept rewritten later. A missing local source is also reported. Each row says the next step:
  producer re-run (its own unreviewed text), a person (re-verify or edit), or a **refresh proposal**.
  The refresh proposal is for a `Project Document` that mirrors one file: `POST …/stale/{id}/refresh`
  files an `update` proposal as `eih_okf_refresh/0.1` (no model) with the file's current text. It
  writes nothing until a person approves it. (`knowledge/okf/staleness.py`;
  `test_okf_spec_coverage.py::test_stale_report_*`, `::test_refresh_proposal_is_a_proposal_only`,
  `test_api/test_okf_api.py::test_stale_report_and_refresh_proposal`.)

## Known deviations (decided)

**Decision (Avaneesh, 2026-11-29, WORK_PLAN C48): both stay as they are.** Neither is a MUST. They
are written down here so that anyone reading an exported EIH bundle knows how to interpret them.

| Deviation | Spec | What EIH does instead | Why it stays |
|---|---|---|---|
| **Inline citations, not footnotes** | §4.2, §5.1: per-claim attribution uses a Markdown footnote whose label is a `sources[].id` | Approved enrichment text ends each sentence with an inline tag `[src:<repo>/<path>#L<a>-L<b>]` (C46). The same refs are listed in `sources` (`id: src-<n>`, `resource` = the GitHub URL at the pinned SHA with the line range, `title` = the ref) and in a `# Sources` section. The join key between a sentence and its `sources` entry is the ref text, not a footnote label. Footnotes in imported bundles show as Markdown text but are not resolved to `sources` entries in the UI | The deterministic citation checker verifies exactly this form (the file exists at the pinned SHA; the lines are inside the file and inside an excerpt the model was shown). With one form, the text in the bundle is the text that was checked. A consumer that only knows the spec still finds every source in `sources` and can read the tags as plain text |
| **Repo-relative `sources` paths** | §6.2: a relative path is relative to the concept's location | `Project Document`, `API Endpoint` and `Repository` concepts name their source relative to the **EIH repository root** (`docs/okf.md`, `docs/api/openapi-v1.json`, `datasets/registry.yaml`). `Python Module` concepts are not affected: their `resource` and `sources` are absolute GitHub URLs at the pinned commit | The repository is private, so a GitHub URL would not resolve for most readers either. Changing the form would rewrite every such concept and change the bundle hash, for no gain. The staleness report (`knowledge/okf/staleness.py`) reads these paths as EIH-root-relative on purpose. A consumer outside EIH should treat them as scope descriptors (§5.1), not as paths to follow |

## Not implemented

| What | Level | Why |
|---|---|---|
| Executing Attested Computations: execute, attest, gate (§10.5) | informative | Needs each runtime (BigQuery, dbt, …) and the attester's code; §12 defers the receipt/verdict formats and the attester ABI. EIH reads, shows and validates computations, and §10.3 is enforced for its agents (`docs/okf.md` §6) |
| Legacy `# Citations` parsing (§13.1) | MAY | It stays readable body text; no EIH bundle uses it |
| Conventional `# Examples` / `# Schema` in produced concepts (§4.2) | SHOULD, "when applicable" | EIH's produced concepts are modules, endpoints and documents, not data assets with columns; examples would need text the producer cannot derive deterministically |
| Credibility signals produced by EIH (§5.1) | optional | EIH has no usage data for its sources; it does not invent any |
