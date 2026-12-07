# Intelligent Research Spec Import V3 — Delivery Report

Date: 2026-12-06
Project: `D:\Auto Research\auto-research`

## 1. Actual changed files

### New backend modules

- `src/auto_research/research/spec_import/__init__.py`
- `src/auto_research/research/spec_import/structure.py` — Markdown AST structure parser
- `src/auto_research/research/spec_import/extract.py` — deterministic field extraction
- `src/auto_research/research/spec_import/config_files.py` — structured config parsing
- `src/auto_research/research/spec_import/provenance.py` — field registry / provenance / path utilities
- `src/auto_research/research/spec_import/merge.py` — priority merge / conflicts / normalization / diff
- `src/auto_research/research/spec_import/validate.py` — schema + semantic validation
- `src/auto_research/research/spec_import/resolve.py` — missing fields / preparation tasks
- `src/auto_research/research/spec_import/security.py` — untrusted-input scanner
- `src/auto_research/research/spec_import/semantic.py` — verified-Harness semantic parser
- `src/auto_research/research/spec_import/service.py` — persisted import state machine / review / confirm
- `src/auto_research/api/routes_import.py` — spec-import API

### Modified backend / data

- `src/auto_research/db.py` — schema v4, `import_spec_jobs`, indexes
- `src/auto_research/api/app.py` — register import router
- `src/auto_research/bridge/service.py` — `research_spec_parser` role (file is ignored by `.gitignore:17 bridge/`; change exists on disk)
- `src/auto_research/research/schema.py` — additive dataset/resource fields
- `src/auto_research/api/routes_builder.py` — existing builder integration (old import endpoints retained)
- `pyproject.toml` — add `markdown-it-py>=3.0`

### New frontend

- `web/src/components/builder/ImportWorkbench.tsx` — upload-first, progress, dual-pane, field review, review sections
- `web/src/types.ts` — import job / provenance / review types
- `web/src/pages/ProjectBuilder.tsx` — import mode uses the workbench; confirm fills the wizard
- `web/src/styles.css` — import workbench styles

### Tests / fixtures / docs

- `tests/test_spec_import.py` — 10 new tests
- `projects/video_editing/program.md` — reconstructed acceptance fixture
- `docs/SPEC_IMPORT_V3.md`
- `docs/SPEC_IMPORT_V3_REPORT.md` (this file)
- `docs/ARCHITECTURE.md` — module map / import state machine / schema v4
- `docs/RESEARCH_BUILDER.md` — V3 addendum
- `docs/TEST_REPORT.md` — section 14
- `docs/USAGE_zh.md` — section 13
- `docs/screenshots/import-00-start.png` … `import-07-project-protocol.png`
- `docs/screenshots/import-browser-errors.json` (empty array)

## 2. Architecture adjustment

```text
Markdown upload
  -> DocumentStructureParser (markdown-it-py AST)
  -> SemanticFieldExtractor (deterministic)
  -> optional Harness semantic task (verified transport + explicit data-transfer consent)
  -> ResearchSchemaMapper (field registry / aliases)
  -> ConfigurationMerger (priority + conflict detection)
  -> ResearchSpecValidator (schema + semantic)
  -> MissingFieldResolver (optional/inferable/preparation/confirm)
  -> ImportReviewService (persisted state, provenance, review payload)
  -> Confirm -> project protocol + source/import_report/field_provenance + canonical docs
```

The import state machine is persisted independently of the project state:
`UPLOADED → PARSING → EXTRACTING → SEMANTIC_ANALYZING → MERGING → VALIDATING →
REVIEW_REQUIRED → CONFIRMED`, plus `PARTIAL_SUCCESS / BLOCKED / FAILED / CANCELLED`.
Stale running jobs are resumed from the database after a refresh/restart.

## 3. Database migration

- Backup before migration: `runs/backups/auto_research-20261206-220614.db`
  (`quick_check=ok`).
- Live DB after migration: `schema_version=4`, `import_spec_jobs` exists.
- Existing data preserved: 3 projects, 1 user (checked after restart).
- Migration is additive/idempotent; no existing project row was rewritten.

## 4. Markdown parsing test result

`pytest` result: **50 passed, 1 warning** (40 pre-existing + 10 new), exit code 0.
New tests cover:

- Markdown AST: headings 1-6, paragraphs, ordered/unordered lists, tables,
  fenced YAML/JSON, front matter, line ranges;
- arbitrary section order and Chinese/English/mixed aliases;
- full video-editing protocol extraction;
- 0-100 metric scale and 0.5 absolute threshold preserved;
- structured file priority and conflict detection;
- missing fields classified without blocking the draft;
- prompt injection, dangerous code, path traversal, unsafe YAML detection;
- invalid Harness JSON rejected;
- API end-to-end upload → review → confirm → documents;
- re-import diff with locked confirmed fields;
- bad upload rejection and no-command-execution guarantee.

## 5. Harness integration test result

The production registry has verified MCP transports (workbuddy / qwen_work /
doubao_work). The isolated acceptance data dir used for screenshots did not copy
those verification records and explicitly disabled external transfer, so that
run records:

```json
{
  "status": "blocked",
  "blocked_code": "DATA_TRANSFER_NOT_AUTHORIZED",
  "reason": "未授权向外部 Harness 发送研究文档；确定性解析继续。"
}
```

The deterministic pipeline completed and produced the full draft. The UI exposes
`重试 Harness 语义解析` and the API validates real task results with Pydantic when
a verified provider exists. No semantic result was fabricated. A real semantic
round-trip still requires a user-side task claim and was not exercised in this
session.

## 6. Field extraction accuracy (video fixture)

| Field | Extracted | Source |
| --- | --- | --- |
| project_name | AutoResearch-001：视频剪辑素材选择与时间线优化 | H1 |
| research_type | algorithm_optimization | front matter |
| research_question | 联合优化素材选择与镜头排序…… | 研究问题 |
| dataset_type | synthetic | 数据集 table |
| dataset_size | 120（建议值） | 数据集 table |
| dev / validation / holdout | 72 / 24 / 24 | 数据集 table |
| baseline | Greedy Algorithm（script，待实现） | Baseline |
| evaluator | command.custom（独立确定性评估器，待实现） | 评估协议 |
| primary_metric | quality_score | 评估协议 |
| range / unit | 0-100 / 分 | 评估协议 |
| direction | maximize | 评估协议 |
| minimum_improvement | 0.5 absolute | 评估协议 |
| target_improvement | 5 | 评估协议 |
| weights | 25/20/15/15/10/10/5 % | 指标权重 table |
| experiment budget | 12 | 资源预算 |
| wall time | 1 hour | 资源预算 |
| preparation | 30 min（建议值） | 资源预算 |
| branches | 2 | 资源预算 |
| timeout | 180 s（建议值） | 资源预算 |
| stagnation | 4 | 资源预算 |
| GPU | 0 MiB / concurrency 0 / cpu_only | 资源预算 |
| Harness | workbuddy / qwen_work / doubao_work | 资源预算 |
| token budget | MISSING (not invented) | — |
| deliverables | 11 items | 最终交付物 |

Provenance: **109 fields — 58 explicit, 19 derived, 1 inferred, 11 default,
20 missing, 0 conflicts**. Validation: **0 errors, 5 warnings, 1 preparation issue**.
Preparation tasks: dataset generator, baseline, evaluator.

The parser is generic: table/attribute/list extraction and section aliases are
not keyed to this file. A separate test uses arbitrary headings (`Goal`,
`研究问题`, `dataset`, `Evaluation`) and passes.

## 7. Video protocol actual import result

Real service chain (isolated validation data dir, same code as the LAN service):

- state `PARTIAL_SUCCESS` → `CONFIRMED`;
- protocol filled with the values above;
- `source/program.md` preserves the original Markdown;
- `import_report.json` and `field_provenance.json` generated;
- 9 canonical documents regenerated from the confirmed protocol;
- no project row was overwritten during the import; confirm moved the project to
  `DESIGNING`.

## 8. Auto-filled page screenshots

- `docs/screenshots/import-00-start.png` — import mode upload-first start
- `docs/screenshots/import-01-upload.png` — Markdown selected
- `docs/screenshots/import-02-review.png` — progress + field review (default pending)
- `docs/screenshots/import-03-source-highlight.png` — field → original line highlight
- `docs/screenshots/import-04-review-required.png` — confirmation items
- `docs/screenshots/import-05-preparation.png` — preparation plan
- `docs/screenshots/import-06-autofilled-protocol.png` — filled protocol wizard
- `docs/screenshots/import-07-project-protocol.png` — project protocol view

Browser console/page errors: **none** (`import-browser-errors.json` = `[]`).

## 9. Security test result

Detected and **not executed**:

- prompt injection / role hijacking phrases;
- `rm -rf`, `curl | sh`, `Invoke-Expression`, `os.system`, install/download commands;
- path traversal (`../../`) and absolute paths in extracted path fields;
- unsafe YAML tags;
- executable HTML/script tags;
- probable API keys/tokens/private keys;
- external URLs (recorded, never fetched).

The scanner marks every finding `action_taken: not_executed`; a test verifies a
dangerous `touch` code block does not create the target file.

## 10. Known limitations

- The isolated acceptance data dir had no copied Harness verification, so its
  semantic step is blocked; the production registry does have verified MCP
  transports. A real semantic round-trip has not been exercised in this session.
- Re-import into a frozen protocol returns 409; versioned explicit approval is not
  implemented (safe refusal + diff only).
- Confidence is a heuristic review aid, not calibrated probability.
- Generated formula is labelled `derived` when the source has no explicit formula.
- The original video-editing `program.md` was not found in the repo/workspace, so
  the acceptance fixture was reconstructed from the task brief; replace it with the
  original file to re-run the same generic parser.
- Cross-device Mac acceptance was not repeated this session (no SSH/remote shell);
  the service binds `0.0.0.0:8080` and `http://192.168.1.7:8080/api/health` returns 200.

## 11. Follow-up recommendations

1. Complete one real semantic round-trip through a verified Harness and store its
   evidence in the harness registry.
2. Implement versioned re-import approval for frozen protocols.
3. Add chunked long-document semantic merge with section-level evidence.
4. Add old/new side-by-side diff rendering for conflicted fields.
5. Expand the fixed corpus with English papers, Chinese lab templates, malformed
   Markdown and multi-file configs; track extraction accuracy over time.