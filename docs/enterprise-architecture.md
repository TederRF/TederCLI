# antenna-cli enterprise architecture

Status: design proposal, December 2026, **under review**. Extends
[industry-cli-plan.md](industry-cli-plan.md), which defines the single-user product
(validation gates, manifests, type packs, project file). This document adds the multi-user,
networked, key-managed and agent-integrated layer, and defines what "fully finished" means.

> **Review status (December 2026).** An independent review found the overall structure sound
> (modular monolith, pull-based Windows workers, Postgres) but the specifics below must be
> corrected before implementation. Sections of this document that conflict with these
> corrections are superseded by them.
>
> 1. **Student cannot back shared workers.** The Ansys Student page states educational use
>    only, local solve only, and no command-line analysis. A server topology needs a
>    commercial HFSS license. The code must refuse to register a Student worker with a server.
> 2. **A lease is not a lock.** A partitioned worker can keep solving after its lease expires.
>    Use a per-job attempt counter as a fencing token on every state and artifact write, a
>    worker-side self-fence, and attempt-keyed artifacts. Delivery is at-least-once with
>    effectively-once commit.
> 3. **License accounting needs more than a counter.** Allocate a feature vector all or
>    nothing, reconcile with the license server on a timer (as Slurm does), handle external
>    checkouts and orphans after a crash, and requeue "no license" errors without counting an
>    attempt.
> 4. **The hash chain alone is not tamper-evident.** Write events to an outbox, chain and
>    batch them in one writer, sign Merkle roots with a key held in a KMS, and anchor the
>    checkpoints in an Object Lock (compliance mode) bucket. The log then proves integrity
>    only up to the last checkpoint.
> 5. **MCP details are out of date.** The 2026-07-28 revision is stateless. It requires
>    protected-resource metadata (RFC 9728) and audience binding (RFC 8707), deprecates
>    dynamic client registration, and moves long-running work to the tasks extension.
> 6. **Path A can still leak data.** Tool results reach the user's model provider. Gate results
>    server-side by project `data_class` and an approval claim in the token.
> 7. **The OpenCode reviewer agent is not read-only** unless MCP mutate tools are also denied.
>    Use a read-scoped server entry plus server-side enforcement.
> 8. **The local MCP server needs path confinement.** It currently accepts arbitrary paths.
> 9. **Process cleanup must not kill by PID alone.** Use a Windows job object per attempt,
>    record process creation time, and choose an OS-assigned port.
> 10. **Webhooks** should follow the Standard Webhooks spec. **GPL solver plugins** run only as
>     separate processes. **"Measured" evidence** is a scoped validation record, not an
>     automatic upgrade of a design.
>
> Smallest enterprise-credible first release: identity, projects, runs, scheduler and audit.
> The built-in LLM assist, SCIM, direct SAML, PROV and RO-Crate are deferred.

## 0. Scope, interpretations and decisions needed

Some of the request is ambiguous. These interpretations drive the design. Confirm or correct
them before implementation (section 17).

| Term in the request | Interpretation used here |
|---|---|
| Enterprise | Multi-user and multi-project use inside an organization, with SSO, roles, audit, retention and supportable operations. A local single-user mode stays first-class. |
| BYOK | Two separate things. (1) Bring your own **LLM provider key** for optional AI assistance. (2) Bring your own **HFSS license** (the organization's license server). Neither key nor license is ever held by the vendor. |
| OpenCode integration | OpenCode (the open-source terminal coding agent) can drive antenna-cli through MCP and project agent files. OpenCode holds its own LLM key, so this path needs no key custody from us. |
| API | A versioned HTTP API (OpenAPI) for projects, designs, runs, measurements, metrics and webhooks, used by the CLI, MCP server, SDK, CI and OpenCode. |
| Project measures | Both: (a) **measurement data** (VNA S-parameters, chamber patterns) attached to a project and compared with simulation, and (b) **project metrics** (pass rates, convergence quality, solver time, license usage, cost). |
| Fully finished product | A release meeting the acceptance criteria in section 16, not a feature list. |

Hard constraint to resolve first: the Ansys Student page
(https://ansys.synopsys.com/academic/students/ansys-electronics-desktop-student) states that
free student downloads are "for educational use only and may only be used for self-learning,
student instruction, student projects, and student demonstrations". It also lists "local solve
only" and "command line analysis initialization not supported". The full license text (EULA)
could not be loaded, so confirm the terms with Ansys or your license holder. An enterprise or
shared deployment therefore needs a commercial HFSS license on the solver workers. The
architecture supports Student (single user, local use) and licensed HFSS through the same
engine interface, records the license mode in every run manifest, and must reject a Student
worker at registration with a server.

## 1. Design principles

1. **The deterministic core decides; AI never does.** Pass/fail, convergence, physics checks
   and acceptance come from the validation gates. An LLM can propose a spec or explain a
   result. It cannot mark anything as passing, and its output enters through the same
   schema validation as human input.
2. **Local first, server optional.** `antenna` works fully offline on one machine today. The
   server adds sharing, scale and governance. The CLI is a client of the same application
   layer in both modes, so behavior does not diverge.
3. **Solver capacity is the scarce resource.** HFSS needs a Windows host and a license seat.
   The architecture is built around leasing, queueing, metering and protecting that capacity.
4. **Pull, not push, for workers.** Solver workers make outbound connections to the control
   plane. No inbound ports on engineering workstations or license hosts.
5. **Keys stay where they are used.** Secrets never enter manifests, logs, artifacts, error
   payloads or MCP tool results. Workers that run HFSS never receive LLM keys.
6. **Evidence over assertion.** Every number shown to a user or agent carries its source run,
   gate status and evidence level (simulated, measured, analytic, not run).
7. **Modular monolith first.** One deployable control plane with clear module boundaries, plus
   solver workers. Microservices are not justified at this scale and would add failure modes.

## 2. System context

```
  Engineers        CI pipelines        OpenCode / other MCP agents      Other tools (PLM, Jira)
     |                  |                          |                           ^
   antenna CLI     Python SDK / REST         MCP (stdio or HTTP)           webhooks
     |                  |                          |                           |
     +------------------+-------------+------------+---------------------------+
                                      |
                          +-----------v------------+
                          |   Control plane (API)  |--- OIDC / SAML IdP (SSO)
                          +-----------+------------+--- KMS / secrets manager
                                      |
        +-----------------+-----------+-----------+------------------+
        |                 |                       |                  |
   PostgreSQL        Object storage          Job queue / lease    Observability
   (metadata,        (artifacts, S3-          (DB-backed)         (OTel, logs)
    audit)            compatible)                  |
                                                   | outbound pull
                                  +----------------v----------------+
                                  | Solver workers (Windows)        |
                                  | antenna worker -> PyAEDT -> HFSS|
                                  | license server (customer-owned) |
                                  +---------------------------------+
```

Component view (source: [enterprise-architecture.svg](enterprise-architecture.svg)):

![antenna-cli enterprise architecture](enterprise-architecture.png)

## 3. Deployment topologies

| Topology | Who | Components | Notes |
|---|---|---|---|
| **L1 Local** | One engineer, student, open-source work | CLI, SQLite, local files, local HFSS, optional MCP stdio | Exists today. No server, no network. Works with Student. |
| **L2 Team** | A team sharing 1 to 5 solver machines | Control plane + Postgres + filesystem or MinIO + N workers | One Docker Compose or Windows service bundle. Needs commercial HFSS for shared use. |
| **L3 Enterprise** | Multiple teams, SSO, audit, retention | L2 plus OIDC/SAML, KMS, S3, HA Postgres, Kubernetes or VM scale set for the control plane, worker pools per site | Windows solver workers stay on VMs or physical hosts. |
| **L4 Air-gapped** | Defense, regulated sites | L3 with offline install bundle, local model endpoint for assist, no outbound calls | Same artifacts. LLM assist disabled or pointed at an on-prem endpoint. |

Control-plane code is identical across L2 to L4. L1 uses the same domain and application
layers behind in-process adapters instead of HTTP.

## 4. Component architecture

### 4.1 Layers and modules

```
interfaces/   cli  |  rest api  |  mcp  |  sdk  |  webhooks
app/          use-case services (the only entry to domain logic)
domain/       spec, design, type packs, kb, synthesis, drc, metrics, gates, manifest, optimizer
ports/        EnginePort  StorePort  ArtifactPort  QueuePort  SecretsPort  LLMPort  IdentityPort  ClockPort
adapters/     hfss  fake  sqlite  postgres  fs  s3  db-queue  keyring  vault  oidc  llm-gateway
```

Rules enforced by an import-linter check in CI:

- `domain` imports nothing from `interfaces`, `app`, `adapters`, PyAEDT, FastAPI or an LLM SDK.
- `interfaces` call only `app` services, never adapters.
- No adapter imports another adapter.

### 4.2 Control plane modules

| Module | Responsibility |
|---|---|
| `identity` | OIDC/SAML login, API tokens, service accounts, role resolution, tenant context |
| `projects` | Organizations, projects, members, design revisions, tags, retention policy |
| `designs` | Spec and design CRUD, type-pack resolution, DRC, mesh estimate, previews |
| `runs` | Run lifecycle, manifests, validation reports, artifact index, replay |
| `scheduler` | Queue, priorities, leases, worker capacity, license seat accounting, fair-share |
| `measurements` | Measurement ingestion, instrument metadata, comparison, uncertainty |
| `metrics` | Project KPIs, solver and license usage, cost allocation, trend queries |
| `secrets` | Provider configuration, key references, encryption, rotation, access policy |
| `assist` | Optional LLM features through the LLM gateway (section 9) |
| `audit` | Append-only, hash-chained audit events and export |
| `webhooks` | Event delivery with signatures and retries |
| `admin` | Quotas, retention jobs, health, worker registry, feature flags |

### 4.3 Solver worker

A worker is the existing `antenna worker` plus a registration and lease loop. It owns one
AEDT session at a time, keeps the current safeguards (process isolation, ownership file,
cancel/timeout, one writer per project, Student or licensed flags), and adds:

- Registration with capabilities: OS, AEDT version, PyAEDT version, license mode
  (`student`, `commercial`), cores, memory, site, and supported engines.
- A **lease**: the worker claims a job, renews the lease on a heartbeat, and the scheduler
  reclaims the job if the lease expires (crash recovery). A lease is a timeout, not a lock, so
  every write carries a fencing token (`job_id`, `attempt`) and the worker kills its own solve
  if it cannot renew in time.
- Artifact upload through pre-signed URLs or the API, with SHA-256 verification.
- A local run directory outside OneDrive-synced paths, enforced by `doctor`.
- No inbound listener. No access to LLM keys. Secrets it needs (license server address) come
  from its own local configuration, not from job payloads.

### 4.4 Scheduler

- Queue backed by Postgres (`SELECT ... FOR UPDATE SKIP LOCKED`). No separate broker in L2/L3,
  which removes a component to secure and operate. A broker can replace it behind `QueuePort`
  if throughput requires.
- States: `queued -> leased -> running -> done | failed | cancelled | expired`. Every
  transition is a database transaction that also writes an audit event.
- Placement rules: required AEDT version, license mode, site, minimum cores, and a tenant
  quota. A job requiring commercial licensing never lands on a Student worker.
- Priorities and fair share per project and per tenant, with a hard cap on concurrent seats.
- Retry policy: retry transient launch or connection failures with bounded backoff and the
  same job id. Never retry a deterministic solve or validation failure.
- Idempotency: `Idempotency-Key` header on every create call. A repeated key returns the
  original job.

## 5. Data model

Core entities (all carry `tenant_id`, `created_at`, `created_by`, and soft-delete only
through the retention job):

| Entity | Key fields | Notes |
|---|---|---|
| Organization / Tenant | id, name, region, data class, retention policy | Row-level isolation by tenant id |
| Project | id, name, requirement (spec), phase, owner, tags | A project holds designs, runs and measurements |
| Design revision | id, project, parent, design hash, family, params, author | Immutable. A change creates a new revision |
| Run | id, revision, kind (simulate, tune, validate, replay), state, manifest id | Immutable result after completion |
| Manifest | run id, tool and solver versions, license mode, spec hash, design hash, artifacts with hashes | Defined in industry-cli-plan.md section 3.4 |
| Validation report | run id, gates, checks, overall, warnings | Never edited; a re-evaluation is a new report |
| Artifact | run id, path, sha256, bytes, media type, retention class | Stored in object storage |
| Measurement | id, project, revision, instrument, calibration, setup, files, uncertainty | Section 10 |
| Comparison | simulation run, measurement, metrics, verdict | Section 10 |
| Worker | id, capabilities, state, last heartbeat, site | Section 4.3 |
| Provider config | id, tenant or user scope, provider, endpoint, key reference, allowed models, budget | Never stores key plaintext |
| Audit event | seq, time, actor, action, target, outcome, prev hash, hash | Hash chain, append-only |
| Metric sample | project, name, value, time, labels | Derived and queryable |

Storage layout for artifacts: `tenant/project/revision/run/<artifact>`. Large solver
projects (`.aedt`, field data) have a retention class distinct from the small, always-kept
manifest, S-parameter and report files.

## 6. API design

Style: REST over HTTPS, JSON, OpenAPI 3.1 generated from the same Pydantic models the CLI
uses. Long operations are asynchronous jobs. A Python SDK and the CLI in server mode are thin
clients of this API.

| Area | Representative endpoints |
|---|---|
| Auth | `POST /v1/auth/token`, OIDC callback, `GET /v1/me` |
| Projects | `GET/POST /v1/projects`, `GET/PATCH /v1/projects/{id}`, `GET /v1/projects/{id}/metrics` |
| Designs | `POST /v1/projects/{id}/designs`, `POST /v1/designs/{id}/validate`, `GET /v1/designs/{id}/preview` |
| Knowledge | `GET /v1/kb/types`, `GET /v1/kb/types/{id}`, `POST /v1/recommend` |
| Runs | `POST /v1/runs`, `GET /v1/runs/{id}`, `GET /v1/runs/{id}/manifest`, `.../validation`, `.../artifacts`, `POST /v1/runs/{id}/cancel`, `POST /v1/runs/{id}/replay` |
| Streaming | `GET /v1/runs/{id}/events` (server-sent events with cursor), `GET /v1/runs/{id}/logs` |
| Measurements | `POST /v1/projects/{id}/measurements`, `POST /v1/comparisons` |
| Export | `POST /v1/runs/{id}/export/fab`, `.../report` |
| Workers | `POST /v1/workers/register`, `POST /v1/workers/{id}/lease`, heartbeat and result endpoints (worker credentials only) |
| Admin | tenants, quotas, retention, audit export, provider configs |
| Webhooks | `POST /v1/webhooks`, delivery log |

Conventions:

- Errors use RFC 9457 problem details with `type`, `title`, `status`, `detail`, and the
  existing `exit_code` and `subcode` as extension members, so CLI exit codes and HTTP errors
  map one to one.
- Cursor pagination, `ETag` and `If-Match` for updates, `Idempotency-Key` for creates.
- Rate limits per token with `Retry-After`. Request size limits on uploads.
- API versioned in the path (`/v1`). Additive changes keep the version. Breaking changes
  need `/v2` and a published sunset date of at least 6 months.
- Webhook payloads are signed with HMAC-SHA256 and include an event id for deduplication.
  Event types: `run.completed`, `run.failed`, `validation.failed`, `measurement.added`,
  `comparison.completed`, `worker.offline`, `quota.exceeded`.
- Every response that reports a result includes `evidence_level` and `gate_summary`, so a
  consumer cannot present an unvalidated number as final.

## 7. Identity, access and tenancy

| Capability | Design |
|---|---|
| Authentication | OIDC for people (authorization code with PKCE). SAML as an adapter for enterprises that require it. Service accounts for CI with scoped, expiring tokens. |
| Authorization | Role-based with project-level grants. Policy checks live in `app`, not in route handlers. |
| Roles | `viewer` (read results), `engineer` (create designs, run simulations), `lead` (approve, export, manage members), `measurement-engineer` (upload and compare measurements), `admin` (tenant settings, retention, providers), `auditor` (read-only plus audit export), `worker` (machine identity). |
| Tenancy | Tenant id on every row and object path. Postgres row-level security enforced in the database, not only in code. Separate object-storage prefixes, optionally separate buckets and KMS keys per tenant. |
| Tokens | Personal access tokens carry scopes (`read`, `simulate`, `export`, `measure`, `admin`). Short-lived by default. Revocable. Shown once. |
| Provisioning | SCIM user and group sync is a planned adapter, not part of the first release. |
| Sessions | Short access tokens, refresh rotation, per-device revocation, audit of every sign-in. |

## 8. Secrets and BYOK

### 8.1 What is a secret here

1. LLM provider keys (BYOK for AI assist).
2. HFSS license server address and any license credentials (BYO license).
3. Webhook signing secrets, API tokens, database and storage credentials.

### 8.2 Secrets architecture

```
SecretsPort
  |- keyring adapter   (L1: Windows Credential Manager through the OS keyring)
  |- env adapter       (CI: {env:NAME} references, read-only)
  |- vault adapter     (L2/L3: HashiCorp Vault, Azure Key Vault, AWS Secrets Manager, GCP Secret Manager)
  `- kms envelope      (L3: database stores ciphertext; data key wrapped by tenant KMS key)
```

Rules:

- Configuration stores a **reference** (`secret://tenant/openai-prod`), never the value.
- Values are decrypted in memory only at the moment of use, by the component that needs
  them. Solver workers cannot request LLM keys. The LLM gateway cannot request license data.
- Redaction is enforced centrally: a log filter and an error-serializer strip anything that
  matches a registered secret or a known key pattern before output.
- Key rotation without downtime: provider configs support two active key versions. Rotation
  and revocation are audited. A revoked key fails closed.
- Per-key controls: allowed models, monthly token or cost budget, allowed project scope, and
  an optional approved-endpoint list (for example a company gateway or an on-prem model).
- Customer-managed encryption keys (BYOK in the cloud-storage sense) are supported at L3 for
  the database and object storage through the KMS adapter. This is separate from LLM keys.

### 8.3 Two ways AI can be used, with different key custody

| Path | Who calls the model | Who holds the key | Our liability |
|---|---|---|---|
| **A. External agent** (OpenCode, other MCP clients) | The agent product | The user's agent configuration (for OpenCode, its own credential store) | None: antenna-cli never sees the key. Recommended default. |
| **B. Built-in assist** (`antenna assist`, optional) | The `assist` module through the LLM gateway | `SecretsPort` (keyring, env, or vault) | Key custody, data-egress policy and cost controls are our responsibility. |

Ship path A first. Path B is optional and disabled by default in L3 and L4 until an
administrator enables it with an approved provider.

### 8.4 LLM gateway (path B only)

- Single egress point for model calls. Provider adapters for any OpenAI-compatible endpoint
  (which covers hosted models and local servers), plus provider-specific adapters where
  needed.
- Policy: allow-listed endpoints and models, per-user and per-project budgets, request
  timeout, maximum tokens, and a kill switch.
- Data minimization: only the fields needed for the task are sent. Geometry files,
  measurement data and manifests are excluded unless the project policy allows them. A
  `data_class` on a project (`public`, `internal`, `confidential`, `export-controlled`) can
  forbid all egress.
- Every call logs provider, model, token counts, cost estimate, project and user, but not
  prompt or response bodies by default. Storing bodies is an explicit, audited setting.
- Prompt-injection posture: file contents, KB text and tool results are passed as data.
  Model output is parsed into typed requests (`Spec`, `Plan`) and validated. Free text is
  never executed as a command.

### 8.5 Assist features (path B scope)

| Feature | Output | Control |
|---|---|---|
| Natural-language requirement to `antenna.yaml` | A `Spec` draft shown as a diff for approval | Schema validation, human confirms |
| Failure explanation | Plain-language summary of a validation report | Reads the report only, cannot change it |
| Report drafting | Narrative sections of a report | Numbers are inserted from the manifest, not generated |
| Candidate suggestion | Ranked types with reasons | Recommender result remains the source of truth |

Not in scope: an LLM that edits geometry, changes thresholds, overrides a gate, or approves
a design.

## 9. OpenCode integration

OpenCode connects to MCP servers over stdio (local) or Streamable HTTP (remote, with OAuth)
and loads reusable agents and rules from project files. Configuration details below follow
the current OpenCode documentation (MCP servers: https://github.com/anomalyco/opencode/blob/dev/services/site/src/docs/content/mcp-servers.mdx,
agents: https://opencode.ai/docs/agents/). The OpenCode config schema has changed between
major versions (the current docs place servers under `mcp.servers`), so the installer must
detect the installed version and write the matching shape.

### 9.1 Integration surfaces

| Surface | Mode | Purpose |
|---|---|---|
| Local MCP server (`antenna mcp`) | stdio, L1 | Agent drives the local CLI and local HFSS. No network, no auth. |
| Remote MCP server (`https://<host>/mcp`) | Streamable HTTP with OAuth 2.1 and PKCE, L2/L3 | Agent works against the team server with the user's identity and roles. |
| Agent files | `.opencode/agents/antenna-*.md` | Preconfigured subagents: `antenna-designer`, `antenna-reviewer` (read-only), `antenna-measure`. |
| Project rules | `AGENTS.md` fragment | Fixed instructions: use the CLI/MCP, never invent S11 values, quote gate status, never edit validation output. |
| Custom commands | `.opencode/commands/*.md` | `/antenna-new`, `/antenna-run`, `/antenna-validate`, `/antenna-compare`. |
| Installer | `antenna agent install opencode` | Writes the files above after showing a diff and asking for confirmation. |

Example local configuration the installer would write (shape per current docs; verify
against the installed version):

```jsonc
{
  "$schema": "https://opencode.ai/config.json",
  "mcp": {
    "servers": {
      "antenna": {
        "type": "local",
        "command": ["antenna", "mcp"],
        "environment": { "ANTENNA_HOME": "{env:ANTENNA_HOME}" }
      }
    }
  }
}
```

Remote team server:

```jsonc
{
  "mcp": {
    "servers": {
      "antenna-team": {
        "type": "remote",
        "url": "https://antenna.example.com/mcp"
      }
    }
  }
}
```

Remote servers use OAuth by default in OpenCode, so the control plane must expose
OAuth authorization-server metadata and support PKCE. Credentials are then held by
OpenCode outside the project configuration. No antenna-cli secret is written to a project
file; headers that need a token use `{env:NAME}` references.

Example reviewer agent (`.opencode/agents/antenna-reviewer.md`), read-only by permission:

```md
---
description: Reviews antenna runs and validation reports without changing anything
mode: subagent
permissions:
  - action: edit
    resource: "*"
    effect: deny
  - action: shell
    resource: "*"
    effect: deny
---
Use the antenna MCP tools to read runs and validation reports. Report every failed or
not_run gate by id. Quote measured and expected values from the report. Never state that a
design works unless overall is "pass" and the evidence level is "simulated" or "measured".
```

### 9.2 MCP tool policy

MCP tools use model context, so the tool set stays small and typed. Tools are grouped by
risk, and the server enforces the policy regardless of what the agent requests.

| Class | Tools (examples) | Rule |
|---|---|---|
| Read | `kb_show`, `recommend`, `runs_list`, `run_show`, `validation_show`, `metrics_get` | Always allowed for authorized roles |
| Plan | `design_new`, `design_validate`, `synth` | No solver, no cost. Allowed for `engineer`. |
| Simulate | `sim_submit`, `tune_start`, `compare` | Requires `engineer`. Subject to quota and seat limits. Returns a job id immediately. |
| Mutate | `export_fab`, `measurement_add`, `project_update` | Requires the matching role. Large or destructive actions return a confirmation token that a human must approve in the CLI or UI. |
| Admin | provider config, retention, worker management | Not exposed over MCP. |

Tool results include `evidence_level`, `gate_summary` and `run_id` so an agent has the
facts it must quote. Tool descriptions are static and versioned. User or file content never
becomes part of a tool description.

### 9.3 Failure modes to design against

- An agent reports a design as working because it read a number but not the gate status.
  Mitigation: validation summary is attached to every result, and the reviewer agent and
  rules require quoting it.
- Prompt injection through an imported image, SVG, Touchstone comment or KB text.
  Mitigation: data/instruction separation, restricted parsers, no tool that executes
  arbitrary shell content from data.
- Runaway solver use. Mitigation: per-token and per-project quotas, seat limits, and a
  confirmation token for batches above a threshold.

## 10. Project measurements and comparison

Goal: tie fabricated hardware back to the simulation that predicted it, with traceable
uncertainty. This implements Gate 4 of the validation framework.

### 10.1 Ingestion

| Input | Format | Parser |
|---|---|---|
| VNA S-parameters | Touchstone `.s1p`, `.s2p` | scikit-rf (BSD) or the existing reader, with passivity and reciprocity checks |
| Antenna pattern | CSV or instrument export | Importer plugins per chamber format, normalized to theta/phi grids |
| Efficiency, gain | CSV with method (substitution, gain transfer) | Typed record, method recorded |
| Setup metadata | YAML form | Instrument model and serial, calibration kit and date, connector, cable, de-embedding, fixture photo reference, operator, date, ambient conditions |

Every measurement is immutable and linked to a **design revision**. A measurement without a
revision link is rejected, because it cannot be compared honestly.

### 10.2 Comparison method

- Align frequency grids by interpolation. Report both the raw and aligned values.
- Metrics: resonance frequency error, -10 dB bandwidth difference, minimum S11 difference,
  RMS S11 error in dB over the band, and optionally the Feature Selective Validation
  figure of merit. State which are reported and which were not run.
- Optional time-domain gating to remove the connector, recorded in the comparison.
- Uncertainty: the measurement's uncertainty budget (calibration, repeatability, connector)
  is attached. A difference smaller than the combined uncertainty is reported as consistent,
  not as a match.
- Output: `comparison.json`, plots, and an `evidence_level: measured` upgrade for the
  revision only when thresholds defined in the project are met.

### 10.3 Project metrics (KPIs)

Computed from runs and stored as metric samples. Available through the API, CLI
(`antenna projects metrics`), and webhooks.

| Metric | Meaning |
|---|---|
| First-pass success rate | Share of designs meeting spec in the first real solve |
| Iterations to spec | Solves needed per design, by type |
| Convergence quality | Distribution of final delta S, share capped by the mesh limit |
| Validation outcome mix | pass, warn, fail and not_run by gate |
| Simulation-to-measurement error | Resonance and S11 error by type and by substrate |
| Solver time and seat usage | Wall time, queue wait, license seat-hours per project |
| Cost allocation | Seat-hours and optional LLM spend per project |
| Reproducibility | Share of runs whose replay matches artifact hashes |

## 11. Security and compliance

| Area | Control |
|---|---|
| Transport | TLS 1.2+ everywhere. Mutual TLS or signed tokens for workers. |
| At rest | Database and object-store encryption. Customer-managed keys at L3. |
| Isolation | Row-level security by tenant. Separate worker pools per tenant where required. |
| Input handling | Strict parsers for SVG, images, Touchstone and YAML. Size and complexity limits. Safe YAML only. Path confinement. |
| Plugins | Allow-list per tenant, version pinned, run in a subprocess, capability declarations, plugin name and version in each manifest. Entry points are not a sandbox, and the docs say so. |
| Supply chain | SBOM (CycloneDX) per release, hash-locked dependencies, vulnerability scanning, trusted publishing and Sigstore signing, SLSA provenance. |
| Audit | Hash-chained append-only log of sign-ins, role changes, key and provider changes, project access, exports, deletions and admin actions. Export to a SIEM. |
| Data classification | Project `data_class` controls egress (assist, webhooks, exports) and storage region. `export-controlled` blocks external LLM calls and cross-region storage. |
| Retention | Policies per artifact class. Legal hold. Manifests and reports outlive bulky solver files. |
| Vulnerability handling | SECURITY.md process, advisory feed, supported-version policy. |
| Privacy | No telemetry by default. Optional, documented, and disabled in L4. |
| Compliance posture | Design to support SOC 2 and ISO 27001 style controls. This design does not claim certification. Tool-qualification evidence (for example for safety-related use) is a customer-facing validation report built from the regression suite, not a certification. |

Export control: some antenna designs may be controlled. The tool provides `data_class`
policy and egress blocking. It does not decide classification, and legal review stays with
the customer.

## 12. Reliability and operations

| Topic | Design |
|---|---|
| Availability targets (L3) | API 99.5% monthly, scheduler recovery under 2 minutes, no job lost on control-plane restart |
| Recovery | Postgres PITR backups, object-store versioning, documented restore drill, RPO 15 minutes, RTO 4 hours for L3 |
| Worker failure | Lease expiry reclaims the job. A run interrupted mid-solve is marked `interrupted` and may be retried as a new attempt linked to the original. |
| Observability | OpenTelemetry traces and metrics, structured JSON logs with run id and tenant id, dashboards for queue depth, wait time, seat utilization, failure classes |
| Health | `/healthz`, `/readyz`, worker heartbeat, `antenna doctor --server` |
| Upgrades | Versioned database migrations tested from every released schema, rolling control-plane updates, worker version gating by minimum protocol version |
| Capacity | Scheduler reports seat utilization and projected queue time. Admin alerts at configurable thresholds. |

## 13. Technology choices

| Concern | Choice | Reason |
|---|---|---|
| Language | Python 3.12+ | Existing code, PyAEDT |
| API framework | FastAPI with Pydantic v2 | Reuses existing models, generates OpenAPI |
| Database | PostgreSQL (L2+), SQLite (L1) | Row-level security, `SKIP LOCKED` queue, PITR |
| Queue | Postgres-backed behind `QueuePort` | Fewer moving parts |
| Object storage | Filesystem (L1), S3-compatible (L2+) | MinIO, S3, Azure Blob adapters |
| Auth | OIDC (authlib or equivalent), SAML adapter | Standard |
| Secrets | OS keyring (L1), Vault or cloud secret managers (L2+) | Reference-based |
| Telemetry | OpenTelemetry | Vendor neutral |
| Packaging | Wheel via pipx, Docker image for control plane, Windows service installer for workers | Matches deployment |
| Docs | MkDocs Material, generated reference from OpenAPI and CLI | Already declared |

These are proposals. The ports isolate each choice, so substitutions do not change domain
code.

## 14. Extensibility

- **Type packs:** the six-part contract from industry-cli-plan.md section 3.3, loaded as
  plugins, listed in manifests.
- **Engine adapters:** HFSS and fake today. An adapter implements `EnginePort` and declares
  capabilities, so the scheduler places jobs correctly. Additional solvers can be added later
  as optional subprocess adapters, subject to license review.
- **Instrument importers:** plugin interface for chamber and VNA formats.
- **Webhooks and SDK:** the supported integration points for PLM, issue trackers and CI.
  No integration is hardcoded into the core.
- **Report templates:** Jinja2 templates with a versioned context schema.

## 15. Migration from the current codebase

Existing modules map onto the layers without a rewrite:

| Current | Becomes |
|---|---|
| `cli.py`, `mcp_server.py` | `interfaces/cli`, `interfaces/mcp` (thin) |
| `service.py` | `app/` use-case services |
| `schemas/models.py`, `design.py`, `drc.py`, `mesh.py`, `synth/`, `analysis/metrics.py` | `domain/` |
| `engine/hfss.py`, `engine/aedt_session.py`, `engine/hfss_runner.py` | `adapters/hfss/` (split by responsibility) |
| `store/db.py` | `adapters/sqlite` first, then `adapters/postgres` behind `StorePort` |
| `jobs/worker.py` | Local scheduler adapter, then the lease-based worker |
| `families/`, `kb/` | `families/<type>/` type packs and a schema-validated KB |

Order of work: introduce ports and move `service.py` behind them (no behavior change),
then add the validation and manifest layers from the single-user plan, then the server.

## 16. Delivery plan and definition of done

The enterprise layers build on phases A to E of industry-cli-plan.md. Phases G to K are
new. Do not start a phase until the previous exit gate is met.

| Phase | Deliverables | Exit gate |
|---|---|---|
| **A to E** | As in industry-cli-plan.md (trust, real-HFSS regression, optimizer and SDK, workflow, release engineering) | Single-user 1.0 passes its gates |
| **G Ports and server core** | Ports, Postgres and object-store adapters, API service, tenancy with row-level security, OIDC login, audit chain, OpenAPI, CLI server mode | Same project runs through CLI local mode and server mode with identical manifests and validation reports |
| **H Scheduler and workers** | Lease-based queue, worker registration and capabilities, seat accounting, quotas, crash recovery, artifact upload | Killing a worker or the control plane mid-solve loses no job; seat limits never exceeded under load test |
| **I Secrets and BYOK** | `SecretsPort` adapters, provider configs, redaction, key rotation, budgets, LLM gateway, `antenna assist` | A key in logs, errors, manifests, artifacts and MCP output is never found by an automated scan test; revoked key fails closed |
| **J Agent integration** | Remote MCP with OAuth, tool-risk policy, `antenna agent install opencode`, agent and command files, confirmation tokens | Fresh OpenCode install completes the tutorial through MCP; reviewer agent cannot modify anything; injection test corpus produces no tool misuse |
| **K Measurements and metrics** | Measurement ingestion, comparison, uncertainty, project KPIs, webhooks, report templates | One real fabricated board compared end to end with published error and uncertainty |
| **L Hardening and GA** | Load and soak tests, pen test, backup and restore drill, SBOM and signing, docs site, support matrix, upgrade guides | All items in the finished-product checklist |

### Finished-product checklist

- [ ] One command from an empty project to a validated, reproducible real-HFSS result, in
      local and server modes.
- [ ] No unconverged, fake, or physically inconsistent result can be reported as passing,
      through the CLI, API, MCP or an AI agent.
- [ ] SSO login, role-based access, tenant isolation verified by tests, and an exportable
      audit log.
- [ ] Solver workers lease jobs, survive crashes, respect license seats, and never run a job
      on an incompatible license mode.
- [ ] BYOK for LLM and for HFSS license works; no secret appears in any output; rotation and
      revocation are tested.
- [ ] OpenCode integration installs with one command, works over local and remote MCP, and
      is covered by automated tests against the supported OpenCode versions.
- [ ] Measurements attach to design revisions, compare with uncertainty, and appear in
      project metrics.
- [ ] Versioned REST API, JSON Schemas, exit codes and webhooks with a deprecation policy.
- [ ] Signed releases with SBOM and provenance, upgrade-tested migrations, backup and
      restore drill passed.
- [ ] Documentation covers install per topology, administration, security, API, plugin SDK,
      troubleshooting by sub-code, and a support matrix.
- [ ] Evidence level is visible on every result: simulated, measured, analytic or not run.

## 17. Decisions and inputs needed

1. **Licensing.** Confirm the Ansys terms for your intended use. Enterprise use needs a
   commercial HFSS license on the workers. Who owns the license server and how many seats?
2. **BYOK meaning.** Is it LLM keys, HFSS license, customer-managed encryption keys, or all
   three? This document covers all three.
3. **AI path.** Ship external-agent integration only (path A), or also built-in assist
   (path B)? Path A is lower risk and recommended for the first release.
4. **Hosting.** On-premises, a single cloud, or both? Solver workers need Windows hosts with
   HFSS installed either way.
5. **Identity.** Which identity provider (Entra ID, Okta, Keycloak, other), and is SAML
   required?
6. **Project measures.** Confirm that "measures" means measurement data plus project KPIs.
   Which instruments and file formats are in use?
7. **Compliance targets.** Is SOC 2, ISO 27001, or a customer-specific audit expected, and is
   any work export-controlled?
8. **Scale.** Expected users, concurrent solves, and projects per year, to size the
   scheduler and storage.
9. **Support model.** Who operates the control plane and responds to security reports?

## 18. Sources

- OpenCode MCP servers documentation: https://github.com/anomalyco/opencode/blob/dev/services/site/src/docs/content/mcp-servers.mdx
- OpenCode agents documentation: https://opencode.ai/docs/agents/
- OpenCode providers and credential storage (secondary summaries of `/connect` and
  `auth.json`): https://opencode.ai/ar/docs/providers/
- Standards referenced: RFC 9457 (problem details), OAuth 2.1 with PKCE, OpenID Connect,
  CycloneDX, SLSA, Sigstore, OpenTelemetry, W3C PROV, RO-Crate. See the research summary in
  the project conversation for links and verification status.
- HFSS Student licensing terms: not verified. Read the Ansys EULA directly.
