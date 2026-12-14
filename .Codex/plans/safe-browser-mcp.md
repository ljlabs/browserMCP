# Safe browser MCP implementation

Implementation plan for a grocery browsing MCP with fail-closed policy, protected browser state, request enforcement, scoped output, and audited approvals. The full scope and acceptance criteria are maintained in [SAFE-BROWSER-PLAN.md](../../SAFE-BROWSER-PLAN.md).

## Delivery order

1. Deterministic policy and strict tool allowlist.
2. Browser fact binding, secret scanning, and safe snapshots.
3. Browser/session isolation and request enforcement.
4. Operator approval and audit logging.
5. Optional constrained ACP/LLM guard.
6. Optional authenticated extension session ingress.
7. Formal or property-based policy checks.

Implement and validate each phase before advancing. Do not enable a real session before the first authenticated release gate in the full plan passes.
