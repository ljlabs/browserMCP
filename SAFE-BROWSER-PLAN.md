# Safe browser MCP implementation plan

## Scope

Support browsing, product search, and adding items to a single grocery cart through the existing Chromium/CDP runtime. The agent can call `browser.navigate`, `browser.snapshot`, `browser.click`, and `browser.type`. Add site-specific search or add-to-cart tools only if they make the allowed behavior easier to enforce. Checkout, payment, order submission, credential entry, and account security changes are hard denies. Use an account without saved payment methods as a second control.

The current MCP server reads the session file, accepts selectors, and exposes raw screenshots. The ACP reviewer receives raw arguments and page state, and its local fallback can permit actions without an explicit allow rule. Compose publishes CDP and launches Chromium without its sandbox. This plan supersedes the safety and deployment assumptions in [PLAN.md](PLAN.md). Update the quick start when the hardened path ships.

## Target architecture

| Container | Responsibilities |
| --- | --- |
| Agent | Connect to the authenticated MCP endpoint. Give this container access only to that endpoint for the browser workflow. |
| MCP and policy service | Validate tools and arguments, evaluate policy, coordinate approval, and record audit events. Keep the browser profile, the auth file, and CDP outside this container. |
| Browser worker and Chromium | Own auth import, the profile, CDP, element facts, action execution, request enforcement, and output projection. Expose only an authenticated, typed internal API to the policy service. |

Use separate private agent-to-MCP and MCP-to-browser networks. Keep CDP on a local pipe or loopback in the browser container. Force browser egress through a dedicated allowlisting gateway with a default-deny network policy. Control DNS resolution and block direct access to other destinations, including host services and internal networks. Apply browser-side request policy as a separate control because an approved domain can serve both catalog and checkout operations. [Docker Compose networks](https://docs.docker.com/reference/compose-file/networks/), [CDP Fetch](https://chromedevtools.github.io/devtools-protocol/tot/Fetch/), [CDP Target](https://chromedevtools.github.io/devtools-protocol/tot/Target/).

## Build order and acceptance tests

Write each phase’s failing tests before its implementation. Use a local grocery fixture with synthetic session values, a cart endpoint, and separately observable payment, order, and outbound request counters. Keep real sessions out of testing until the release gate passes.

### 1. Replace the ACP-first gate with deterministic policy

- **Tests first.** Verify that unknown tools, extra or malformed arguments, missing or invalid policy, and unknown actions fail closed. Cover the requested destination and current page separately. Add property tests for default deny, deny precedence, allowlisted navigation origins, monotonicity when adding denies, and totality over malformed or incomplete facts.
- Use one registry for tool discovery and dispatch in `mcp-tool/server.py`. Validate before touching the browser. Remove selector-based compatibility, screenshot and raw page-state tools, and the legacy ACP fallback from the agent path. Expose no arbitrary code, upload/download, storage, network inspection, or header control.
- Add a versioned schema to `rules/rules.json.example` for exact HTTPS origins, allowed operations, protected routes and controls, and explicit review eligibility. Canonicalize URLs consistently at evaluation and execution. Reject ambiguous URLs and apply deny rules to the current page, destination, and relevant action targets. Every call ends in `allow`, `deny`, or `ask`. An otherwise unsupported action is denied. Incomplete facts about a supported action can trigger `ask`, with execution suspended until fresh facts satisfy the policy.

### 2. Bind decisions to browser facts and restrict data release

- **Tests first.** Verify that a stale ref, changed form target, replaced element, unexpected overlay, or focus change results in zero unintended input. Cover redirects, malformed values, password and card controls, token-like values, and seeded session canaries on success, error, and denial paths.
- Fix CDP target/session routing and event handling in `mcp-tool/server.py` as browser control moves behind the worker. Issue opaque snapshot refs bound to target, frame, document, and node identity. Extract structured role, label, field and autocomplete type, form/action destination, and mapped grocery operation. Treat labels as page-controlled data. Keep a single-use, expiring execution record bound to the operation, arguments, relevant page facts, and policy version. Recheck identity, facts, hit target or focus immediately before input, serialize mutations per session, and invalidate on navigation or relevant DOM changes. Block uncertain execution. Use the request gate in phase 3 to cover side effects the DOM check cannot predict.
- Screen typed values and URLs for known session values, token patterns, and high-entropy strings. Block password and card-like fields and plausible card numbers, including Luhn matches in card-length numeric strings. Keep raw session values and exact-match checks in the worker. Share only safe fact fields and classifications with policy. Constrain free text to approved search controls and request fields.
- Construct snapshots from allowlisted workflow fields such as product, price, availability, and cart quantity. Omit raw HTML, headers, field values, storage, and full URLs. Sanitize permitted text and return stable reason codes on errors. Keep screenshot output disabled for the first release. Any later screenshot feature needs a tested mask-first pipeline and must suppress output if safe masking cannot be established.

### 3. Isolate auth and enforce browser requests

- **Tests first.** Verify from the agent container that only the MCP API is reachable. Check that neither agent nor policy service can access CDP or the profile. Verify that a blocked redirect, cross-origin subresource, popup, worker request, or protected same-origin operation never reaches the fixture server. Test loss of interception or gateway connectivity and confirm the session stops safely.
- Rework `docker-compose.yml`, `docker/Dockerfile`, `docker/entrypoint.sh`, and `mcp-tool/config.json`. Remove the published debug port and broad privileges. Run Chromium sandboxed under a dedicated non-root user. Restrict the profile and any imported session file to the browser container and user with directory mode `0700` and file mode `0600`. Keep auth material out of the build context. Import only configured cookie scopes and origin storage. Validate a completed import before serving the session and discard partial state on failure. Stop and notify the user when auth expires so they can refresh it manually.
- Enforce endpoint and operation allowlists before sending each browser request, including redirects and requests initiated by page scripts. For the retailer profile, enumerate expected catalog and cart routes, HTTP methods, and accepted request shapes. Where a shared API handles both cart and order mutations, allow only the specific cart operation and reject unknown operations. Require an active one-use authorization for a cart mutation, bound to the expected item and quantity. Reject unexpected URL parameters and body fields and screen permitted app-controlled values for secrets. Allow normal browser session credentials only within their configured retailer scope. Attach interception before targets can run, and block unsupported frames, workers, popups, and network channels unless coverage is established. Use the network gateway for destination restrictions and the browser request gate for HTTPS paths and operation checks.

### 4. Add user approval and audit

- **Tests first.** Cover user approval, refusal, expiry, replay, changed facts after approval, and hard-deny precedence. Check that each call has a redacted audit record, including rejected calls, guard failures, and uncertain execution outcomes.
- Make `ask` a suspended request with an opaque ID and a safe summary. Notify through a trusted operator channel with an authenticated approval endpoint outside MCP. Bind approval to one request and expiry. For a new attempt, re-extract facts and run policy again. Approval cannot clear a hard deny or supply missing browser facts. Use a dedicated session-expiry event for manual refresh.
- Record timestamp, correlation ID, tool, safe target summary, policy version, matched rule IDs, decision stage, verdict, and execution outcome. Record authorization before any side effect and append the outcome afterward. Stop mutations if the authorization record cannot be written. Provide a restricted weekend audit view with credential-free records and configurable retention.

### 5. Add the optional ACP/LLM decision layer

- **Tests first.** Confirm that hard denies never call the model and that denied or uncertain actions cannot be upgraded. Cover schema errors, invalid verdicts, timeouts, and instruction-like text in page labels.
- Adapt `acp-review/review_agent.py` as a stateless client for operations that have passed deterministic safety checks and are explicitly marked for model review. Send a bounded projection of the normalized URL, role, accessible label, field type, proposed value or value category, and applicable policy rules. Include literal values only when the worker has classified them as safe to send. Quote page-derived fields as untrusted data. Omit conversation history, raw HTML, and session material. Give the model no tools or browser access.
- Require strict JSON with `allow`, `deny`, or `ask` and a short reason. `allow` keeps an eligible action within the deterministic envelope. `deny` and `ask` can restrict it further. Use a fixed timeout, deny on transport or schema errors, and map model output to stable audit codes. Keep model review disabled until a provider is configured and the integration tests pass.

### 6. Add optional Chrome extension session ingress

- **Tests first.** Cover expired and revoked credentials, replay, wrong origin or cookie scope, and partial-session failure.
- Add a separate operator-authorized ingress to the browser worker using TLS with mTLS or a revocable, scoped token. Scope extension access to the configured retailer and submit only necessary session entries. Rotate or replace session state atomically and invalidate outstanding refs and approvals. Preserve the manual import path.

### 7. Evaluate formal checks after the policy stabilizes

- Use the property tests from phase 1 as the baseline. Consider Lean for a small, stable evaluator, Cedar or OPA for policy representation and evaluation, or Z3 for rule conflict and coverage checks. Any proof applies to the evaluator’s decisions given its inputs. Keep independent adversarial fixture tests for fact extraction, DOM changes, redaction, and browser request coverage.

## First authenticated release gate

- Phases 1–4 pass in Docker through the agent-facing MCP entry point. The agent can navigate, search, and add to the fixture cart. Checkout, order submission, payment, credential entry, and protected settings remain blocked at the action and request boundaries. Seeded secrets are absent from MCP responses, model payloads if enabled, and audit records.
- The operator verifies the selected retailer’s catalog and cart requests and signs off on the allowable operations before enabling a real session. If required cart traffic cannot be distinguished from protected operations before sending it, release that profile with browsing only. This is site-specific work because HTTPS origin checks and button labels cannot establish which server-side operation a request will perform.
