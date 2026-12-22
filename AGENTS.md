@/home/wassim/.codex/RTK.md

## Banked usage resets

- Never redeem banked usage resets automatically.
- Never invoke account/rateLimitResetCredit/consume.
- If a usage limit is reached, stop execution.
- Reset redemption is exclusively a manual user action.

## Context management

- Use Context Mode MCP tools for large file reads,
  extensive logs, and verbose command outputs.
- When a Context Mode hook blocks an operation,
  follow its suggested MCP tool instead of retrying
  the same command.
- Use ctx_execute for file processing and analysis.
- Return only relevant information to the context.
- Use Repowise for repository navigation and
  architectural understanding.
- Do not bypass or disable Context Mode hooks.

## graphify

This project has a knowledge graph at graphify-out/ with god nodes, community structure, and cross-file relationships.

When the user types `/graphify`, invoke the `skill` tool with `skill: "graphify"` before doing anything else.

Rules:
- For codebase questions, first run `graphify query "<question>"` when graphify-out/graph.json exists. Use `graphify path "<A>" "<B>"` for relationships and `graphify explain "<concept>"` for focused concepts. These return a scoped subgraph, usually much smaller than GRAPH_REPORT.md or raw grep output.
- Dirty graphify-out/ files are expected after hooks or incremental updates; dirty graph files are not a reason to skip graphify. Only skip graphify if the task is about stale or incorrect graph output, or the user explicitly says not to use it.
- If graphify-out/wiki/index.md exists, use it for broad navigation instead of raw source browsing.
- Read graphify-out/GRAPH_REPORT.md only for broad architecture review or when query/path/explain do not surface enough context.
- After modifying code, run `graphify update .` to keep the graph current (AST-only, no API cost).

## Agent skills

### Issue tracker

Local Markdown under `.scratch/<feature>/`. See `docs/agents/issue-tracker.md`.

### Triage labels

Use the five default triage labels. See `docs/agents/triage-labels.md`.

### Domain docs

Single-context glossary and ADRs. See `docs/agents/domain.md`.

## Learning-oriented ticket development

### Before implementation

1. Read the ticket, relevant specification/ADRs, existing implementation and
   `.scratch/artifactrelay/learning-record.md` if present.
2. Identify the essential technical and system-design concepts needed for this
   ticket; explain each concept's relevance briefly. Prioritize engineering
   mechanisms and trade-offs over minor language/library details.
3. For distributed-systems concepts, open the relevant `system-design-skills`
   building-block skills, such as `caching`, `consistency-coordination`,
   `resilience-failure`, `load-balancing`, `dns` and `observability`. Use them to
   examine mechanisms, trade-offs and failures within the approved scope/ADRs.
4. Summarize concepts already demonstrated; ask which remaining concepts the user
   understands or needs to learn. If all are already demonstrated, ask only for
   readiness to start this ticket. Wait for the response before implementation.
5. When all essential concepts are understood and the user is ready, follow the
   normal implementation workflow. Resolve learning gaps as follows first.

### When a learning gap appears

- Minor gap: explain concisely or recommend `wait-what`; confirm understanding
  and readiness before implementing.
- Substantial gap: pause implementation and recommend invoking `handoff`.
  Prepare a focused handoff with the ticket objective, relevant architecture
  decisions, missing concepts, learning objectives and project-document references.
- Guide the user to the separate `~/Projects/artifactRelay/learning` workspace
  to invoke `teach`, using ArtifactRelay examples, practical exercises and
  comprehension checks. Keep production-ticket implementation paused throughout
  teaching; resume only after the user explicitly confirms readiness.

### Learning continuity

Maintain `.scratch/artifactrelay/learning-record.md` when learning evidence first
exists. Record concept, depth/application, ticket/date, evidence and remaining
gaps; distinguish self-reported familiarity from demonstrated understanding.
Record only observed evidence, not inferred mastery from approval or exposure.
Reuse demonstrated understanding; revisit it only for a substantially deeper
application or a new trade-off. Carry relevant evidence into learning handoffs.

### After implementation

Briefly explain what changed and where, how the mechanisms work, concepts
applied, architectural trade-offs/failure scenarios addressed, and tests executed
with their actual results. Distinguish passing, failing, skipped and unrun checks.
For architecturally significant tickets, ask two or three targeted comprehension
questions, one at a time, and record what the answers demonstrate. Aim for the
user to independently explain and defend the implementation in an interview.
