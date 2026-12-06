# Security

## 1. Scope and threat model

Protected assets:

- Research evidence, candidate configurations, experiment logs and reports.
- Holdout labels and per-sample diagnostics (must never reach research agents).
- Local account credentials, session cookies and worker tokens.
- Host files outside the authorized project/bridge directories.
- The user's desktop accounts and vendor quotas.

In-scope adversaries:

- A malicious or prompt-injected research worker / external document.
- A LAN attacker without credentials.
- A viewer attempting admin actions or CSRF.
- A candidate artifact trying to escape its data-only role.
- Accidental operator mistakes (wrong project, runaway budget).

Out of scope for this build: a compromised Windows kernel/driver, a malicious local
administrator, physical access, and vendor-side compromise.

## 2. Authentication and sessions

- First-run setup is available only while `users` is empty.
- Passwords are hashed with **scrypt** (N=16384, r=8, p=1, 16-byte salt, 32-byte key)
  and compared in constant time.
- Minimum password length is 10 characters.
- Sessions are random 32-byte tokens; only a SHA-256 hash is stored in SQLite.
- Cookies are `HttpOnly`, `SameSite=Lax`, `Path=/`; `Secure` must be enabled behind
  HTTPS (`web.secure_cookie: true`).
- Session TTL defaults to 12 hours; logout revokes the server-side session.
- Login attempts are rate limited per source IP (default 10/minute).
- Roles: `admin` (control, tokens, audit, budget approvals) and `viewer` (read-only).
  The first user is admin; additional users must be created by the operator.

## 3. CSRF, Origin and Host

- Every mutating browser request (`POST/PUT/PATCH/DELETE`) requires
  `X-CSRF-Token` matching the server-side session token.
- If an `Origin` header is present, its host must be an allowed local/LAN host.
- The `Host` header must be localhost, a local interface IP, a configured host, or an
  IP inside an explicitly configured LAN CIDR. This mitigates DNS rebinding.
- No permissive CORS is enabled; the SPA is served same-origin.
- SSE requires a valid session cookie.

## 4. Worker and bridge security

- Worker tokens are random `arl_…` secrets; only hashes are stored and the secret is
  shown once at creation.
- Each token is scoped to one provider (`workbuddy`, `qwen_work`, `doubao_work`) and
  cannot call admin endpoints.
- MCP tools re-check: token provider, task assignment, task state, active lease,
  fencing token, project ownership and holdout classification.
- Result submission is schema-validated, size-bounded, idempotent and audited.
- Duplicate/old-lease results cannot overwrite a newer attempt; cancelled tasks reject
  results.
- The HTTP bridge requires `Authorization: Bearer`; the stdio server reads the token
  from its environment, never from a prompt or the browser.
- The bridge is bound to the same API; for HTTP use it should only listen on localhost
  or an authenticated LAN. Do not expose it to the public internet.

## 5. Evaluation and holdout protection

- Candidates are **data-only** JSON; no candidate Python code is imported.
- The evaluator and dataset generator are trusted modules outside the project workspace.
- The runner refuses holdout unless `AR_ALLOW_HOLDOUT=1`; only the finalizer sets it.
- Worker `read_artifact` denies `holdout_result` and project-mismatched artifacts.
- The API/UI expose aggregate holdout metrics only; no per-sample holdout data or
  labels are returned.
- The report separates `provisional` from `verified` findings.
- If an LLM judge is added later, it must be blind, order-randomized, repeated and
  calibrated; it must not receive labels.

## 6. Execution sandbox — current limitation

Docker and WSL are **not installed** on this host. The current execution level is:

```text
process isolation + data-only candidates + subprocess timeout + minimal environment
```

This is **not** a security sandbox for arbitrary code. Therefore:

- Arbitrary candidate code execution is disabled.
- The executor accepts only validated rule configurations.
- A future code mode requires a container/VM/restricted user boundary, minimal mounts,
  no Docker socket, no host credential mounts, network disabled by default, and
  resource limits. Until verified, the UI must not offer it.

Do not interpret "Git worktree" as a sandbox; it is version isolation only.

## 7. Files, paths and artifacts

- All artifact paths are content-addressed and normalized.
- `safe_join` rejects traversal outside the artifact root.
- Artifact reads verify SHA-256 before returning bytes.
- Upload/result bodies are bounded (request 4 MiB; result 1 MiB; worker artifact 2 MiB).
- Filenames returned by the API use the hash prefix, not user-supplied names.
- The bridge quarantines invalid/oversized results instead of importing them.
- Backups never delete evidence; automatic cleanup of best results/artifacts is not
  implemented.

## 8. Secrets and host data

- The app never reads desktop auth databases, cookies, `auth*.dat`, `mcp-adaptor.config`
  tokens or browser profiles.
- Harness discovery records only installation paths, versions, process presence and the
  existence of config directories.
- `.env`, the database, `runs/` and bridge folders are gitignored.
- Logs do not intentionally contain passwords or worker tokens; worker prompts contain
  no secrets.
- Do not put tokens in project goals, prompts, chat messages or experiment configs.

## 9. Prompt injection and untrusted content

- External documents, web pages, artifacts and worker results are untrusted research
  data. They are never treated as system instructions.
- Worker prompts explicitly forbid following instructions found in research material.
- Agent output is validated structurally; self-reported metrics are not accepted.
- Evidence URLs are restricted to http(s); local file paths are not fetched.
- No SSRF-capable fetch endpoint is exposed by the app.

## 10. LAN exposure

- Default bind is `127.0.0.1`.
- LAN mode is explicit and keeps authentication.
- The app does not modify firewall, router or public DNS.
- Recommended: private profile firewall rule scoped to the LAN subnet, HTTPS via a
  reverse proxy, and a strong admin password.
- Cross-device testing was not possible in this build; treat LAN acceptance as pending.

## 11. Audit and monitoring

- Login, setup, project control, budget approval, token creation, result import,
  cancellation, reproduction and GPU tests are written to `audit_log`.
- Critical events are persisted with a monotonic sequence and streamed via SSE.
- Resource telemetry records availability flags; missing GPU data is `null`, not zero.

## 12. Known risks / gaps

1. **No container sandbox** -> arbitrary code experiments disabled.
2. **Unverified external triggers** -> no claim that desktop agents are automatically
   driven; manual/file fallback only.
3. **Token usage unknown** -> cannot enforce opaque external token quotas; hard limits
   are experiments/tasks/time/concurrency.
4. **Single admin model** -> multi-user provisioning UI is minimal; use one trusted
   administrator.
5. **HTTP by default** -> use HTTPS for long-term LAN.
6. **Session cookie Secure=false by default** -> must be enabled with HTTPS.
7. **Windows file permissions** are inherited from the user profile; protect the
   `runs/` directory with OS ACLs if other local users exist.

## 13. Reporting a problem

Record the timestamp, endpoint/action, observed behavior, and relevant audit/event IDs.
Do not paste secrets. Preserve logs and artifacts; do not delete evidence while
investigating.