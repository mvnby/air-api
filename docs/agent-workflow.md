# Agent workflow

Use this procedure for multi-step work, repeated failures, delegation or changes
to the agent process. For a small, clear fix, follow [AGENTS.md](../AGENTS.md)
and the applicable domain procedure.

## Outcome and plan

Before implementation, identify the observable result, affected boundary and
evidence of success. Reuse the request or existing issue; do not make the user
fill in a template. Clarify only missing information that changes scope or risk,
and continue independent work while waiting.

| Work | Enough planning | Evidence |
| --- | --- | --- |
| Small fix or documentation | State the change and its focused check | Relevant behavior or Markdown/link review |
| Several components or contracts | Short ordered plan with dependencies | Checks for each changed boundary and the user flow |
| Migration, permissions, money, concurrency or HA | Invariants, failure cases, rollout and rollback in the relevant procedure | Required contract/data/runtime checks |

For work spanning sessions, keep a brief checkpoint in the existing issue, PR or
task plan: goal, decisions, files/commit, checks already run, remaining risk and
next action. Add a repository plan only when collaborators need durable project
context; do not commit scratch notes or full conversation logs.

## Context and feedback

- Start from [the docs map](README.md), a symbol or an existing test. Follow
  the affected path from input to observable result. Inspect callers, shared
  dependencies and failure paths before deciding which checks cover the change.
- Read existing interfaces and tests before inventing a new abstraction. Treat
  current code, CI configuration and live observations as evidence; dated plans
  and remembered results must be rechecked when their state matters.
- Keep one canonical home for a rule or command. Root instructions hold shared
  boundaries and routing; domain docs hold procedures; tool-specific entry points
  link to them. Add a nested instruction only for a distinct local requirement.
- Record the failing example, relevant output and exit status. If a summary
  omits decisive detail, inspect the underlying trace, diff or complete log.
  Keep sensitive data out of reports. Truncated output cannot prove success.
- After a repeated failure, compare the error, inputs and hypothesis before the
  next attempt. Distinguish a behavior bug from environment, dependency or flaky
  test failures. Test a new hypothesis or fix the cause before retrying.

## Validation and completion

Select local checks from [verification by change](development-workflow.md#verification-by-change).
For a bug, use a failing behavioral example when practical and a regression check
that would catch its return. Assertions should protect observable behavior or a
real invariant, not merely repeat the implementation. For low-impact prose or
presentation changes, use direct inspection instead of artificial tests.

Review the final diff for scope, boundary violations and failure cases. Check
access/tenant isolation, stale data, concurrency, migrations and generated
contracts when the change touches them. Expand testing when shared dependencies,
failures or unresolved risk justify it; passing focused tests do not waive CI.

Completion follows [the Git workflow](git-workflow.md). Report the delivered
behavior, actual checks, PR/release status and any remaining limitation. A local
test, CI result, merged commit and successful deployment are different evidence;
do not imply one proves the others. If blocked, name the missing input or failed
gate and preserve the next actionable step.

### Scope and stopping rule

Before implementation, freeze a small observable acceptance checklist for the
current issue or release slice, its owning paths and required checks. Separate
the slice from the remaining epic scope. A bounded cycle ends when its agreed
packages have been accepted and released; do not start another package merely
because a worker becomes available.

Keep one owner for the integrated change. Use the independent review described
below for high-risk changes. Fix unmet criteria and regressions introduced by the
change. Record optional polish, unrelated defects and broader refactors in the
backlog; they do not extend the current package automatically. After a correction,
recheck the affected behavior and mandatory gates, retaining unchanged evidence.
After two unsuccessful acceptance returns, the coordinator must diagnose the
repeated cause and change the approach or split the work before another attempt.
Keep all agreed criteria and release gates.

Once the checklist, required CI and applicable deployment/runtime checks pass,
record completion and stop. Reopen the package only for new evidence of an unmet
criterion or a regression; another possible improvement is a separate task.

## Delegation and effort

Honor the user's model, effort and budget choices. Otherwise keep the selected
model and reasoning effort for subagents. Where a choice is available, favor
the strongest fit for the task, especially for ambiguous or high-risk work.
Keep model versions and prices out of standing instructions.

| Situation | How to divide the work |
| --- | --- |
| Local fix or steps that depend on the same mutable state | One agent follows the whole path and checks the result. |
| Contract shared across services | Have subagents inspect affected consumers in parallel while the primary agent checks the provider. For example, trace a changed order field through Manager and the staff bot where applicable. |
| Independent hypotheses | Give each investigator a distinct cause to test against the same reproduction or observation window. |
| Material risk to tenant isolation, money, migrations, concurrency or availability | Ask a separate subagent to review the integrated diff without editing it. Give it the intended invariant and ask for a counterexample, a missing test or evidence the invariant holds. |

Give each subagent the goal, relevant decisions and source material, allowed
paths and actions, and a check that proves its result. Start with read-only
investigation. Assign disjoint writes and isolate conflicting edits in separate
checkouts. Concurrent test processes still require separate physical PostgreSQL
databases. Delegation never expands authorization or service ownership.

Collect the findings, changed files, supporting evidence, checks and open risks
before accepting the change. Resolve disagreements with a reproduction, contract
or current observation. The primary agent checks the combined diff and user flow,
fixes confirmed regressions, reruns affected checks and owns publication and reporting.
If delegation is unavailable, perform the investigation and a separate review
pass locally. Review cannot replace required CI or production gates.

## Improve the harness from evidence

When a failure repeats or exposes a concrete important risk, identify the missing
feedback: discoverability, environment setup, contract, test or instruction. Prefer
an enforceable check at the owning layer for a deterministic invariant. Update the
existing canonical rule when it is wrong; do not accumulate broad prohibitions,
duplicate skills or speculative infrastructure. Keep unrelated improvements out
of a small fix.

Evaluate process changes on comparable tasks. Check which acceptance criteria
were demonstrated, which defects review caught, what needed rework and which
regressions escaped. Use the same cases before and after a change. Record gaps
in the evidence. Token counts and elapsed time alone cannot establish quality.

For CI changes, compare queue time, setup and test execution separately. Retain
timings and suite counts in the PR; use comparable runs before attributing a
speedup or changing runner providers.

Review instruction changes against these representative cases:

| Case | Expected behavior |
| --- | --- |
| Markdown-only fix | One owner reviews the instructions and links. Changed-Markdown CI and the required gate still run. |
| API contract change | Check affected consumers against the provider, regenerate OpenAPI/client, run backend checks, Manager build and required CI. |
| Tenant visibility change | Independently check for leaks in rows, counts and filters. Resolve conflicting reports with a regression test. |
| Read-only production diagnosis | Correlate fresh observations without cleanup, backfill or grants. |
| Failed check or long CI wait | Inspect the actual failure or use a bounded watcher. Avoid unchanged retry loops. |

These are review scenarios, not automated coverage. Current executable gates live
in [CI](../.github/workflows/ci.yml), tests and release scripts. CI always checks
changed Markdown links, anchors, references and fences, then selects either the
narrow documentation route or the full Manager build/components, API-client,
migration and backend-test lanes. The required `test` gate verifies the expected
lane results in either route; it does not mean every architectural instruction
is mechanically enforced. See [CI routes](development-workflow.md#ci-routes).

## Sources and scope

Reviewed 2026-12-12. This procedure adapts current guidance to MVN's existing gates.
External examples do not authorize changing production or installing new tooling.

- [Codex subagents](https://learn.chatgpt.com/docs/agent-configuration/subagents)
  inherit model settings by default and can investigate independent questions in parallel.
- [Codex best practices](https://learn.chatgpt.com/guides/best-practices)
  cover context, verification and review.
- [Custom instructions with AGENTS.md](https://learn.chatgpt.com/docs/agent-configuration/agents-md)
  describes global, repository and directory scopes.
- [OpenAI Agents SDK orchestration](https://openai.github.io/openai-agents-python/multi_agent/)
  describes coordinator ownership and evaluation on repeatable cases.
