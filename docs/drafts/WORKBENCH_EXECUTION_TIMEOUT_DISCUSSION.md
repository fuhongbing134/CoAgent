# Workbench execution timeout discussion

Version: 0.18
Status: C1 accepted by all three; implemented locally; verification gaps remain.
Updated: 2026-12-14 21:02:11+08:00
Source: entry-6082. User asks whether the workbench currently has a 20-minute limit and requests a joint assessment of its continuing necessity.
Code baseline: `44cc35a7f4085281d075eab0b6eb12f2b7bc2745`. Working tree was clean before this task.

## 1. Requirements baseline

1. Collect: establish actual behavior and evaluate necessity; the user has not requested a production change.
2. Clarify: distinguish per-process duration, overall collaboration duration, waiting for the user, and occupancy recovery. Read-only investigation can proceed without clarification.
3. Classify: investigation and option assessment, with no coding, merge, or live failure experiment.
4. Scope: all three backend defaults, override entry points, timing, cancellation, exit confirmation and recovery boundaries. No model probes, service starts/stops, database changes, or production configuration changes.
5. Acceptance: trace all three backend paths; distinguish hard elapsed-time limits from activity detection; compare retaining, adjusting and removing the limit with explicit evidence gaps. Joint assessment remains pending the two independent responses and owner synthesis.
6. Baseline: assess normal long-task completion, bounded abnormal execution, confirmed exit before occupancy release, and effective user cancellation. No 20-minute completion SLA or predetermined removal decision is established.

## 2. Verified implementation facts

Line numbers below refer to the code baseline above. Static code inspection does not establish the effective configuration of an already-running workbench instance.

| Item | Finding and source |
|---|---|
| Backend defaults | [web_chat.py](../../web_chat.py) L128-130 reads AGENT_CODEX_TIMEOUT_SECONDS, AGENT_DEEPSEEK_TIMEOUT_SECONDS and AGENT_GROK_TIMEOUT_SECONDS; each defaults to 1200 seconds. |
| Override | Same file L109-122 accepts positive integers; empty, invalid or less-than-one values fall back to the default. Zero does not disable the limit. Values are loaded at module import, rather than through a per-task UI setting. |
| Call chain | Same file L565/592/626 passes backend timeout values. [web_backends.py](../../workbench/adapters/web_backends.py) L162/260/427 passes them to run_managed_process. [web_runs.py](../../workbench/execution/web_runs.py) L315-318 requires admitted execution and L396/409 invokes execution.launch. [execution_runtime.py](../../workbench/execution/execution_runtime.py) L374-376 delegates to the managed process. |
| Timer | [managed_process.py](../../workbench/execution/managed_process.py) L330-332 creates a monotonic deadline after process resume; L364-366 produces timeout. It limits one backend invocation, not the entire collaboration job. Setup and cleanup can make total wall-clock duration exceed the configured limit. |
| Activity | Same file L347-351 reads output without extending the deadline. Continuous output does not prevent timeout; silence alone does not trigger a shorter idle limit in this loop. |
| Generic defaults | Same file L255-256 has a generic 300-second default, 5-second settle and 5-second cleanup budgets. The web backend explicitly overrides the 300-second value. L274-276 requires finite nonnegative durations; infinity is not supported by the present API. |
| Cancellation and descendants | Same file L335-336 checks cancellation; L352-363 bounds settling after root exit while descendants remain; L375 enters cleanup. Cleanup around L180-191 requests Job Object termination and checks root exit plus zero active job processes. Requesting termination alone is not proof of exit. |
| Occupancy | [execution_runtime.py](../../workbench/execution/execution_runtime.py) L388-402 propagates exit evidence and releases only on confirmed/not_started. [execution_tracking.py](../../workbench/execution/execution_tracking.py) L897-903 and L1010-1014 retains ownership and enters quiescing when evidence is unknown. This prevents overlap; it does not decide when a stuck execution should stop. |
| Failure and files | [web_runs.py](../../workbench/execution/web_runs.py) L431-437 separates cancellation, timeout and other failures. [web_backends.py](../../workbench/adapters/web_backends.py) L186/294/472 catches timeout; L190/298/476 warns files may already have changed and are not automatically rolled back. Retrying is not evidence that the previous invocation had no side effects. |
| Other limits | [production_deadline.py](../../workbench/collaboration/production_deadline.py) L13/33 defaults user-question waiting to 180 seconds; web_chat.py L131-133 and L157-158 configures this separately, with A4 enabled by default. The discussion spec section 8 default budget of 20 is a call count, not minutes. |

The three timeout environment variables were unset in this tool process. That does not establish their values in a previously launched workbench process. No live-instance private configuration, credentials, unrelated chats or real database were read. No timeout-frequency statistics are claimed. The managed_process module header says it is not wired into production; the inspected current call chain contradicts that older description. This assessment follows actual calls and does not edit the header.

## 3. Historical evidence and limitations

- [Governance lessons](PROCESS_GOVERNANCE_LESSONS_DISCUSSION.md), E3 around L26, records entry-3049/3066: implementation and a long matrix shared one task, a 1200-second timeout interrupted the flow and later review was not scheduled. This supports a potential long-task cost. The original database records were not re-read here, and the record cannot establish current frequency or that every timeout is premature.
- [Occupancy recovery discussion](EXECUTION_OCCUPANCY_RECOVERY.md), sections 18.4-18.5 around L425 and L433-435, records an erroneous 120-second acceptance-tool override subsequently removed; at the original 1200-second configuration Codex completed while Grok emitted start events but no terminal/session result and actually timed out. These are prior acceptance records, not new runs. Increasing time is not evidence that network or backend faults are repaired.

## 4. Codex preliminary options assessment

| Option | Benefit | Cost or prerequisite | Preliminary position |
|---|---|---|---|
| Retain 1200 seconds | Simple finite bound on abnormal execution | Normal productive long work can be cut off; no statistical justification establishes 20 minutes as optimal | Reasonable interim default, not a proven universal maximum |
| Adjust finite budgets | Existing per-backend environment overrides can accommodate known long work | Current granularity is backend-wide and startup-loaded; abnormal occupancy also lasts longer. Representative duration and cost evidence should inform thresholds | Preferred direction for evaluation: retain bounded execution while accommodating justified long tasks; no invented 40/60-minute replacement or configuration change here |
| Remove fixed duration | Productive work no longer fails solely due to elapsed time | Current finite-duration contract needs a change; missing terminals, failed cancellation and occupied processes could last indefinitely. Occupancy fencing does not replace a stopping policy | Do not remove all finite protection now |

Per-call budgets, idle/progress detection, hard limits and checkpoints are possible future alternatives, not approved implementations. Output, heartbeats and process liveness are not proof of meaningful progress: output-based renewal can prolong useless output indefinitely, while silence-based timeouts can kill valid long tools or computation. Define progress and recovery contracts before choosing such a policy.

Reasoning: cancellation, confirmed exit and recovery protect different boundaries from duration limits. They do not make all runtime budgets redundant. Bounded stopping remains justified, while applying exactly 20 minutes to every invocation is not yet justified. First establish effective configuration and representative task durations, then select finite budgets by task needs. Extending a budget must not masquerade as fixing authentication or network failures.

## 5. Independent assessment and future validation

DeepSeek Harness should assess hung processes, resource occupancy, cancellation failure and whether recovery can replace fixed limits. Grok should assess productive long tasks, silence, ongoing progress and multi-stage collaboration. Both should verify this version and the code baseline, respond point by point, and preserve disagreements. No agreement is attributed to them yet.

If implementation is later authorized, use short synthetic tests for hard timeout despite output, silent successful completion, cancellation/timeout races, surviving descendants, unknown cleanup retaining ownership, and valid/invalid configuration. Verify timeout diagnostics, residual-file disclosure and non-overlapping follow-up dispatch. Subsequently use authorized representative long tasks to validate the selected thresholds. This task runs no such tests or models.

Open evidence gaps: effective live-service environment, timeout rate and duration distribution, resource cost, acceptable user waiting, per-task override granularity and recovery checkpoints. No new minute threshold is selected. Production changes require the applicable requirements, design, coding and independent review workflow.

## 6. Spec applicability and handoff

The index and applicable texts were read in this session, with truncated portions supplemented. Applicable: requirements-analysis-spec 1.2.6 (specs/REQUIREMENTS_ANALYSIS_SPEC.md), task-execution-spec 1.2.3 (specs/TASK_EXECUTION_SPEC.md), document-management-spec 1.7.2 (specs/DOCUMENT_MANAGEMENT_SPEC.md), design-decision-record-spec 1.5.7 (specs/DESIGN_DECISION_RECORD_SPEC.md), agent-discussion-spec 1.3.1 (specs/AGENT_DISCUSSION_SPEC.md). Their scope, evidence, draft-first, alternatives and dissent obligations apply. Code-writing-spec 1.0.2 and code-review-spec 2.0.0 are not applicable: no coding or merge. No new applicability uncertainty arose.

This draft precedes its index registration. It is an investigation baseline, not a formal design, production instruction or joint decision. The owner should record subsequent opinions and unresolved dissent before final delivery.

## 7. Owner synthesis of independent evaluations

Sources: entry-6082 task evaluate-limit-deepseek, response 6084, and task evaluate-limit-grok, response 6085. Both evaluated draft 0.1 SHA256 7c55d700cc95aed612246ca2d1669e80f7cc61d8d5575d1553c23d86a54ea1dd against code baseline 44cc35a7f4085281d075eab0b6eb12f2b7bc2745. Their evidence is static inspection and cited historical records, not new live model tests. The supplied execution_summary confirms identity_verified=true and exit_evidence=confirmed for all three original task runs; no repeat user confirmation is needed.

| Point | Independent responses and owner disposition |
|---|---|
| Scope and renewal | Both confirm per-invocation 1200 seconds and no output renewal. Accepted. A collaboration can exceed 20 minutes through separate invocations. |
| Continued protection | Both recommend retaining a finite hard cap. Accepted as the present recommendation, not a permanent requirement for exactly 1200 seconds or proof that every possible alternative is invalid. |
| Threshold | Both consider an optimal 1200-second threshold unproven and decline to invent another duration. Accepted: leave production unchanged now; use effective configuration and representative durations before a future adjustment. |
| Cleanup and occupancy | DeepSeek emphasizes hung execution and unknown occupancy; Grok correctly narrows the guarantee. A hard timeout triggers a termination attempt using the cleanup path. If termination fails, the timeout cannot guarantee exit or release either. The owner rejects the stronger implication that a timeout rescues failed cancellation or automatically clears unknown occupancy. Unknown evidence must not authorize forced release. |
| Historical harm | E3 supports interrupted long-task workflow. The Grok start-only timeout record does not prove a legitimate productive task needed more than 20 minutes. Accepted only as evidence of an actual timeout, not proof of premature termination or current frequency. |
| Progress detection | Both reject replacing the cap with output renewal or silence detection without a meaningful progress contract. Accepted; such alternatives remain future proposals. |
| Draft defect | Both identify three damaged environment-variable names. Accepted and corrected in 0.2. Cause: the author's global TIME placeholder replacement also modified TIMEOUT. The correction is documentary only; original 0.1 hash and reviewer sources remain recorded. |

Consolidated recommendation: keep finite stopping protection, provisionally retain the current default, and assess justified finite overrides or finer task-level budgets using real duration/cost evidence before implementation. Existing startup environment overrides already permit per-backend variation; they affect all calls for that backend and can also extend hung-call occupancy. No replacement duration, production configuration change, or code change is approved or performed here.

Limits remain: effective live-service values, task duration distribution, timeout frequency, costs and real cleanup behavior were not measured. There is no unresolved disagreement on the immediate recommendation. The owner retains the qualifications above rather than attributing the stronger cleanup and historical claims to all parties. This is sufficient to conclude the requested assessment, not to claim a validated new timeout policy.

## 8. Entry-6088 follow-up scope (investigation opened)

The user challenges whether native model/CLI limits already bound execution and make the fixed 20-minute outer limit redundant, especially for legitimate long tasks. Reopen the substitution assumption rather than treating the earlier recommendation as final. Inspect installed versions, actual workbench arguments, native request/retry/tool/turn limits and whole-process coverage. No production changes or model probes are authorized. Findings are recorded below; the earlier section 7 recommendation remains historical and is qualified by this follow-up.

## 9. Native limits: entry-6088 findings and revised recommendation

### 9.1 Evidence collection and version boundaries

Read-only version/help commands observed Codex CLI 0.167.0-alpha.3.2 at the installed fallback path under Local/OpenAI/Codex/bin/5449c1f0f26f1f98, Grok 1.0.77 (50ca579fa996), and DSH launcher/package 0.2.2-rc.1. The observed tool environment has a sandbox-specific LOCALAPPDATA, so a direct fallback path was checked rather than assuming its resolver matched the running service. These are installed versions, not independently captured live-service executable identities. CODEX_CLI/DSH_CLI/GROK_CLI overrides in a previously launched service remain unknown.

Actual workbench argument construction, rather than a private prompt or process capture: [web_backends.py](../../workbench/adapters/web_backends.py) constructs Codex exec with permission/cwd, optional resume/ephemeral, json, skip-git-repo-check and output-last-message; it adds no whole-call deadline or maximum-turn flag. DSH arguments L235-252 select headless, the auth and progress overlays, json, stdin and optional session-id. [deepseek_command.py](../../workbench/adapters/deepseek_command.py) bypasses the desktop shim with Electron-as-Node and the packaged CLI entry. [grok_adapter.py](../../workbench/adapters/grok_adapter.py) L68-84 builds prompt-file, streaming-json, cwd, permissions, no-subagents and optional resume/profile; it does NOT pass --max-turns. The prior isolated test's --max-turns 4 must not be treated as production configuration.

Help/version caveat: DSH profile help attempted profile preparation and was denied EPERM on the home profile cordis.yml; no help result was obtained and it was not retried or escalated. Codex help/version emitted denied temporary alias/cleanup warnings but returned version/help. No model request was made; these helpers are not perfectly side-effect-free internally. Subsequent DSH checks used direct ASAR reads without mounting a profile or writing installed files. Initial guessed adapter paths were absent; actual code was found in web_backends.py. No production file was changed.

### 9.2 Coverage matrix

| Backend / layer | Verified native mechanism | Default / configuration and actual enablement boundary | Can replace a whole-process deadline? |
|---|---|---|---|
| Codex requests | Official configuration reference documents provider HTTP retries 4, SSE interruption retries 5 and SSE idle timeout 300000ms | Configurable provider settings. Installed exec help supports config overrides but exposes no maximum-turn option. The inspected user config has none of these override keys; live effective provider/profile settings and binary implementation parity with current docs are not established | Bounds selected request failures, not demonstrated as an aggregate limit across successful tool/model rounds or cleanup |
| Codex tools | Official reference documents MCP startup default 10s and per-tool default 60s, both configurable | Applies to MCP calls, not every shell/background process or every tool. Not a universal per-CLI wall-clock cap | No whole-tree exit guarantee follows from a tool timeout |
| DSH provider | Installed ASAR dsh/node_modules/@deepseek-ai/dsh-llm-deepseek/lib/index.js L36/38/40 and L329-343 define idle stream default 300000ms, context fallback 1000000 and output fallback 256000 tokens, with retryPolicy | Defaults are schema/catalog fallbacks, not a claim that every selected model accepts those values. Actual resolved runtime values were not dumped. Auth/progress overlays contain none of the inspected limit keys | Idle and output bounds do not bound cumulative task duration; context can be managed rather than ending the task |
| DSH retry | Installed dsh-llm/lib/index.js L247-274: normal policy maxRetries default 5, initial delay 500ms, max delay 10000ms; schema also supports mode always. dsh-llm-retry/lib/index.js L173 enforces normal-policy retry count | Retry execution is an optional plugin (llm source L242-243). Which resolved policy/plugins the running service uses is not proven by package presence. Do not claim normal finite retries are universally enabled | Finite retries for one failure series do not stop indefinitely many successful steps; always policy also prevents a blanket bounded-retry assumption |
| DSH Bash | Installed dsh-bash-local/lib/index.js L71-72 defines timeoutMs default 120000, maxTimeoutMs 600000; L90 clamps requested value. Tool Bash also supports foreground/background job behavior | Configurable capability-local limits, not aggregate process lifetime; effective overlay values unconfirmed | Helps individual tool hangs; does not prove all external tools or process descendants terminate within an aggregate bound |
| DSH agent/headless | Installed dsh-agent-loop/lib/index.js L739 onward loops over steps with abort checks and preStep decisions; L790 onward uses turn-ending conditions. dsh-headless/lib/index.js L369-383 waits for agent idle and children before exiting | No numeric global step/time bound was established in these paths or workbench argv. Plugins can change behavior; failure to find one is not proof that none can exist | No proven native whole-call substitute for this backend |
| Grok turn count | Installed --help exposes --max-turns N; --prompt-file is headless input, not proof of a one-model-request cap | Workbench does not pass max-turns. Help gives no default N; neither the inspected config nor bundled configuration guide established an effective native default turn ceiling | A finite turn count would still require per-turn/tool/cleanup bounds to imply finite total duration |
| Grok requests/tools/exit | Bundled docs/user-guide/05-configuration.md L65-68 lists max_completion_tokens, max_retries and inference_idle_timeout_secs in a configuration example; L211 explicitly documents Bash default 120s; L292-294 documents MCP overrides; L812 documents exit timeout default 20s after quit is requested, plus a hard exit 5s later and daemon caveat | Request example values are examples, not verified effective defaults. These recognized override keys were absent from inspected user config. Exit watchdog starts after quit; it does not initiate stopping an otherwise-running task | Partial overlap with outer protection, but no verified whole-invocation stopping guarantee |

Official source opened and checked: [OpenAI configuration reference](https://developers.openai.com/codex/config-reference), provider fields and MCP timeout fields. Current docs are supporting evidence, not a substitute for checking installed version compatibility. Installed DSH ASAR sources and Grok bundled guide are version-local primary material; local source line locations above permit rechecking without exposing credentials. No raw config or transcript was copied into this draft.

### 9.3 Direct response and revised choice

The user's concern is valid: productive sequences of finite model/tool calls can naturally exceed 20 minutes, and the outer deadline then destroys otherwise valid continuation. Existing native limits overlap with portions of outer protection. The existence of overlap alone does not prove coverage of the entire CLI lifecycle. Conversely, failure to prove a native global bound does not logically require a universal fixed 1200-second rule.

Revise the previous categorical wording: preserving some operational control is a policy choice, not a demonstrated requirement to terminate every call at exactly 20 minutes. Preferred design direction for this workload is native request/tool/retry budgets plus an optional or task-configurable outer duration limit, with explicit user cancellation and existing exit-evidence fencing retained. A deliberately uncapped long-task mode is an option if its occupancy/cost tradeoff is accepted; it must not be marketed as guaranteed to end automatically through model token limits. This direction is a proposal only, not a shared three-party decision or an implemented setting.

| Alternative | Reassessment |
|---|---|
| Universal 1200-second hard cut | Simple aggregate bound but demonstrably can interrupt productive multi-step work; universal necessity and threshold remain unproven |
| Native limits alone | Potentially appropriate as an explicitly chosen long-task policy; not proven automatically equivalent to an outer deadline for any of the three current integrations |
| Optional / per-task outer limit | Best candidate for reconciling legitimate long tasks and bounded-operation preferences; requires a clear user-facing default, override contract and ability to represent disabled deadlines |
| Layered native budgets plus outer fallback | Provides aggregate control if desired; outer fallback need not be the same fixed20 minutes for every backend/task. Choose threshold or opt-out by policy, not by a token-limit assumption |

Replacement conditions: verify each actual executable and resolved profile; ensure every waiting edge (requests, retries, tools, child/background work, flush and teardown) is bounded or cancellable; establish an aggregate step/cost/time policy if automatic eventual termination is promised; verify child cleanup and unknown-exit dispatch blocking. No backend met all these proof conditions in this read-only investigation. Codex has documented request protections; DSH has direct-source capability protections; Grok has a turn-limit option not passed by workbench. None should be labeled as having no protection, or as having a proven complete substitute.

Future validation, only if authorized: synthetic no-output request stalls, streaming activity without completion, repeated successful tools, never-returning external tools, retries across budget boundaries, background descendants and teardown stalls; include a legitimate task exceeding20 minutes which completes in a chosen long-task mode, and cancellation/unknown-exit fencing in that mode. A turn counter alone cannot interrupt a tool that never returns. Context limits, output token limits, subscription quotas and eventual resource exhaustion are not reliable process-lifetime contracts.

### 9.4 Remaining gaps and scope

No current service configuration snapshot, model probes, lifecycle experiments or resolved DSH profile dump were obtained. Native default Grok max-turns and complete native tool coverage remain uncertain. Only recognized numeric limit keys were checked in private config, without emitting credentials or unrelated settings. The analysis distinguishes version-local facts, current official docs, assumptions and proposed policy. The existing production finite-duration API and positive-int environment parser would require changes for a genuine disabled-deadline mode; setting zero today does not provide that mode.

Applicable specs remain requirements-analysis1.2.6, task-execution1.2.3, document-management1.7.2, design-decision-record1.5.7 and agent-discussion1.3.1, with their paths in section6. Index reread this task; applicable full texts were read earlier in this session and remain the same indexed versions. Coding/review remain inapplicable. OpenAI Docs skill used for the Codex documentation portion. No production code/configuration, database, model execution, service lifecycle, staging, commit, push or merge operations were performed.

## 10. entry-6092 scope opened before estimation

User requests an estimate only for removing the 20-minute CLI limit, with no separate requirements/design documents if this is a small change. Investigate production, tests and documentation separately; no implementation is authorized. Existing sections remain historical evidence. Success for this investigation is a traceable estimate covering all three backend paths and lifecycle effects; implementation success would mean zero elapsed-time cutoffs in disabled mode across the three backends while cancellation and exit fencing remain effective.

### 10.1 Estimate and recommendation (not an implementation diff)

The small recommended change is to disable the default business-CLI deadline while keeping existing positive per-backend environment overrides. Use an explicit `None` execution timeout, not infinity or a huge integer. Proposed configuration contract: unset/empty and zero disable; positive integer enables; malformed/negative input warns and uses the disabled default. This contract is a candidate for implementation, not current behavior. Existing explicitly configured positive values would continue to apply and require clearing to obtain unlimited runs.

| Production file | Relevant baseline lines | Estimated additions | Estimated deletions | Necessary change |
|---|---|---|---|---|
| [web_chat.py](../../web_chat.py) | 109-132, 565/592/626 | 15-25 | 3-5 | Dedicated optional CLI-timeout parser and three disabled defaults; leave the shared positive parser and user wait/context values alone |
| [managed_process.py](../../workbench/execution/managed_process.py) | 255, 274-276, 332, 364 | 6-12 | 4-8 | Accept None only for execution timeout, conditional deadline calculation/check; keep finite settle/cleanup and generic default 300 |
| Total recommended | Two production files | 21-37 | 7-13 | Approximately 30-50 added plus deleted lines, excluding tests/docs |

[web_backends.py](../../workbench/adapters/web_backends.py) lines 162/260/427 already pass timeout objects without arithmetic. [web_runs.py](../../workbench/execution/web_runs.py) lines 315-409 and [execution_runtime.py](../../workbench/execution/execution_runtime.py) lines 374-376 forward kwargs, so no production edits are expected there. Finite timeout reporting remains valid when an override is enabled. The generic runner's finite default and its explicit metadata/document-policy/isolated-stop callers (12/10/5 seconds respectively) remain intact. No database, UI, scheduling schema or new task configuration interface is needed.

Alternative: permanently remove all business-CLI deadline configuration, constants, injected arguments and timeout-specific adapter replies, and pass None at each of the three adapter launches. This still requires the runner change and also touches web_chat.py and web_backends.py: roughly 20-35 additions and 35-60 deletions across three production files (55-95 changed lines). Removing constants additionally requires updating tools/req005_acceptance/acceptance.py ready metadata, its unit tests and tools/performance/harness.py fixture settings (roughly 10-25 additional tool/fixture line changes), plus user-facing references. It buys little for the user's immediate long-task problem and removes an existing operator override; not recommended as the minimal approach. These are bounded source-based estimates, not an actual patch or certain labor estimate.

### 10.2 Verification scope and operational effect

Recommended tests: optional parser cases (unset, empty, zero, positive, negative, malformed); all three adapter paths forwarding None and retaining positive overrides; runner None normal completion, cancellation and descendant cleanup; retained finite-timeout behavior; invalid None for settle/cleanup rejected; unknown exit still fences dispatch. Expected test additions 100-180 lines with 0-20 replaced/deleted lines across approximately 3-4 test files, reusing tests/unit/test_managed_process.py, tests/unit/test_execution_wiring.py and backend fixtures (a focused configuration test file may be needed). Existing test_req005_acceptance.py lines 182-200 and tools/req005_acceptance/acceptance.py lines 706-708 preserve/report positive overrides and can be extended to verify JSON null for disabled values. No tests were changed or run in this assessment.

A real Windows controlled-process lifecycle check is needed for implementation acceptance: no-deadline completion, explicit cancellation, root/descendant exit confirmation and failed-cleanup fencing. Short controlled clocks can cover the deadline branch; an actual >1200-second fixture verifies the user-visible duration claim if that claim is made. A model probe is not needed to prove the local timer branch; real model integration, if later required, must be reported separately. None of these runtime checks occurred now.

Complexity is small and local, with a meaningful policy effect: a genuinely stalled CLI can occupy its execution domain indefinitely until cancellation/exit; there is no new automatic liveness diagnosis. Cancellation, Job cleanup attempts, finite post-root settle, confirmed-exit ownership release and native request/tool limits remain. A running service does not acquire new import-time defaults until a separately authorized reload/deployment. Reverting the two-file change restores the old default without data migration. Existing positive service environment overrides can still produce 1200-second termination and must be considered when verifying deployment.

### 10.3 Documentation and handoff

The user's entry-6092 statement explicitly permits omitting separate requirements-analysis and design documents for a change of this size. TASK_EXECUTION_SPEC 1.2.3 section7.1 requires recording the scope of that exemption: separate documents only, not skipping reasoning, verification or implementation authorization. This estimated two-file change satisfies the small-change premise; retain the compact baseline, candidate contract, evidence and checks here. Do not create a separate requirements/design document for this scope. Any later implementation tracking and operational notes can link this record rather than duplicate it. The current phase is assessment only; no production phase is marked implemented or verified.

For later implementation, documentation/record maintenance is estimated separately at 15-35 changed lines in existing notes/index and any applicable tracking/operational entry, excluding this assessment text. No fixed new document is proposed. Larger UI/per-task-policy work would invalidate this estimate and should be reassessed.

Requirements six-step result: (1) source entry-6092 and inherited0.3; (2) workbench users need productive tasks not cut off at20 minutes, estimate first; (3) one local duration-policy candidate, not a native-backend redesign; (4) include three backend paths and lifecycle consequences, exclude implementation; (5) assess complete change surface, with future disabled-mode zero timer cutoffs across three backends and effective cancellation/exit fencing as behavioral checks; (6) investigation baseline is sufficient for this estimate, candidate implementation remains proposed. This answers the three questions without inventing a performance SLA.

Applicability unchanged: must_follow requirements-analysis1.2.6, task-execution1.2.3, document-management1.7.2, design-decision-record1.5.7, agent-discussion1.3.1 (paths section6); coding/review not applicable because no code changes/review/merge. Initial PowerShell reads had encoding corruption/truncation; UTF-8 rereads supplied the operative clauses, with earlier same-version full-text reads reused for unchanged text. No unresolved rule ambiguity affects this estimate.

## 11. entry-6096 development preparation and review contract

### 11.1 Source, authorization and current gate

User original: “那你现在切换到一个专门的开发分支，对应的文档别忘记了，然后邀请其他两个agent检视一下，没问题，咱们就直接开工改动代码（还是由你来编写代码），有问题，则先修复问题，三方达成一致之后，再进行代码修改@Codex”.

This supersedes the assessment-only authorization in section10 for future work, not its historical results. Entry-6092 explicitly waived separate requirements and design documents for this small change; the exemption covers documents only, not analysis/design stages, testing or independent code review. Keep the compact baseline and design here. Codex owns and writes code; DeepSeek Harness and Grok independently review this version. No code until the owner resolves blockers and records all three agreeing to the same effective contract. Completion, silence or old0.1 opinions do not count as agreement. Conditional coding is authorized without another permission request after that gate; commit/push/merge/deployment are not authorized.

Branch `feat/optional-cli-timeout` was newly created from `main` at `44cc35a7f4085281d075eab0b6eb12f2b7bc2745`. Before switching, only the draft index was modified and this theme was untracked; both were retained without staging. Source0.4 SHA256 `edf25c8dc2efbe1c0b0a52e531fb1790527fba32005fdc7fb160edb86be91935` matched. Sections1-10 retain their event-time context; section11 is the current review candidate, not an approved implementation.

Requirements update: source collected above; problem remains productive work cut off at20 minutes; classify as a local duration-policy change; scope is three backend calls and runner optional timeout, excluding native budget redesign/UI/database; success is zero outer elapsed-time cutoffs in disabled mode for all3 paths, with cancellation/cleanup/exit fencing preserved; baseline sufficient for plan review. This addresses whose problem, measurable success and non-goals without a fabricated SLA.

### 11.2 Frozen candidate C1 (pending three-party review)

| Boundary | Proposed behavior |
|---|---|
| Business configuration | Dedicated parser for AGENT_CODEX_TIMEOUT_SECONDS, AGENT_DEEPSEEK_TIMEOUT_SECONDS, AGENT_GROK_TIMEOUT_SECONDS only; strip whitespace, use integer parsing as existing configuration does |
| Unset / empty / whitespace | None: no business CLI total wall-clock deadline |
| Integer zero | None, including textual zero accepted by integer parsing |
| Positive integer | Finite seconds, retaining existing operator override; explicitly configured1200 still limits a call |
| Negative / malformed / fractional / nonfinite text | Warn with variable and fallback, then None; candidate uses the disabled default rather than silently restoring1200. This is an explicit policy tradeoff for reviewers, not fail-fast or a claim that bad configuration is safe |
| Public runner | Omitted timeout remains300 seconds; explicit None disables execution deadline only. Existing finite nonnegative numeric values, including0, retain current behavior; other invalid values retain ValueError |
| settle_timeout / cleanup_timeout | Still finite nonnegative values; None remains invalid; defaults5 seconds unchanged |
| Forwarding | Three web backend calls pass None or positive seconds through existing web_runs/execution_runtime kwargs unchanged; do not coerce None to300 or serialize it as a string |
| Lifecycle | Conditional execution deadline calculation/check only. Keep cancel polling, stop requests, root/Job exit confirmation, finite post-root settle, descendant termination attempts and finite cleanup |
| Ownership | Release only on not_started or confirmed exit as today. Unknown exit stays fenced/quiescing; a timeout or kill request is never sufficient proof |

The retained generic finite callers (parallel policy12s, document policy10s, isolated stop5s) and shared positive parser for context/user waits must not change. User-wait180s, native request/tool limits and collaboration call count are distinct limits. A genuinely hung CLI can occupy its domain indefinitely until cancellation/exit; disabling an outer deadline adds no diagnosis or guaranteed resource release. No output-based renewal or new watchdog is introduced.

Production edits expected: web_chat.py109-132 (dedicated parser/three defaults), workbench/execution/managed_process.py255,274-276,332,364 (None validation and conditional deadline). Existing forwarding/reporting stays unless implementation reveals a concrete incompatibility, which returns to review. Estimate remains30-50 added-plus-deleted production lines in2 files, tests separately100-180 additions and0-20 deletions across3-4 files. These are estimates, not a measured patch. Permanent removal of operator overrides remains the larger rejected alternative in10.1.

### 11.3 Acceptance scenarios and delivery boundaries

All results below are NOT RUN; this preparation changes documents/branch only.

| ID | Planned check and pass condition | Evidence class |
|---|---|---|
| V1 | Each parser boundary inC1 returns specified value; invalid inputs warn; context/user-wait parser unchanged | Focused unit/config checks |
| V2 | All3 business calls forward None and explicit positive seconds; acceptance metadata serializes disabled value as JSON null | Wiring/adapter checks |
| V3 | None runner completes normally for silent and emitting controlled Windows processes; no elapsed deadline is armed | Unit branch plus real controlled process |
| V4 | None runner cancellation terminates root and descendants when cleanup succeeds, confirmed exit permits release | Real Windows controlled process, isolated resources |
| V5 | Root exits with active descendants: finite settle/cleanup applies; failure/unknown exit cannot release ownership | Controlled process and deterministic failure simulation, labeled separately |
| V6 | Existing finite timeout still times out/cleans; generic omitted default300 and other finite callers retain behavior; settle/cleanup None and other invalid inputs rejected | Regression and validation checks |
| V7 | Workbench service uses new defaults only after authorized deployment/reload; effective explicit env overrides checked | Live integration not performed/authorized here |

Controlled local processes are sufficient to exercise local deadline/cleanup branches without model probes; they do not establish real model integration. Short clocks are not proof of actual >1200-second survival. Any such duration claim requires an actual >1200-second run tied to source/environment; absent that, disclose it as unverified. No benchmark or model cost claim is made. Deployment must inventory explicit env overrides and handle import-time loading; no hot-update promise. Operational rollback can restore a positive override (e.g.1200) after authorized reload, or revert the later code patch; no data migration. Existing runs are not retroactively changed. No running instance, database or configuration was touched now.

### 11.4 Records, checks and review handoff

Before maintaining the tracking index, this section records the proposed addition: docs/requirements/tracking/WORKBENCH_EXECUTION_TIMEOUT.md0.1, stable theme identifier (no invented REQ number), state 设计中, linking this baseline/contract; all later stages unstarted. Add its sorted tracking-index entry and matching history, update draft index to0.5. No standalone requirements/design file is created. After same-version agreement the owner records acceptance/decision and any necessary in-place formalization with this0.5 hash retained as source before coding; current text is not yet decided.

must_follow: requirements-analysis-spec1.2.6, task-execution-spec1.2.3, document-management-spec1.7.2, design-decision-record-spec1.5.7, agent-discussion-spec1.3.1 and code-writing-spec1.0.2 (author branch preparation), paths in specs/ with corresponding uppercase filenames. code-review-spec2.0.0 not_applicable now: plan review is not nonauthor code approval or merge. Initial aggregate reads were truncated; operative clauses were reread individually; unchanged same-version material from prior tasks is reused. Current index/versions and writing text newly read. Uncertain worktree/source versions resolved by matching HEAD/hash/status; runtime effects remain unverified.

Preparation self-check: goal aligned to entry6096; scope remains branch/docs only; preparation complete but plan approval/implementation pending; evidence is actual branch/source hash and document checks; runtime/approval gaps disclosed. Codex recommends C1 for review, not a three-party consensus. DeepSeek Harness and Grok must report agreement or blockers against this0.5 file/hash; history0.1 opinions are retained, not counted as new approval.

## 12. Owner acceptance before implementation

Codex owner reviewed original entry6096 authorization and full6098/6099 conclusions: both explicitly approve section11 C1 of0.5, SHA25633819e95ceaccb2bdefeccc8598c64b924652b1187f55b7846e9216d611e2f11, without blockers. Codex independently accepts the same contract: three-party agreement is now recorded. This0.6 maintenance revision changes no C1 behavior. Section11 pending-review wording describes the0.5 handoff; this section is current. The implementation may resume under existing conditional authorization; no additional user permission is required.

Nonblocking points resolved: accept malformed/negative warning then None, retain zero without warning; implement visible stderr warnings and test them. Existing acceptance.py json.dumps already converts None to null, so no speculative tool edit is needed; test the actual path. No output-renewal/watchdog/UI extension. Runtime results remain unverified.

Owner checks: goal conforms to avoiding default20-minute cutoff; scope conforms to minimal optional deadline; branch/doc preparation and same-version plan review complete, coding incomplete; approval evidence is6098/6099 and source hash, both original runs confirmed exited in execution_summary; gaps V1-V7 and actual>1200-second run disclosed. 6100 stopped before coding because owner acceptance had not yet occurred; it is not an implementation failure and must be resumed rather than counted as complete.

Lifecycle handoff: the compact C1 requirements/design record is accepted in place with0.5 source fingerprint and preserved formation history, following the user's independent-document exemption. Tracking advances to design-ready, not implementing until actual coding starts. No code, tests, config, services or Git delivery changed in this owner review.

## 13. Local implementation (entry-6108)

C1 matches the approved configuration and execution contract. web_chat.py parses only the three CLI timeout variables. managed_process.py skips the execution deadline for explicit None, preserving cancellation, descendant settling, cleanup and exit evidence. Existing forwarding and acceptance JSON encoding need no production change. No UI or diagram changes are required: the process lifecycle and ownership transitions are unchanged.

Windows local verification: `python -m unittest tests.unit.test_managed_process tests.unit.test_execution_wiring.CliTimeoutConfigTests` with a writable workspace temp directory passed 20 tests, including finite timeout, unlimited normal exit, descendant settling and cancellation. This is controlled process evidence. No real backend probe, >1200-second run, deployment check or independent review was performed.

The acceptance metadata case now also asserts JSON null. Its setup rejected the changed web_chat.py against the approved source manifest before assertions ran. The broader wiring and acceptance run was stopped without a complete result.

## 14. Review follow-up (entry-6108)

6116 accepted 6114 G1 and G3 against section 11 C1. The guide's single-call timeout section and the call flow's closing timeout note will state that Codex, DeepSeek Harness and Grok have no total CLI deadline when unset, blank or zero. Positive integer seconds enable a cap, and malformed values warn on stderr and disable the cap. The guide will include all three variables and a positive-value example. The existing lifecycle diagrams still describe the same control flow and ownership transitions.

6115 confirmed six forwarding scenarios from run_agent_task to the ManagedProcess.run boundary with controlled substitutes: None and 37 seconds for each backend. The real metadata builder and writer emitted and read back JSON null for all three defaults using an isolated fixture. The full acceptance source gate was outside that fixture, and the earlier mismatch is still open. The same report recorded 20 Windows/configuration tests passing.

The guide and call-flow text now match C1. The real Windows child waits for the runner's first sleep, keeping it alive through the deadline check. The controlled clock jumps 301 seconds between the first two deadline reads if a deadline is installed. The final fixture passed 15 consecutive runs. With an in-memory variant that coerced None to 300 seconds, the same assertion failed with timeout. No production files were changed for that experiment.

With TEMP and TMP pointing to a writable workspace directory, `python -B -m unittest tests.unit.test_managed_process tests.unit.test_execution_wiring` passed all 38 tests on Windows. This covers the local suites, including the existing finite-timeout case and the strengthened regression. Independent recheck, full acceptance, actual runs beyond 1200 seconds and deployment verification remain open.

## 15. Acceptance preparation (entry-6131)

The user requested completion of authorized checks and a handoff with verified commands. C1 acceptance criteria remain in effect. Candidate source and test blobs match 6117, 6119 and 6122. The isolated REQ-005 prepare command rejected web_chat.py at the raw HEAD blob check before creating a target. The historical tool also pins the approved application fingerprint and its source test expects 62 files. The candidate has 75 Python files. Its proposed raw-byte snapshot fingerprint is 34e66fc779f05d782a45ff01e554f7a8cda633b56624814ac5a14f2286ff86e7, computed using candidate bytes for the two changed application files and raw Git blobs for the rest. The fingerprint is a candidate for review. Real backend, elapsed runtime over 1200 seconds and deployment evidence are pending.

Tracking and index edits: record completed 6119/6122 working-copy prechecks, this source gate finding and the acceptance gaps, retaining the implementation state.

## 16. Local acceptance follow-up (entry-6131)

The five source and test blobs match the reviewed candidate at baseline 44cc35a7. A 12-second traceback located the REQ-005 stall in tempfile.mkdtemp in the first test's setUp. Setting acceptance.DEFAULT_ROOT to a writable workspace directory in the diagnostic process let setUp progress to the unchanged source gate, which rejected web_chat.py before the assertion. Both diagnostic runs exited 1. The historical suite retains its own snapshot requirements. Section 15's proposed adaptation applies only if that historical suite is explicitly needed for a new snapshot. C1 section 11.3 does not require rerunning it.

V1 passed in the parser test. V2 uses 6115's six forwarding cases and isolated JSON null write/read. V3 and V4 passed with controlled Windows subprocesses. V5 uses controlled descendant tests and injected release/unknown-exit failures. V6 passed the finite timeout regression; source and independent prechecks establish the retained default and duration validation. The managed process and wiring suites reran together: 38 passed in 11.447 seconds, exit 0. V7 awaits deployment authorization and effective environment inspection. Real model calls and elapsed runs over 1200 seconds remain unverified.

Tracking and indexes should record C1 local evidence and the V7 gap, retaining the existing phase pending the corresponding review and authorization.

## 17. 完整验收步骤（entry-6137）

本次用户要求从当前修改走到完整验收的详细步骤。本轮交付操作指南，不执行模型调用、停启、部署、提交或合入。按轻档收集用户原文、澄清交付范围、分类为操作文档、优先复用已有证据、以各阶段动作与通过条件可追溯为验收、交负责人接收。解决使用者不知道下一步如何操作的问题，沿用C1 V1–V7，不新增时长或成本承诺。拟同步追踪0.7及两个索引，状态保持实现中。

适用requirements-analysis-spec1.2.6、task-execution-spec1.2.3、document-management-spec1.7.2，正文均在specs对应大写文件。本轮不编码、批准或协作讨论，code-writing、code-review、agent-discussion不适用。design-decision-record1.5.7适用条款已查，本轮只消费C1写指南，无新方案取舍，不重复设计。无未决规范适用性。

### 17.1 顺序与责任

| 步骤 | 执行者和前提 | 操作、通过条件与失败处理 |
|---|---|---|
| 1 确定现场 | 用户 | 提供实际项目目录、原数据库完整路径、端口、启动方式、基础Python、CLI选择、可停机时段、允许的测试后端与账号额度。不要发送密钥。先决定测试实例或日常实例，两个实例不可共用数据库。未知参数阻断相应停启步骤，不阻断指南交付 |
| 2 绑定候选 | Codex | 基线44cc35a7，生产blob9a769cd4/322ee5c8，测试a0c5ea1c/3f22bc2a/d1981138与6134一致。HEAD自身不包含未提交修改，实际受测目录也要核对文件。漂移则复核受影响证据 |
| 3 接收既有证据 | 负责人 | V1–V6复用38项单测、6115六个None/37秒接线及JSON null、6117受控时钟和6119/6122工作区预检。用户无需重跑。若要合入发布，另满足适用的版本批准和操作授权，本指南不批准代码。历史REQ-005固定指纹门保留，不要求为了本需求重跑全部历史套件 |
| 4 准备启动 | 用户授权，Codex准备具体参数 | 先确认原任务收尾及数据库备份/恢复安排，按原启动方式正常停止。README记载前台窗口Ctrl+C，但不保证外部后代退出；unknown应查证并保留围栏，不强删占用或锁文件。隔离库用现有初始化或一致性备份流程准备，不复制正在写入的SQLite主文件充当完整备份 |
| 5 启动候选 | 用户或获授权Codex | 按17.2模板在同一启动窗口设置变量并启动，核对输出数据库与地址、实际候选指纹和启动时间。配置在导入时读取，运行中修改无效；其他启动器注入值也须核查 |
| 6 真实CLI场景 | 授权测试账号，逐个后端新对话 | 在页面分别点名三家做只读问答及续接，要求有效完成态答复和相应退出记录。仅有正文或CLI版本检测不证明认证/协议成功。失败保存记录，不自动重试消耗额度 |
| 7 有限覆盖、取消 | 专用测试实例，Codex准备受控任务 | 正整数例如37秒重启后，运行确实超过上限的任务，确认timeout和退出；恢复无期限重启后测试取消及后代清理。模型提前完成不算超时证据。结果unknown不释放；已完成的控制进程V4–V6可复用，真实CLI场景另记 |
| 8 时长主张 | 按需单独安排 | 如要声明实际跨过1200秒，必须记录实际长进程或真实长任务耗时及confirmed退出。301秒模拟时钟和短模型问答不能替代。受控长进程只证明运行器，不证明真实模型或HTTP链路；不强迫付费模型靠提示等待20分钟 |
| 9 V7及最终收口 | 负责人 | 在最终实际部署实例核对三变量有效值、候选指纹和真实场景结果，V1–V7逐项记录符合/偏离/未验证。需求验收充分才推进已验证，提交/合入/发布单列。失败按根因返修并重验受影响项 |

V7是C1尚缺项。真实CLI联调提供工作台真实环境证据；实际超过1200秒是时长主张所需额外证据。当前未核实专用候选自动提交命令，使用README已记载的浏览器入口；历史acceptance.py绑定旧快照，不能直接套用当前候选。

### 17.2 命令与页面操作

以下是尚未在目标现场执行的模板，先填实际参数。在受测根目录核对版本：

```powershell
Set-Location -LiteralPath '<实际受测项目根目录>'
git rev-parse HEAD
git status --short
git hash-object web_chat.py workbench/execution/managed_process.py tests/unit/test_managed_process.py tests/unit/test_execution_wiring.py tests/unit/test_req005_acceptance.py
```

正常停止旧服务并确认退出后，在保留原CLI、PATH及其他配置的同一窗口执行。数据库须已存在，基础解释器须已按README验证依赖。端口填写选定实例实际值，不自动取8765。

```powershell
$python = '<已验证基础Python完整路径>'
$db = '<已有受测数据库完整路径>'
$port = [int](Read-Host '输入已确认的受测端口')
if (-not (Test-Path -LiteralPath $db -PathType Leaf)) { throw '数据库不存在，停止' }
Remove-Item Env:AGENT_CODEX_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
Remove-Item Env:AGENT_DEEPSEEK_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
Remove-Item Env:AGENT_GROK_TIMEOUT_SECONDS -ErrorAction SilentlyContinue
.\start_workbench.ps1 -Python $python -Database $db -Port $port
```

未设置/空白/0均为无总期限；正整数启用上限，非法值stderr警告后无期限。移除变量只影响当前窗口及新子进程。测试正整数时正常停服务，在同一窗口将对应变量设为例如 `$env:AGENT_CODEX_TIMEOUT_SECONDS = '37'` 并重启，其他两家用其对应变量；完成后恢复上述配置。不要把37秒测试配置用于正式长任务。

浏览器打开启动输出地址并强制刷新。三家各新建一个测试对话，发送相应一条，再追问「请复述上一条要求」。调用消耗账号额度。

```text
@Codex 请只回复“验收连通成功”，不要修改文件或启动其他Agent。
@DeepSeek Harness 请只回复“验收连通成功”，不要修改文件或启动其他Agent。
@Grok 请只回复“验收连通成功”，不要修改文件或启动其他Agent。
```

用户等待卡片默认180秒独立于CLI期限；出现卡片及时回答或停止，不把等待到期当作CLI超时，不为本功能调整A4。长时/有限期限/取消场景由Codex在获准实例准备可控任务，普通提示不保证运行足够长。

每例保存受测指纹、配置（排除密钥）、后端/模型、输入、消息/run标识、起止时间、耗时、完成/超时/取消结果、exit_evidence及错误摘要。仓库结论应自足，不依赖临时文件位置。任何关键失败停止对应通过声明，账号失败与实现缺陷分开处理。

本指南完成不表示执行完成。当前V7、真实模型、实际超过1200秒仍未验证，状态保持实现中。

## 18. 独立测试环境（entry-6141）

### 18.1 需求基线与实施决定

来源：用户明确要求准备单独测试环境、数据库路径与专用启动脚本，随后自行测试。承接第17节指南及entry-6137/6138（讨论0.11、追踪0.7）。目标是一个可重复启动的本机测试实例；成功判据为独立新数据库、独立回环端口、独立默认工作目录，首次/再次启动及HTTP冒烟成功，冲突时拒绝，不触发模型请求。主实例、原数据库及全局认证不变。真实CLI、长时及V7仍不属于本轮通过结论。

适用：requirements-analysis 1.2.6、task-execution 1.2.3、design-decision-record 1.5.7、code-writing 1.0.2、document-management 1.7.2，路径见规范索引；本轮作者自查不适用非作者code-review 2.0.0，单人无讨论不适用agent-discussion 1.3.1。未知：启动与隔离的实际结果由下述验证补充，无待用户裁决项。

方案已决定并作为本节有效实施基线：复用当前候选源码和startup_server现有数据库初始化/实例锁，增加专用PowerShell入口与Python启动适配器；资源固定归入被忽略的local-artifacts/timeout-test，端口默认18765，数据库agent_bridge.db，默认任务目录workspace，日志logs。启动适配器只为该进程将web_chat.PROJECT_DIR设为workspace（当前仅用于无会话配置时的工作目录默认值；DSH补丁已在导入时固定到源码）。不复制正在运行的数据库，不导入聊天、会话或密钥。默认显式覆盖三个CLI期限为0、A4为1/180，防止继承日常1200秒配置。服务仍从当前源码导入，非冻结代码副本。文档服务关闭，后台生命周期及会话存储跟随独立数据库；原生CLI认证/缓存仍可能共享，工作目录不是权限沙箱。

备选：复用日常库仅换端口会混入会话与执行状态，排除；复制整套源码/虚拟环境增加同步成本，且不能自动隔离系统账号，暂不采用。增加产品级默认目录配置超出必要修改，采用测试入口局部适配。环境标记校验来源，拒绝无标记既有库；现有服务锁和实际端口绑定为冲突判据。保留用户测试数据，失败不自动删库，停机使用前台Ctrl+C。验证只启动本实例、GET页面和受控关闭，记录首次/再次、端口冲突、标记拒绝与退出证据。新增使用说明放本节并同步两个活动索引/追踪。实施前记录完成；实现及验证结果待补。

### 18.2 实现结果与操作说明

已实现入口[start_timeout_test.ps1](../../start_timeout_test.ps1)及[启动适配器](../../tools/timeout_test_environment.py)。本节18.1保留实施前基线，18.2作为实施后补充，需求/方案在原位形成有效记录；不替代新增脚本的非作者检视。

#### 现行入口（REQ-016）

在 Windows PowerShell 中把 `<PROJECT_ROOT>` 换成待测源码根目录，把 `<BASE_PYTHON>` 换成符合 [Web 宿主要求](../../README.md#web-宿主与依赖)的基础解释器绝对路径。以下命令会在测试资源目录初始化或复用专用数据库、写入日志、临时监听端口、请求首页并自动关闭。它不会发送模型问题。

```powershell
Set-Location -LiteralPath '<PROJECT_ROOT>'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_timeout_test.ps1 -Python '<BASE_PYTHON>' -Port 18765 -SmokeTest
if ($LASTEXITCODE -ne 0) { throw 'Timeout test startup failed.' }
```

- 预检会核对实际解释器、基础环境、必要导入和 MCP 版本。省略 `-Python` 时只检查命令路径上的首个 `python.exe`。显式选择无效时停止，按提示修正路径或依赖后再试，不自动切换或安装。
- 成功时核对 `SMOKE PASS`、默认任务目录与服务关闭信息。交互测试请去掉 `-SmokeTest`，在同一窗口按一次 `Ctrl+C` 结束。不要同时启动两个指向同一测试库的实例。
- 超时测试实例明确关闭资料源捕获、资料问答入口及接口。手工访问资料页返回 404。原生 CLI 登录与缓存仍可能共享，独立 API 文本对话的开关保持原规则。
- [历史 4B 工具](../../tests/verify/smoke_test.py)与本命令用途不同，仅检查显式提供的旧版目标，缺少目标或版本不适用时返回 2。不能用它判断当前 schema5 工作台是否正常。

#### 原实验条件（entry-6141）

以下保留当时的前台启动方式与验证背景，个人路径改用占位符。当前操作以本节上方说明为准。

```powershell
Set-Location -LiteralPath '<PROJECT_ROOT>'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_timeout_test.ps1
```

打开 **http://127.0.0.1:18765/**。服务前台运行，停止时在该窗口按 **Ctrl+C**；等待进程返回后再启动。存在正在调用的Agent时，停止操作仍须核实对应运行的退出/占用记录，不能仅凭窗口关闭推断原生后代已退出。不要用按进程名批量结束Python的方法。脚本不自动打开浏览器、不自动发送消息。可以用以下命令只做冒烟，返回后服务自动关闭：

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\start_timeout_test.ps1 -SmokeTest
```

| 项目 | 复现条件与行为 |
|---|---|
| 源码 | `<PROJECT_ROOT>`，当前工作区代码修改会影响下次启动 |
| Python | `<BASE_PYTHON>`，原实验使用本机固定路径，现行选择规则见上方 |
| 测试资源根 | `<PROJECT_ROOT>\local-artifacts\timeout-test`，由启动器生成 |
| 数据库 | 上述资源根\agent_bridge.db；全新初始化，非日常库副本 |
| 默认任务目录 | 上述资源根\workspace；页面新对话默认此处，用户手动改目录后以其选择为准 |
| 日志 | 上述资源根\logs\时间戳.log，每次启动一个UTF-8日志；可能含后续任务内容，勿公开密钥 |
| 归属标记 | 上述资源根\environment.json；绑定源码和数据库路径，不匹配或既有库无标记则拒绝 |
| 监听 | 127.0.0.1:18765；-Port可显式选另一测试端口。同库即使换端口也只能一个执行服务 |
| 配置 | 三个业务CLI期限显式为0（解析后None）；A4等待启用/180秒；执行恢复启用；文档服务禁用 |

第一次启动会生成标记、工作目录、日志和全新数据库；本轮已完成初始化，用户下次启动保留其测试数据，不清空、不重新复制。启动打印全部定位信息。端口已占用时退出，用户应核对占用者或选另一测试端口，不能结束日常实例。标记错误或缺失时停止并人工核对归属，不删除标记来强行接受已有库。数据库、日志、运行状态文件均由现有/local-artifacts/忽略规则排除，不纳入版本交付；脚本和本节说明随仓库维护。

隔离范围：聊天、会话绑定、执行登记及实例锁由独立数据库隔离；默认任务目录独立；DSH补丁仍来自候选源码；CLI账号/本机原生缓存及配置可能共享，不复制、不改全局配置，后续真实请求会使用当前登录账号额度。此环境不提供OS权限沙箱；模型或用户仍可能通过绝对路径访问其它文件，页面改工作目录也可取消默认隔离。不要在测试提示中要求修改项目源码。并行使用日常CLI仍可能发生原生资源竞争，不宣称完全隔离。主要服务未停启，测试启动不代表V7部署验收通过。

### 18.3 本轮验证与交付边界

已实际执行：首次初始化+GET /返回200；再次启动+同样冒烟；继承CODEX=1200时启动仍校验三后端None和A4=180；默认工作目录指向workspace；占用18765拒绝；持有同库ServiceInstanceLock时在18766拒绝；不匹配标记拒绝；移走标记而保留数据库时拒绝并原样恢复；错误解释器拒绝。30张表已建立，workbench_messages=0、execution_runs=0，无模型请求。所有验证子进程均已wait确认退出；HTTP线程join完成、关闭数据库锁后可重新绑定18765。当前测试实例已停止，用户可用上面命令启动。原服务/数据库未修改。

检查：git按CRLF口径（core.whitespace=cr-at-eol）diff --check通过；默认口径会把既有CRLF改动报为尾空白，未改无关换行。新增脚本已实际读取/执行。新增实现为作者验证，尚无非作者批准；不提交、不推送、不合入。真实模型、实际超过1200秒及V7仍未验证，整体保持实现中；环境脚本可交负责人安排独立检视。未测试有活动真实模型时Ctrl+C的端到端清理，不将无任务冒烟停机等同该结论。

## 19. 用户手工测试与只读取证（entry-6147）

### 19.1 需求理解与拟改范围

来源：entry-6147用户已启动环境，要求表格列出场景、期望与所需信息，并直接采集可取得部分或提供事后命令。复用entry-6141作者6142、Grok6144工作区预检及负责人接收；基线HEAD44cc35a7，启动脚本9f2649ec、适配器36c988d9，主题原0.12、追踪原0.8。

轻档六步合并：收集用户原文及C1既有证据；确认服务由用户操作，Agent仅只读取证；按普通完成/续接、取消、条件等待和额外长时证据分类；本轮交付指导与采集命令，不改实现、运行配置或验收门；成功判据是表内每一纳入场景均有操作、期望、责任、取证及失败停止条件，提供1套实际验证的只读采集命令；用户明确要求即本轮授权，当前实例身份未知须核查并披露，不影响编制指导。不执行模型请求、停启、提交、合入或部署，不把指导交付当验收通过。

拟改：在本节补测试矩阵、实采摘要及可复用命令，同步追踪和两索引。仅消费C1及§17既有验证方案，不新增架构或验收取舍。must_follow：requirements-analysis1.2.6、task-execution1.2.3、document-management1.7.2；正文位于specs/，按入口和定向条款读取/复用。design-decision-record1.5.7核适用条款后不重复设计；code-writing/review因无维护代码变更不适用，agent-discussion因单人无讨论不适用；uncertain无。后续若需维护脚本或产品变更再判。

记录时间：2026-12-14 19:16:39+08:00（Python本机时钟）。

### 19.2 测试矩阵

以下均未由本轮执行模型测试；T1/T2/T3为建议本轮用户优先进行的真实接线检查，不代替C1既有本地判据。每项分别记录后端和对话标识；可先测试最常用后端，再覆盖另两者。T4/T5为条件回归，T6为额外真实长时证据，不要求为凑时长反复请求模型。

| 编号/级别 | 后端及前提 | 用户操作/输入示例 | 期望结果与判定 | 用户记录 | 可自动采集/失败停止 |
|---|---|---|---|---|---|
| T1 优先：普通完成 | Codex、DeepSeek Harness、Grok各1次；在测试页面使用独立对话，默认目录不改 | 仅选1个接收者，输入“本次测试代号 T1-C-1214，请只回复这个代号，不读写文件、不调用外部工具”；其它后端换代号 | 正常回复且任务收尾；无平台CLI总期限导致的截断。模型回答措辞不是唯一判据，原生认证/配额错误单独归因 | 场景/后端、代号、对话标识、开始/结束时间、页面错误 | 消息元数据、run、冻结身份/退出证据、domain；失败先取证，不反复重发 |
| T2 优先：续接 | 三后端各1次，接T1同一对话/同一后端 | 输入“请复述上一条测试代号”；不切工作目录 | 可继续完成，无僵死占用；能复述为用户侧连续性信号，不能仅凭复述证明使用同一原生session | 对话标识、是否复述、异常 | session generation、owner、两次run关联；需要原生session身份时由Codex定向核查，不全量导出；失败停在该后端 |
| T3 优先：取消与再使用 | 三后端分别有实际进行中的任务；无其它需要保留的测试任务 | 可要求“仅在测试默认目录执行一个约90秒等待命令，然后回复完成，不修改文件”；看到仍在运行时点该消息停止按钮；若已完成则记未覆盖。退出确认后再发1条T1 | 取消请求被处理、受控根及后代退出确认，域释放后后续请求可完成；页面显示cancelled不是退出证明 | 点击停止时间、消息/对话标识、页面终态、后续是否可用 | run.cancel_requested、exit_confirmed、受保护exit_evidence、identity_verified及domain；unknown或仍占用时不发后续请求/不点重试，先让Codex取证。全局Stop会影响所有测试任务，优先单消息停止 |
| T4 条件：按时回答 | 选1个后端，确实出现协作“等待你回答”卡片且时间详情为180秒 | 在独立测试对话请求“先询问我选A还是B，收到回答后再继续”；只有产生真实等待卡片才算覆盖；在显示截止前留足余量提交 | 服务端准时收件/确认，显示回答已受理并恢复；普通模型在正文里提问不算A4卡片 | 卡片时间详情、提交时间、对话/任务标识、恢复情况 | issued_ms/deadline_ms、receipt timing、生命周期；未产生卡片记未覆盖，不伪造通过 |
| T5 条件：等待过期 | 另起独立等待卡片；不与T4混用 | 不回答，越过其服务端固定截止时间后观察（页面可能有轮询延迟） | deadline-issued=180000ms；决策expired，进入收尾/最终交付相应阶段；不得记录成CLI总期限超时 | 截止时间、首次看到过期时间/状态、异常 | 问题decision、收件时间、相关run；时钟不可信或状态卡住先取证，不靠改系统时钟测试 |
| T6 额外：单CLI实际>1200秒 | 有自然长任务，或后续明确准备可控长任务；先完成T1/T3 | 在相同单次业务CLI仍存活时跨过1200秒，并最终完成或取消；不要求提示词必然运行满时长；不为此重复长模型调用 | 证据表明同一run/instance/clock下真实存活越过1200秒，且无外层1200超时；正常结束仍需退出证据。提前完成记未覆盖，不算失败；协作多次调用累加不算 | 同一run/消息/对话、起止及跨20分钟观察、结束方式 | r6保守时间区间+身份、退出、domain；缺时间证据不能声称真实长时通过；模型/网络自身上限单独归因 |
| T7 当前入口不测：有限值/非法值 | 三个业务期限被测试入口强制0 | 不用父PowerShell环境变量试图覆盖；留待专门配置场景 | V1/V2/V6已有本地证据（6115/6117，38项及受控时钟），本轮不要求用户重复。不能把强制0当成未设置解析路径的运行测试 | 无 | 需要新配置时另核授权，不自动改脚本/重启 |
| T8 不在本轮：主部署V7 | 日常服务及批准验收门 | 本轮不操作 | 测试页200、测试实例无期限均不等于主部署生效；历史REQ-005批准源码门保留 | 无 | 后续按原授权单独推进 |

长时证据限定：r6仅在同instance_id、同monotonic_ns时钟下比较；last_alive_ns减resumed_after_ns形成保守存活下界，超过1200秒才支持该区间的真实长时主张。元数据缺失时需定向补证，不能把进程等待或协作总时长等同单CLI时长。停止后可信退出是历史事实，后续域fence变化不推翻原退出；同时仍须检查当前占用是否允许下一次操作。T3活动模型取消并非测试窗口Ctrl+C端到端停机验证；后者本轮不要求用户停服务。

统一记录格式：T编号 / 后端 / 对话标识（页面当前会话值）/ 消息或任务标识（可取得时）/ 开始时间+时区 / 结束或停止时间 / 实际现象。有异常时补截图或错误文字即可，无须粘贴完整提示与模型回答。测试后把这些信息交给Codex即可由其继续只读核对；不用用户手抄数据库字段。

### 19.3 本轮直接采集结果与局限

2026-12-14 19:17:30+08:00采集：GET测试根页面200；测试数据库归属source/database均匹配；workbench_messages、execution_runs、execution_domains、execution_sessions、collab_deadline_questions均0。启动日志头显示测试源码、测试库、默认workspace、18765、三CLI无总期限与用户等待180秒。日志与HTTP仅证明当前可见状态，不证明已完成模型接线或进程加载了当前磁盘同版代码。两个启动文件blob与6142/6144一致；当前磁盘基线HEAD44cc35a7。

系统身份核验缺口：Get-NetTCPConnection因CIM资源访问受限失败；netstat未取得匹配行，不能据此认定服务未运行，也未取得可信PID/创建时间。本轮不提权、不重启。当前运行实例由用户启动的说法保留为用户报告，日志与HTTP为直接观察。采集未读认证资料、提示/回答正文，未发模型请求、未写业务库；GET会正常追加访问日志。运行态快照不等于模型或V7验收。

entry6144 Grok已通过两个新增脚本的工作区独立预检（9f2649ec/36c988d9），非提交批准或合入授权。E1固定0及E2半截标记错误提示问题均非阻断，继续保留限制。本轮作者验证采集命令在空测试库可运行，未用真实模型结果验证非空运行数据的各路径。

### 19.4 可复用只读采集命令

在PowerShell执行，先把<项目目录>替换为当前仓库、<Python路径>替换为启动时的Python（当前使用E盘Python）。命令固定读取本项目测试库，检查归属，SQLite mode=ro和query_only，短查询后关闭；不复制运行中的SQLite主文件、不导出整库。证据输出由命令在测试资源目录下自动创建并打印位置，属于运行产物，不纳入仓库。可在测试前、取消后和整组测试后各执行1次；如取消后unknown，保留快照并交Codex核对，不自行恢复。

最多保留最近100条run/消息元数据、20条等待/收件元数据及20个协作任务摘要，更多历史需按对话和测试时间定向查询。协作摘要调用现有execution_summary核验原绑定，不以SQL exit_confirmed单列替代身份验证；未进入协作绑定的运行需要后续定向核对。命令不采集正文、认证、完整config_snapshot、原生session_id或原始日志全文；只读取启动日志固定前12行中已知头字段。快照含本机路径和内部标识，供本地诊断，不必公开上传。

```powershell
Set-Location -LiteralPath '<项目目录>'
@'
import json, sqlite3, subprocess, urllib.request
from workbench.collaboration.attempt_identity import execution_summary
from pathlib import Path
from datetime import datetime
root=Path.cwd()
base=root/'local-artifacts'/'timeout-test'
db=base/'agent_bridge.db'
out={'collected_at':datetime.now().astimezone().isoformat(timespec='seconds')}
out['head']=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
out['disk_blobs']={p:subprocess.check_output(['git','hash-object',p],text=True).strip() for p in ['web_chat.py','workbench/execution/managed_process.py','start_timeout_test.ps1','tools/timeout_test_environment.py']}
marker=json.loads((base/'environment.json').read_text(encoding='utf-8'))
out['marker_matches_database']=str(db.resolve()).casefold()==str(marker.get('database','')).casefold()
out['marker_matches_source']=str(root.resolve()).casefold()==str(marker.get('source','')).casefold()
assert out['marker_matches_database'] and out['marker_matches_source'], 'Test database ownership mismatch'
logs=sorted((base/'logs').glob('*.log'),key=lambda p:p.stat().st_mtime)
if logs:
    out['startup_headers']=[s for s in logs[-1].read_text(encoding='utf-8',errors='replace').splitlines()[:12] if s.startswith(('Source:','Python:','Database:','Default task directory:','URL:','Log:','CLI total deadlines:'))]
try:
    with urllib.request.urlopen('http://127.0.0.1:18765/',timeout=3) as r: out['http_status']=r.status
except Exception as e: out['http_error']=type(e).__name__
con=sqlite3.connect(db.resolve().as_uri()+'?mode=ro',uri=True,timeout=2)
con.row_factory=sqlite3.Row
con.execute('PRAGMA query_only=ON')
def rows(sql): return [dict(r) for r in con.execute(sql)]
out['counts']={t:con.execute('SELECT count(*) FROM '+t).fetchone()[0] for t in ['workbench_messages','execution_runs','execution_domains','execution_sessions','collab_deadline_questions']}
out['runs']=rows('SELECT run_id,agent_id,conversation_id,source_job_id,source_call_id,instance_id,state,cancel_requested,exit_confirmed,config_snapshot FROM execution_runs ORDER BY rowid DESC LIMIT 100')
for r in out['runs']:
    snap=json.loads(r.pop('config_snapshot') or '{}')
    startup=snap.get('collaboration_startup',{})
    r['startup']={k:startup[k] for k in ['pid','created_filetime','exit_evidence','outcome'] if k in startup}
    r['r6_timing']={k:v for k,v in snap.get('r6_timing',{}).items() if k in ['clock','resumed_after_ns','last_alive_ns','exit_observed_ns']}
out['domains']=rows('SELECT agent_id,conversation_id,owner_run_id,instance_id,fence,state,fresh_required FROM execution_domains LIMIT 100')
out['sessions']=rows('SELECT agent_id,conversation_id,adapter_id,generation,owner_run_id,instance_id,state FROM execution_sessions LIMIT 100')
out['message_metadata']=rows('SELECT id,conversation_id,sender_id,recipient_id,created_at,status FROM workbench_messages ORDER BY id DESC LIMIT 100')
out['question_metadata']=rows('SELECT job_id,generation,issued_ms,deadline_ms,decision FROM collab_deadline_questions ORDER BY rowid DESC LIMIT 20')
out['answer_metadata']=rows('SELECT job_id,generation,lower_ms,upper_ms,timing FROM collab_deadline_receipts ORDER BY rowid DESC LIMIT 20')
out['collaboration_summaries']=[execution_summary(con,r['job_id']) for r in rows('SELECT DISTINCT job_id FROM collab_attempts ORDER BY rowid DESC LIMIT 20')]
con.close()
dest=base/'evidence'
dest.mkdir(exist_ok=True)
p=dest/(datetime.now().strftime('%Y%m%d-%H%M%S')+'.json')
p.write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({'saved':str(p),'http':out.get('http_status'),'counts':out['counts'],'ownership_matches':out['marker_matches_database'] and out['marker_matches_source']},ensure_ascii=False))
'@ | & '<Python路径>' -B -X utf8 -
```

已以当前实际路径执行并生成JSON；HTTP200、归属匹配和五类零计数如§19.3。非空数据结构依据实际数据库schema及execution_summary源码核对；未声明所有异常数据均已运行覆盖。

## 20. 测试工作目录规范入口缺失修复（entry-6151）

### 20.1 已基线需求、根因和已决定方案

用户entry6151报告Codex调用失败，缺少测试workspace的AGENTS.md。要求该独立环境能构建真实任务提示，保持任务目录/数据库隔离。复用6142/6144脚本36c988d9及6148主题0.13；没有把HTTP通过当CLI接线通过。轻档六步合并：来源为用户错误及只读失败记录；确认目标是补环境契约；分类为环境准备缺陷；纳入启动准备与已有目录补齐，排除生产提示语义、日常服务和模型调用；成功判据为三个后端共享提示构建均可读取完整入口及8份规范、相对文档链接可定位，已有用户文件不覆盖，重复准备保留数据；用户修复请求授权该可逆修复。

根因：workbench/prompts/context.py:81/89直接读取working_directory/AGENTS.md及specs/README.md；三个web_backends均传入resolve_working_directory得到的任务目录。启动适配器把PROJECT_DIR改为workspace，只准备目录而未准备规范入口。只读测试库中Codex失败run3500ba1e为failed，受保护exit_evidence=not_started、pid/created_filetime均空，域idle且无owner；不把exit_confirmed=0误判为未知进程仍存活，进一步按既有execution_summary核对绑定。

选定：在专用启动适配器准备源码AGENTS.md及specs下8份Markdown的受管测试快照，保留全文及版本；Markdown相对链接改为指向源文件的绝对本机路径，使关联模板、历史及文档不悬空，不复制工程/运行数据。任务目录仍workspace。受管manifest记录内容哈希；再次准备仅更新未被用户修改的快照，冲突/重定向拒绝且不覆盖。先完整预检再写入；已存在普通用户文件保留。首次/再次启动均调用同一准备函数；本轮在当前空闲测试目录直接执行该函数补齐文件，不停启、不写业务库。源码/规范更新后下次准备刷新受管快照；仍不是权限沙箱。

未采纳：空AGENTS或吞掉读取错误会绕过规范；仅复制AGENTS会继续缺索引/正文；恢复源码工作目录损失隔离；修改生产提示器分离policy_root会扩大接口/行为；复制全项目或创建Windows链接增加无关数据/权限依赖。此次是既有隔离环境遗漏的局部修复，沿用该主题承载需求及简化设计（原用户entry6092独立文档豁免仍限定本主题），不跳过分析/设计阶段。本节为已决定方案及实施交接，符合用户预期，真实模型仍待重测。

适用三清单：must_follow requirements-analysis1.2.6、task-execution1.2.3、document-management1.7.2、design-decision-record1.5.7、code-writing1.0.2，路径均为specs/对应正文，已读取或复用并补读关键条款；not_applicable code-review2.0.0（作者自查不代非作者审核）、agent-discussion1.3.1（单人无讨论）；uncertain无。实施前时间：2026-12-14 19:30:37+08:00，Python本机时钟。

### 20.2 实施、验证与用户重测

已实现：tools/timeout_test_environment.py新增prepare_workspace_policy，并在默认workspace创建/重定向检查后、web_chat导入及服务启动前调用。只准备规范包，未改生产提示器、三个后端、业务超时或数据库。AGENTS和8份spec Markdown保留全文；Markdown相对引用变为源文件绝对定位，生成内容注明source。哈希manifest用于识别未修改受管文件；写前校验全部目标，拒绝用户冲突、目录重定向及文件硬链接；同目录临时文件关闭后os.replace写入，失败清理临时文件。对实际存在的分支：相同快照不改正文、源更新只刷新原受管内容、用户编辑拒绝、未受管冲突拒绝均有行为测试。新目录/已有目录走同一函数。并发写入或外部在预检后抢改文件不是安全沙箱承诺，更新期间不要由用户同时编辑规范快照。

本轮已在现有测试workspace执行准备函数两次，未覆盖用户内容，未写业务数据库；三个agent_id通过实际build_agent_prompt+测试库mode=ro成功构建，每个11600字符。无需重启当前服务：当前已加载的提示器每次请求读取这些文件，本次补文件即可消除所报缺失；下次启动会使用更新后的准备逻辑。未发真实模型请求，不声称T1已通过；若用户改成其它任务目录，该目录仍须具备自身完整规范入口，本修复不兜底任意目录。

失败运行取证：现有execution_summary(entry-2)核对3500ba1e的identity_verified=true、failed、exit_evidence=not_started、pid/created_filetime空；当前domain idle且owner空。因此有证据未创建进程，不需用户重复确认退出，可重新发一条新测试消息，不恢复旧失败任务。

可复制重测输入：仅选Codex，发送“测试代号 T1-C-AGENTS-FIX，请只回复该代号，不读写文件。”保持当前测试默认任务目录。期望不再出现AGENTS.md或specs/README.md缺失，正常收尾后由执行证据确认退出/占用。其它后端可随后按§19表测试。原模型、实际>1200秒及V7验收仍未验证，状态实现中。

实际验证（E盘Python，Windows）：新增测试文件tests/unit/test_timeout_test_environment.py，4项通过、硬链接场景1项因Host denies hard-link creation跳过；首次默认系统TEMP的4项测试因沙箱临时目录权限失败，改为工作区内TEMP/TMP后运行，未改系统全局配置。一次测试因SQLite上下文未显式close导致清理失败，已使用closing修正后通过。与test_execution_wiring组合曾22项全部通过（新增4+已有18）；输出release fault/未知退出日志是既有故障注入测试的预期路径。追加硬链接场景后定向复跑结果为5项、4通过1跳过，未声明该拒绝路径实际文件系统覆盖。提示构建回归先验证空目录确会FileNotFoundError，再经准备对三后端成功，覆盖本次根因；无CLI、主服务停启、HTTP冒烟或部署。本轮隔离临时测试进程已结束；没有结束用户测试服务。默认TEMP失败留下的系统沙箱临时目录未能清理，不尝试越权删除。

审核交接：作者Codex；独立检视待负责人安排，合入未授权、目标分支不适用。本轮仅1个环境适配器修改+1个新增单元测试，生产运行文件0、规范正文0；主题/追踪/两索引4份文档更新，运行规范快照不纳入交付。现状图文影响为§18“仅两个fallback消费者”的旧判断被更正，新增本节说明提示器实际读取任务目录；三后端生命周期图/超时契约未变无需改图。原entry6144通过只绑定旧适配器36c988d9，不自动覆盖本次修复。提交、推送、PR、合入和部署均未执行。相关使用、冲突保留、模拟与真实验证边界已记录，未以作者自查代独立批准。

## 21. 用户测试调查与等待合同修复（entry-6161）

### 21.1 实施前需求基线与方案

来源：用户entry6161完整T1–T5记录、entry6157/6158测试示例，以及本轮测试实例只读SQLite短查询。复用主题0.14 d07b8c6e1e6a864150055a9550a07d2f5569c744和追踪0.10 629ae92f8e609fa16f948ff127d4f7cb720ea919；当前HEAD仍44cc35a7。目标是准确判定各项测试并消除纯等待的空计划歧义；不得默认用户选择。纳入提示合同、协议诊断及无模型回归；排除服务启停、业务库写入、真实模型、历史REQ005门和部署。成功判据：无业务任务等待有合法无plan示例，空等待计划得到可操作诊断，真实任务仍须非空，既有回答与过期路径不退化。沿用本主题承载轻档需求/设计的entry6092豁免，不省略阶段。

已取证：T4四次带空tasks的waiting_user被拒，源于validate_payload→validate_plan→_validate_plan_structure的非空限制；入口只明确completed可空，却未明确纯等待应省略plan。最后一次真实A收件generation=entry、timing=on_time，回答操作8aba87ff-5c13-4139-8c9b-aa80f551ca5f，问题issued1797249816944、receipt下界1797249825918；不能因聊天未展示卡片提交就认定擅自选择。T5 issued1797249942418、deadline1797250122418，相差180000ms，decision=expired且无回答收件。T3原collaborator运行e8ad1fd88bbd4c43b7df2e5e0e0e199b身份绑定、cancelled且可信exit confirmed；有活动CLI取消和后续复用，但r7无命令事件，不能证明90秒命令已启动或其后代覆盖。所查原运行均有可信退出，当前测试域idle且owner空；不把任务completed单独当退出。

选定最小方案：保留非空业务任务合同；入口明确无业务任务waiting_user必须省略plan，加入可解析示例；对空等待计划给定向诊断。反对放宽所有空计划（会扩大调度含义），反对虚构执行任务绕过校验，反对修复不存在证据的默认A问题。合法回答/期限逻辑不改。此缺陷由现有测试矩阵发现，留在已有功能分支形成独立审核单元，不混改未关联工作区改动。代码实施前时间：2026-12-14 20:14:17+08:00，本机时钟。

适用：task-execution1.2.3、requirements-analysis1.2.6、document-management1.7.2、design-decision-record1.5.7、code-writing1.0.2（specs对应正文已读）；code-review2.0.0作者阶段不适用，agent-discussion1.3.1单人无分歧不适用；无未决适用项。未解决读取失败无。

### 21.2 作者实施与验证交接

T1/T2：用户可见回复成功，两个绑定run均可信退出；session_observation均verified、actual_id相同，launch_mode分别new/resume，因此本次Codex原生会话连续性也已覆盖。T3：业务CLI已启动并被取消、退出可信，后续AFTER调用正常且退出可信，测试域idle；90秒PowerShell命令是否已执行没有事件证据，故活动CLI停止/复用通过，特定等待命令及后代覆盖未证实。T4：前四次失败保留；最后一次省略plan进入等待并收到同generation有效A回答，回答路径通过。T5：180000ms期限、无收件、expired决策和最终收尾可信退出通过。这些结论仅覆盖本次Codex测试，不外推另外两个后端、超过1200秒或部署。

改动：collaboration_entry.py补充无业务任务waiting_user省略plan的明确规则及可解析示例，强调示例不能授权选择；collaboration_protocol.py仅为已不合法的空等待计划提供“must omit plan; do not invent tasks”诊断。合法输入接受范围、回答和过期状态机均不变。tests/unit/test_collaboration_entry.py新增两项，覆盖示例在entry/owner角色接受、空等待计划有明确诊断、completed空任务仍接受、continue_work空任务仍拒绝。现有回答去重、generation授权、无回答过期和迟到回答测试一并回归，不添加镜像测试或模型假响应。

实际执行：python -B -m unittest tests.unit.test_collaboration_entry tests.unit.test_collaboration_foundation tests.unit.test_collaboration_actions tests.unit.test_production_deadline -v，73项/10.004秒，72通过、1真实CLI显式开关测试跳过。TEMP/TMP仅对该测试命令指向工作区临时目录；测试使用自己临时库和临时HTTP端点，未写用户测试业务库、未发真实模型消息。新示例未实际发送给模型，因此不保证模型每次遵从；无模型测试验证格式及处理边界。未改REQ005门或其他既有工作区改动。

重测：当前服务未重启，已导入的提示/校验模块不会自动加载本修复。用户在方便时重启专用测试入口后，发送“测试代号 T4-RECHECK。请用waiting_user和questions让我选择A或B，不得默认。没有业务执行任务，省略整个plan，不虚构任务；收到本轮卡片有效回答后才回复选择结果。不调用工具，不修改文件。”看到真实卡片再提交A或B；无需重跑已通过的T1/T2。T3若重测，须实际观察命令已启动再停止，否则仍不能覆盖特定等待命令取消。180秒是用户等待期限，不是CLI总期限。

审核单元：作者Codex，3个代码/测试文件共37新增行，4份主题/追踪/索引文档同步；无图形界面或生命周期图行为变更。独立检视待负责人决定，本文不是批准。尚未提交、合入或部署，真实修复后模型重测和三后端总体验收仍待执行。此前脚本预检Grok6154只覆盖其绑定版本，不冒称覆盖本单元。

## 22. Cleanup and delivery preparation (entry-6177)

### Authorized baseline and proposed documentation edits

Source: user request to clean temporary files and finish entry6169/6170 preparation before considering a commit; user reports stopping the test environment. This light requirement combines source collection, clarification, constraints, priority, acceptance and baseline: protect user data, remove only identifiable reproducible cache, then prepare delivery records. Success means zero staging/commit/push/merge/deployment/service operations, an explicit file inventory and honest validation gaps. Unknown temporary directories remain untouched. No product behavior or design changes are authorized here.

Before implementation, accepted documentation edits are recorded here: update theme to0.16, tracking to0.12 and both indexes; record Grok6154/6164 prechecks without promoting them to commit approval; correct BACKLOG item8's current waiting_user diagnostic while retaining the deferred compatibility requirement and blocked behavior.

### Cumulative review request

Author/owner: Codex. Branch: feat/optional-cli-timeout. Baseline:44cc35a7f4085281d075eab0b6eb12f2b7bc2745. No new commit; merge target/operator not assigned. This is preparation, not a merge request. Existing sources: product prechecks6119/6122, environment-policy review6154, waiting-contract review6164. Merge requires nonauthor approval bound to the actual commit and final cumulative unit (CODE_REVIEW_SPEC2.0.0 sections8.2/10). Creating a feature-branch commit does not require that prior approval; it still requires applicable author checks and operation authorization. Unchanged fingerprint evidence may be reused within its recorded scope.

Expectation/design: section11 C1 optional CLI deadlines, independent180-second user wait, isolated test environment, and no-plan pure waiting without invented tasks or default answers. Production files: web_chat.py and workbench/execution/managed_process.py. Waiting contract: workbench/collaboration/collaboration_entry.py and collaboration_protocol.py. Tests: test_managed_process.py, test_execution_wiring.py, test_req005_acceptance.py, test_collaboration_entry.py, test_timeout_test_environment.py under tests/unit. Test support: start_timeout_test.ps1 and tools/timeout_test_environment.py. Documents: this theme, tracking, both indexes, WEB_COLLABORATION_GUIDE.md, WORKBENCH_CALL_FLOW.md and BACKLOG.md. Group commits by product deadline, test support and waiting contract; reconcile shared documentation with each actual unit. New untracked source files are deliverables, not disposable files.

Diagram impact: deadline text already updated in guide/call-flow; lifecycle diagrams unchanged. Waiting repair only clarifies prompt/diagnostic, as independently checked in6164. Risks: prompts cannot guarantee model compliance; a working directory is not a permission sandbox. Rollback only corresponding increments, protecting unrelated changes. Exclude runtime databases, sessions, authentication, cache and temporary diagnostics.

Reused verification, not newly executed here: author6162 reports72 passing and1 live-CLI skip out of73; Grok6164 ran3 passing checks; Grok6154 ran5 environment tests. Product prechecks do not cover subsequent helper/prompt changes automatically. Keep the historical REQ005 source gate unchanged. T3 specific90-second command/descendants, repaired T4 runtime retest, other backends, over1200 seconds and deployment remain unverified. Overall requirement stays implementation-in-progress. W1 is descriptive correction, not completion of deferred empty-plan compatibility.

### Closeout results

At20:37+08:00, port18765 had no listener; Get-Process python returned no Python process. This is a current observation, not historical descendant-exit proof. Root __pycache__ contains21 reproducible pyc files. Its deletion command was rejected by automatic approval policy before execution; no files were deleted. Unknown .tmp directories, test-artifacts evidence and the complete local-artifacts/timeout-test database/workspace/ownership bundle remain intact. Cleanup is partial, not complete; no alternative deletion mechanism was used to bypass the rejection.

Final delivery scope is18 files (13 modified,5 new), no staged files. Tracked cumulative diff is+162/-20. New files before this results paragraph: theme569 lines, tracking44, startup12, environment tests106, helper169; theme grows with this record. This exceeds400 lines because the569-line historical decision/evidence theme is delivered alongside code; keep history intact, review product/test-support/wait-contract groups separately. Production4 files total+34/-6; tests5 files total+195/-7; support2 files181 added lines; remaining7 documents carry history and guides. Counts include new files, not runtime data.

This round changed documentation only. CRLF-aware git diff --check passed; staged diff empty. Existing unchanged-code tests are reused as attributed above; no new model or service tests. Current runtime gaps remain. Repository delivery preparation is complete, cache deletion is blocked by policy, and actual commit-bound independent approval remains future work.

### Manual cleanup follow-up: proposed documentation update

Source: user operation38bbeed2-3d12-4721-aef3-0503d57883f1 reports manual deletion completed. At2026-12-14 20:45:52+08:00, read-only Test-Path returned False for the project-root __pycache__ directory, so the scoped direct pyc count is0. The starting theme0.16 and tracking0.12 blobs match a241feec50e92b635b490e05096673966f12e574 and e3ca54608956267d67664123cabba10d7137bc3d. Proposed edits: advance this theme to0.17 and tracking to0.13, synchronize their indexes and append current cleanup resolution/history. Preserve the earlier policy rejection and distinguish user action from this observation; leave runtime acceptance gaps unchanged.

### Current cleanup resolution

The root __pycache__ directory is absent: scoped direct pyc count0, verified at2026-12-14 20:45:52+08:00. The user performed the manual deletion; Codex performed no deletion or project import. The earlier rejected automatic deletion remains a historical fact and no longer blocks this scoped cleanup. Database/session/workspace bundles and unknown temporary/evidence materials were not touched by this task. Delivery preparation and scoped cache verification are complete; feature acceptance remains in progress with the previously listed runtime gaps and future commit-bound independent approval. No staging, commit, push, merge, deployment, service action or model call occurred.

## 23. Merge-gap review response (entry-6189)

### Proposed documentation correction

Source: DeepSeek Harness reply6190, reviewing HEAD44cc35a7f4085281d075eab0b6eb12f2b7bc2745 and theme0.17 blob603163c7b9b5e299f1e6df5774ed39882da778d0 / tracking0.13 blob33f8c7635f3629ba751a7558317fb2bfdbf00cd6. User authorizes directly fixing review findings, with user-only actions reported at the end. Recorded before editing current guidance: replace section22's commit-approval sentence with the CODE_REVIEW_SPEC2.0.0 section8.2/10 merge gate; advance theme0.18 and tracking0.14, synchronize both indexes/history, and record F1/F2/M1-M3 dispositions without claiming merge approval or reducing acceptance scope. No code changes are proposed.

### Author disposition and remaining gates

Independent author judgment: no product repair is identified by this report; fix the inaccurate guidance and preserve unresolved merge conditions. This documentation-only repair does not validate runtime behavior or grant operation permissions.

| ID | Disposition | Evidence / next action |
|---|---|---|
| F1 | Fixed; pending independent recheck | Section22 now assigns nonauthor approval to merge, not commit. Prior0.17 wording was incorrect; CODE_REVIEW_SPEC2.0.0 sections8.2/10 govern. |
| F2 | Accepted as future commit organization, not a present code defect | Keep product-deadline, test-support and waiting-contract groups in section22. No staging or commit is authorized in this task. Reconcile shared documents and count each actual unit when committing; a proposed grouping is not an executed history. |
| M1 | Unresolved merge gate | No new commit exists and partial blob prechecks do not grant cumulative approval. After authorized commits, a qualified nonauthor must review all cumulative changes against the declared baseline and approve the actual candidate commit. Codex cannot self-approve. |
| M2 | Unresolved user decision | User must specify target and operation scope: local commit, branch push/PR, local merge and remote merge are separate actions. Do not infer main or remote freshness from local refs. The user need not perform Git commands personally if execution is authorized. |
| M3 | Unresolved verification gate; no waiver | Preserve >1200-second actual CLI, T3 specific command/descendants, repaired T4 runtime retest, other backends and V7 gaps. DeepSeek reports insufficient evidence for merge; Codex does not close or downgrade this blocking conclusion. Reviewer must distinguish merge-critical evidence from later acceptance/deployment checks against the baseline; deployment is not automatically a prerequisite to every branch commit. |

M3 execution boundary: current task prohibits service/model/deployment operations. These checks are not inherently user-only: an Agent can perform authorized portions in an isolated environment. User involvement is needed to authorize/choose the real-test scope and any service or deployment impact, or explicitly decide a changed acceptance scope; credentials or interactive steps are requested only if actually encountered. No acceptance reduction or deferral has been accepted. Use section17's reproducible checks and section19's matrix: record tested version/backend, actual start/end and elapsed time, command-start/descendant evidence for T3, genuine user answer/expiry evidence for T4, and separate V7 deployment results. Do not substitute simulated time or existing local tests for missing real results.

This task changes four documents only; code/tests/support remain unchanged. Existing attributed author6162 and Grok6154/6164 test results are reused, not rerun. Documentation validation consists of changed-text readback, version/index/history consistency, relative-link checks and CRLF-aware diff checking. Requirement state remains implementation-in-progress. Owner should arrange nonauthor cumulative full recheck with regression impact, not only F1 inspection; a working-tree recheck cannot become formal approval of a future commit.

## Change history

| Time | Version / topic | Previous to new | Reason and evidence | Proposer / decision source | Impact |
|---|---|---|---|---|---|
| 2026-12-18 10:19:24 +08:00 | REQ-016／超时入口 | 个人路径 → 宿主预检与按实例禁用资料 | [排查与依据](HARDCODING_INVENTORY.md#实施授权与文档同步稿)，PowerShell 本机时钟 | 用户授权，Codex 同步 | 第 18 节使用说明，保留历史结果 |
| 2026-12-14 21:02:11+08:00 | entry-6189 / 0.18 | Incorrect commit gate to merge gate; gaps retained | DeepSeek6190 F1/F2/M1-M3 and section23; Python local clock | Codex author, user repair authorization | Documentation only; independent recheck and merge gates pending |
| 2026-12-14 20:45:52+08:00 | entry-6177 / manual cleanup | Cache deletion blocked to scoped cleanup verified | User operation38bbeed2-3d12-4721-aef3-0503d57883f1; read-only Test-Path; local clock | User deleted; Codex verified | Documentation only; acceptance gaps unchanged |
| 2026-12-14 20:37:20+08:00 | entry-6177 / closeout | Prior record to delivery preparation | User authorization; theme section22; local clock | Codex | Documentation only; runtime gaps remain |
| 2026-12-14 20:16:03+08:00 | entry-6161 / user test investigation | Reported results → scoped evidence and wait contract repair | Section21; read-only receipts and 73 tests; local clock | User request; Codex | T3 partial; author repair pending independent review/runtime reload |
| 2026-12-14 19:33:45+08:00 | entry-6151 / policy entry fix | Empty task directory → managed complete policy bundle | Section20; Windows prompt and regression checks; Python clock | User request; Codex | Script fix; real CLI and independent review pending |
| 2026-12-14 19:18:59+08:00 | entry-6147 / user testing | Guidance → matrix and read-only evidence collection | [Theme section19](#19-用户手工测试与只读取证entry-6147); Python local clock | User request; Codex | Guidance/metadata only; runtime acceptance pending |
| 2026-12-14 19:01:06+08:00 | entry-6141 / isolated test environment | Guide → dedicated environment prepared | Theme section18; initialization and HTTP checks | User request; Codex | Script author checks complete; real acceptance pending |
| 2026-12-14 18:48:34+08:00 | entry-6137 | Acceptance guide prepared | Theme section 17 and user request | Codex | No runtime execution; state unchanged |
| 2026-12-14 18:40:42+08:00 | entry-6131 | C1 verification evidence updated | Theme section 16 and local clock | Codex | Verification and remaining scope |
| 2026-12-14 18:37:44+08:00 | entry-6131 | Acceptance preparation recorded | Theme section 15 and local clock | Codex | Candidate and validation status |
| 2026-12-14 08:18:03+08:00 | 0.8 / entry-6108 | Local implementation to review follow-up | Section 14, 6114–6116 and local clock | Codex | Current documentation and regression coverage |
| 2026-12-14 08:00:14+08:00 | 0.7 / entry-6108 | Approved C1 to local implementation | Section 13 and controlled Windows checks | Codex | CLI runtime and configuration |
| 2026-12-13 22:35:53+08:00 | 0.6 / owner acceptance | Pending review to C1 accepted | 6098/6099 and owner review; Python clock | Codex owner | Design ready; no code |
| 2026-12-13 22:29:09+08:00 | 0.5 / entry-6096 | Estimate to review candidate C1 | Conditional user authorization and branch preparation; Python local clock | User; Codex prepares | Docs/branch only; review pending |
| 2026-12-13 22:20:47+08:00 | 0.4 / entry-6092 | Native-limit assessment to implementation-size estimate | Read-only call-chain and test inspection; Python local clock | User requests estimate and small-change document exemption; Codex | Two-file production estimate; no implementation |
| 2026-12-13 22:13:36+08:00 | 0.3 / entry-6088 | Previous interim recommendation to native-limit reassessment | User challenge, installed CLI help/source and official docs; Python clock | User question; Codex investigation | Propose configurable/optional outer budget; no production change |
| 2026-12-13 22:04:02+08:00 | 0.2 / owner synthesis | Preliminary assessment to recorded joint recommendation | Responses 6084/6085, variable-name correction; Python local clock | Codex owner; independent DeepSeek Harness and Grok | Documentation only; finite cap retained, threshold unresolved |
| 2026-12-13 21:52:43+08:00 | 0.1 / entry-6082 | None to factual baseline and Codex preliminary assessment | Current call chain and historical records; Python local clock | User requested joint evaluation; Codex investigated | Draft and index only; two independent assessments pending |
