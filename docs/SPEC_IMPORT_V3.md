# Intelligent Research Spec Import V3

Status: implemented on 2026-12-06. This document describes the real import
pipeline, its contract, and the limits that remain.

Companion documents: `SPEC.md`, `ARCHITECTURE.md`, `RESEARCH_BUILDER.md`,
`TEST_REPORT.md`.

## 1. Product flow

```text
Upload Markdown
  -> Markdown AST parsing
  -> deterministic field extraction
  -> optional Harness semantic analysis
  -> configuration merge + conflict detection
  -> schema validation + semantic validation
  -> missing-field classification / preparation tasks
  -> field-level review (source highlighting, accept/reject/edit)
  -> confirm research protocol
  -> Research Project Builder (protocol / resources / review / preflight)
```

Import mode no longer asks for the research name, type, question or objectives
before uploading. It creates a draft with a neutral name and lets the document
supply the real values.

## 2. Module map

All new modules live under `src/auto_research/research/spec_import/`:

| Module | Responsibility |
| --- | --- |
| `structure.py` | markdown-it-py AST parser: headings 1-6, paragraphs, ordered/unordered lists, tables, fenced YAML/JSON/other code, block quotes, YAML front matter, line ranges, heading aliases |
| `extract.py` | deterministic extraction of definition, protocol, dataset, baseline, evaluation, resources, stop conditions, deliverables, rules, risks |
| `config_files.py` | safe parsing of `research.yaml`, `evaluation_spec.yaml`, `dataset_manifest.json`, `resource_budget.yaml`, `baseline_spec.*` |
| `provenance.py` | field registry (109 fields), provenance rows, path get/set, priority model |
| `merge.py` | priority merge, conflict detection, metric/dataset/GPU normalization, protocol diff |
| `validate.py` | schema issues plus semantic checks (metric scale, weights, splits, GPU policy, budgets, stop conditions, conflicts) |
| `resolve.py` | missing-field classification and automatic preparation tasks |
| `security.py` | prompt-injection, dangerous code, path traversal, unsafe YAML, secret and external-URL scanning |
| `semantic.py` | real Harness task creation, Pydantic-validated semantic JSON, evidence location |
| `service.py` | persisted import state machine, review payload, field decisions, confirm, re-import diff, export |
| `../../api/routes_import.py` | HTTP API for the above |

The legacy `research/importer.py` and `/api/builder/{pid}/import/*` endpoints
remain for compatibility. New UI uses `/spec-import`.

## 3. Persisted state machine

`import_spec_jobs` stores one row per import version:

```text
UPLOADED -> PARSING -> EXTRACTING -> SEMANTIC_ANALYZING -> MERGING
         -> VALIDATING -> REVIEW_REQUIRED -> CONFIRMED
any non-terminal -> PARTIAL_SUCCESS / BLOCKED / FAILED / CANCELLED
```

Every stage updates `progress_json` before/after it runs. Refreshing the page or
restarting the service resumes from the database; it does not replay a model
call. `PARTIAL_SUCCESS` means the deterministic draft is usable but resources
are missing or the semantic channel is blocked. Import state is independent of
project state, so a failed import cannot delete or corrupt an existing project.

## 4. Field provenance

Each registry field can have one of these source types:

- `EXPLICIT` - literally stated in Markdown or a structured config file;
- `DERIVED` - deterministic computation (unit conversion, split sum, formula);
- `INFERRED` - Harness or deterministic placeholder inference, review required;
- `DEFAULT` - schema default, clearly labelled as not extracted;
- `MISSING` - not provided; never fabricated;
- `CONFLICT` - multiple sources disagree.

Each row contains `field_path`, value, source file, section, line range, source
text, extraction method, confidence (a review aid, not a calibrated
probability), review flag and validation status. Inferred values without a
verbatim source excerpt have `source_line_range = null`; the platform does not
invent a line number.

The review UI shows the raw Markdown with line numbers. Clicking a field
highlights its source range. Fields without problems are hidden behind the
default `待处理` filter; users are not asked to confirm every normal field.

## 5. Merge priority

1. explicit user edit / previous confirmation (`USER_EDIT`, `USER_CONFIRMED`);
2. structured domain file (`research.yaml`, `evaluation_spec.yaml`, ...);
3. explicit Markdown definition;
4. deterministic derivation from Markdown;
5. Agent inference;
6. system default.

Any disagreement between non-default sources is recorded as a conflict. A
conflict on a protected field (research objective, primary metric, metric
weights, evaluation protocol, dataset split, GPU policy, budget cap, safety
constraint) requires review. Lower-priority sources never silently overwrite a
confirmed value. Re-import keeps confirmed fields locked and shows the proposed
change in the diff with `locked: true`.

## 6. Validation

Structural validation reuses `research/schema.py`. Import-specific semantic
checks add:

- primary metric range vs minimum improvement (0-100 stays 0-100; 0.5 points is
  not converted to 0.005);
- direction consistency;
- weighted / component weight sums;
- dataset size vs dev+validation+holdout;
- GPU budget 0 => CPU-only execution and GPU concurrency 0;
- budget and stop-condition sanity (target improvement must exceed the
  acceptance threshold);
- evaluator / baseline executability gaps are downgraded to `preparation`
  issues, so a draft can still be saved and preparation tasks are generated;
- conflicts are surfaced with source text.

Schema errors that are resolvable by preparing a resource are labelled
`preparation_required`; they do not block saving the import draft. Safety and
meaning-changing errors remain hard errors.

## 7. Missing fields

Missing fields are classified as:

- `optional` - safe default, no execution impact;
- `inferable` - deterministic suggestion with `INFERRED`/`DERIVED` label;
- `preparation_required` - dataset generator, baseline implementation,
  evaluator, dependencies, benchmark;
- `user_confirmation_required` - ambiguous metric, license, token budget,
  GPU policy, external transfer, etc.

Preparation tasks are generated automatically, for example:

- synthetic dataset without a runnable generator -> implement generator,
  generate the declared number of samples, record SHA-256 and splits;
- Greedy/script baseline not implemented -> implement baseline and self-test on
  dev;
- custom deterministic evaluator not implemented -> implement protected
  evaluator and small-sample self-test.

These tasks are shown in `preparation_plan`; they do not pretend the resource
already exists.

## 8. Harness semantic parsing

Only a Harness with a **verified** transport (MCP or file handoff) from the
existing broker registry is used. The task role is `research_spec_parser`.
The returned JSON must satisfy `SemanticSpec` (Pydantic); invalid JSON or
unknown research types are rejected and recorded, never applied.

Sending the document to a desktop Harness is an external data transfer and
requires an explicit `allow_external_transfer` flag. Documents containing
probable secrets are always blocked. If no verified Harness exists:

1. deterministic parsing continues;
2. reliable fields are filled;
3. the draft is saved (`PARTIAL_SUCCESS`);
4. the semantic step is marked `blocked` with a concrete reason;
5. the user can retry after the channel is restored.

The production registry has verified MCP transports (workbuddy, qwen_work,
doubao_work). The isolated acceptance data dir used for the screenshots did not
copy those verification records and used `allow_external_transfer=false`, so its
semantic step shows `DATA_TRANSFER_NOT_AUTHORIZED`; no fake semantic result was
produced. A real semantic round-trip still needs a user-side task claim.

## 9. Security

Imported documents are untrusted input. The import pipeline never executes
Markdown code blocks, Shell/Python/JavaScript, Git commands, installers,
downloads, file deletions, permission changes or research start commands. The
scanner flags:

- prompt injection and role hijacking;
- recursive delete / remote script execution / arbitrary code execution;
- path traversal and absolute paths in extracted path fields;
- unsafe YAML tags (`!!python/...`);
- executable HTML/script tags;
- probable API keys, tokens and private keys;
- external URLs (recorded, not fetched).

UI renders raw Markdown as text; there is no `dangerouslySetInnerHTML`.

## 10. API

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/api/research/semantic-status` | verified Harness availability |
| GET | `/api/builder/{pid}/spec-import` | import versions |
| POST | `/api/builder/{pid}/spec-import?sync=true` | upload files and start parsing |
| GET | `/api/builder/{pid}/spec-import/{job_id}` | progress, provenance, review payload |
| PATCH | `/api/builder/{pid}/spec-import/{job_id}/fields` | accept / reject / edit / reset one field |
| POST | `/api/builder/{pid}/spec-import/{job_id}/retry-semantic` | retry semantic parsing |
| POST | `/api/builder/{pid}/spec-import/{job_id}/reparse` | create a new parse version from the same source |
| POST | `/api/builder/{pid}/spec-import/{job_id}/cancel` | cancel a running job |
| POST | `/api/builder/{pid}/spec-import/{job_id}/confirm` | write protocol + artifacts and return the builder |
| GET | `/api/builder/{pid}/spec-import/{job_id}/diff` | current vs proposed diff |
| GET | `/api/builder/{pid}/spec-import/{job_id}/export?format=json\|yaml` | export the reviewed config |

All mutating endpoints require admin authentication and CSRF.

## 11. Generated artifacts

On confirm, the service writes:

- `source/<original file>` - the original Markdown/config, preserved verbatim;
- `import_report.json` - files, semantic status, validation, missing fields,
  conflicts, security, feasibility, protocol hash;
- `field_provenance.json` - all review rows;
- the canonical builder artifacts (`program.md`, `research.yaml`,
  `research_plan.md`, `evaluation_spec.yaml`, `dataset_manifest.json`,
  `baseline_spec.md`, `resource_budget.yaml`, `research_risks.md`,
  `preflight_report.json`) via the existing document generator.

The generated `program.md` never replaces the original: the original lives at
`source/program.md`.

## 12. Acceptance run: video editing program.md

The repository did not contain the original video-editing `program.md`, so an
equivalent acceptance document was reconstructed from the task brief and stored
at `projects/video_editing/program.md`. The importer is not hard-coded to it:
all extraction uses generic AST/table/attribute patterns.

Real service-chain result (isolated validation data dir, same code as the LAN
service):

| Item | Result |
| --- | --- |
| Import state | `PARTIAL_SUCCESS` then `CONFIRMED` |
| Project name | AutoResearch-001：视频剪辑素材选择与时间线优化 |
| Research type | algorithm_optimization |
| Research question | 联合优化素材选择与镜头排序，quality_score 相对 Greedy 提升至少 5 分 |
| Dataset | 合成视频元数据 Benchmark；synthetic；size 120；dev 72 / validation 24 / holdout 24 |
| Dataset generator | `tools/generate_video_benchmark.py` (to be implemented) |
| Baseline | Greedy Algorithm；reference implementation to be built |
| Evaluator | independent deterministic `command.custom`; `evaluator/evaluate.py` (to be implemented) |
| Primary metric | `quality_score`；range 0-100；maximize；min improvement 0.5 absolute；target +5 |
| Component weights | 0.25 / 0.20 / 0.15 / 0.15 / 0.10 / 0.10 / 0.05 |
| Experiment budget | 12 |
| Wall time | 1 hour |
| Preparation budget | 30 minutes (suggested, confirmation required) |
| Branches / timeout / stagnation | 2 / 180 s / 4 |
| GPU | 0 MiB, concurrency 0, CPU-only |
| Harness | WorkBuddy, 千问工作, 豆包工作 (enabled only from document; capabilities still gated by verification registry) |
| Token budget | not provided -> `MISSING`; no invented value |
| Provenance | 109 fields: 58 explicit, 19 derived, 1 inferred, 11 default, 20 missing, 0 conflicts |
| Validation | 0 errors, 5 warnings, 1 preparation issue |
| Preparation tasks | dataset generator, baseline, evaluator |
| Documents | source/program.md, import_report.json, field_provenance.json + 9 canonical artifacts |

Screenshots (validation data dir, headless Edge, no console errors):

- `docs/screenshots/import-00-start.png`
- `docs/screenshots/import-01-upload.png`
- `docs/screenshots/import-02-review.png`
- `docs/screenshots/import-03-source-highlight.png`
- `docs/screenshots/import-04-review-required.png`
- `docs/screenshots/import-05-preparation.png`
- `docs/screenshots/import-06-autofilled-protocol.png`
- `docs/screenshots/import-07-project-protocol.png`

## 13. Known limitations

- The production registry has verified MCP transports for all three desktop
  Harnesses. The isolated acceptance data dir used for screenshots did not copy
  those verification records and intentionally disabled external transfer, so
  its semantic step is `blocked`. A real semantic round-trip still requires a
  user-side task claim and has not been exercised in this session.
- Re-import into a **frozen** protocol is rejected with 409. The spec requires a
  new protocol version with explicit approval; that versioned re-import approval
  workflow is not implemented yet, only the safe refusal + diff view.
- The confidence value is a heuristic label, not a calibrated probability.
- Very large documents (near 1 MB) are parsed synchronously in a background
  thread; there is no chunked cross-section semantic merge.
- The generated `quality_score` formula is derived from extracted weights when
  the document has no explicit formula; the UI labels it `derived`.
- The acceptance fixture is reconstructed because the original video-editing
  `program.md` was not present in the repository or workspace. Replacing it with
  the original file will exercise the same generic parser.
- Cross-device LAN acceptance was not repeated in this session; the service
  binds `0.0.0.0:8080` and was verified through `http://192.168.1.7:8080`.

## 14. Next steps

1. Complete one real MCP/file-handoff semantic round-trip and record its evidence.
2. Implement versioned re-import approval for frozen protocols.
3. Add chunked long-document semantic merge with section-level evidence.
4. Add a proper field-level diff UI with old/new side-by-side values.
5. Add more corpus fixtures and track extraction accuracy over time.

> P0.1 update: the agent-first import path, source consistency checks and the
> scientific-field conflict gate are described in `AGENT_FIRST_IMPORT.md`.
> Agent-first requires separate external-transfer authorization; it is not the
> default mode.