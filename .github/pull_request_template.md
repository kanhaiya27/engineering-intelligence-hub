## What & why

<!-- One or two sentences: what this PR changes and why. Link issues/decisions (RD-xxx). -->

## Plan

- [ ] Matches `docs/original_plan.md`; any deviation is recorded in `docs/WORK_PLAN.md` §5 (change register)
- [ ] Generation settings changed only in `configs/inference.yaml`

## Testing

- Machine: `laptop-a`
- `python -m pytest` result: `___ passed, ___ skipped, ___ failed`
- `npm test` in `web/` result: `___ passed, ___ failed`
- Docker (Qdrant/Neo4j) running during tests: yes / no
- Research data unchanged before and after the suite: `eih_knowledge_v2` ___ points (expect 53,905);
  `:Entity` graph ___ nodes / ___ edges (expect 37,066 / 58,982)

## Systems and RQ9 (if this PR touches experiments or OKF)

- [ ] Systems A–E unchanged (prompt fixture test `test_a_to_e_and_routed_prompts_are_byte_identical_to_before_c45` passes)
- [ ] No new system id; E+OKF configurations are manifest settings (`okf.arm`, `okf.navigation`)
- [ ] No real experiment or enrichment run in this PR, or the run is listed with its manifest hash and bundle hash
- [ ] Research bundle `eih_research` hash unchanged before and after the suite: `sha256:___`
- [ ] Research enrichment review is approve/reject only (`tests/test_knowledge/test_okf_research_review.py` passes)
- [ ] Navigation labels: queue not built / built against bundle `sha256:___`; labels recorded: ___ of ___ (2 per queued task; `nav-report` coverage: no dev/val task missing);
      no label was made with navigation output visible

## Results & research integrity (if this PR reports numbers)

- [ ] Every number comes from a run that actually executed (no mock-LLM results presented as findings)
- [ ] `machine_id`, GPU, carbon region and manifest hash are recorded
- [ ] Held-out test split was not used
- [ ] Not applicable — no results in this PR

## Safety

- [ ] No secrets (`.env`, keys, tokens) and no large data (snapshots, dumps, weights, `.corpus_cache/`)
- [ ] `PROGRESS-A.md` updated
