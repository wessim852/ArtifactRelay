# Graph Report - ArtifactRelay  (2026-12-22)

## Corpus Check
- 44 files · ~41,586 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 1 file(s) not represented in the graph (top: (none) 1)

## Summary
- 237 nodes · 330 edges · 30 communities (12 shown, 18 thin omitted)
- Extraction: 97% EXTRACTED · 3% INFERRED · 0% AMBIGUOUS · INFERRED: 9 edges (avg confidence: 0.85)
- Token cost: 0 input · 0 output

## Community Hubs (Navigation)
- testing.T
- fixtures.md
- scope-for-approval.md
- ArtifactRelay design review
- ArtifactRelay: consolidated scope for final approval
- ArtifactRelay learning record
- ArtifactRelay: bounded, verified distributed artifact caching
- Day-one feasibility evidence
- artifactrelay
- origin_demo.py
- AGENTS.md
- main.go
- Domain docs
- Issue tracker: Local Markdown
- triage-labels.md
- 02-retrieve-verified-artifacts.md
- 03-reject-faulty-origin-responses.md
- 04-cache-and-recover-artifacts.md
- 05-route-across-cache-nodes.md
- 06-share-retrievals-and-cancel-independently.md
- 07-remain-bounded-under-overload.md
- 08-retrieve-through-two-gateways.md
- 09-drain-and-restart-gateways.md
- 10-reproduce-dependency-failures.md
- 11-observe-retrieval-independently.md
- 12-demonstrate-placement-maintenance.md
- 13-pass-repeated-acceptance.md
- 14-measure-cold-warm-retrieval.md
- 15-measure-throughput-scaling.md
- 16-complete-demo-and-handoff.md

## God Nodes (most connected - your core abstractions)
1. `Day-one feasibility evidence` - 16 edges
2. `redisConn()` - 10 edges
3. `main()` - 10 edges
4. `ArtifactRelay design review` - 10 edges
5. `ArtifactRelay: consolidated scope for final approval` - 9 edges
6. `ArtifactRelay: bounded, verified distributed artifact caching` - 8 edges
7. `newOrigin()` - 7 edges
8. `demo()` - 7 edges
9. `originTransport()` - 7 edges
10. `generate()` - 7 edges

## Surprising Connections (you probably didn't know these)
- `newOrigin()` --calls--> `verify()`  [INFERRED]
  cmd/fixtures/serve.go → cmd/fixtures/main.go
- `TestOriginRefusesMissingCorpus()` --calls--> `newOrigin()`  [INFERRED]
  cmd/fixtures/serve_test.go → cmd/fixtures/serve.go
- `TestOriginRejectsDiscoveryAndNoncanonicalRequests()` --calls--> `newOrigin()`  [INFERRED]
  cmd/fixtures/serve_test.go → cmd/fixtures/serve.go
- `TestOriginServesVerifiedFixtureBytes()` --calls--> `newOrigin()`  [INFERRED]
  cmd/fixtures/serve_test.go → cmd/fixtures/serve.go
- `main()` --calls--> `serve()`  [INFERRED]
  cmd/fixtures/main.go → cmd/fixtures/serve.go

## Import Cycles
- None detected.

## Communities (30 total, 18 thin omitted)

### Community 0 - "testing.T"
Cohesion: 0.15
Nodes (19): originTransport(), rawOrigin(), TestDeclaredBodyCanBeRejectedWithoutDraining(), TestNativeHeadLimitOnPipelinedRequest(), TestNativeRequestHeadLimitsAreFinite(), TestNoOriginReuseOrReplay(), TestOriginBodiesCanBeBoundedAndTrailersDetected(), TestOriginInformationalResponsesCanBeRejected() (+11 more)

### Community 1 - "fixtures.md"
Cohesion: 0.22
Nodes (6): Synthetic fixture corpus, Executed evidence — 2026-12-22, Private fixture origin (ticket01), Reproduce the isolated demonstration, 01: Serve immutable fixtures from the private origin, Comments

### Community 2 - "scope-for-approval.md"
Cohesion: 0.09
Nodes (18): Content identity and verification before delivery, Fixed membership and origin fallback, Independent bounded shared work, Acceptance coverage index, Arithmetic and topology checks, Authority and reconciliations, Day-one verification, not additional product choices, Decisions still needing user closure (+10 more)

### Community 3 - "ArtifactRelay design review"
Cohesion: 0.20
Nodes (10): Acceptance criteria, ArtifactRelay design review, Confirmed constraints, Confirmed product and architecture decisions, Decision history, Decision sequence, Failure behavior, Remaining verification assumptions (+2 more)

### Community 4 - "ArtifactRelay: consolidated scope for final approval"
Cohesion: 0.22
Nodes (9): Acceptance and delivery, ArtifactRelay: consolidated scope for final approval, Final approval requested, Placement, concurrency and failure semantics, Product and deployment boundary, Resource and lifecycle contracts, Retrieval contract and guarantees, Security and observability boundary (+1 more)

### Community 6 - "ArtifactRelay: bounded, verified distributed artifact caching"
Cohesion: 0.18
Nodes (9): ArtifactRelay specification, ArtifactRelay: bounded, verified distributed artifact caching, Further Notes, Implementation Decisions, Out of Scope, Problem Statement, Solution, Testing Decisions (+1 more)

### Community 7 - "Day-one feasibility evidence"
Cohesion: 0.12
Nodes (16): Additional HTTP feasibility: passed run 004, Checks still uncompleted after resumption, Completed preliminary checks, Concurrent Redigo pool / actual sockets: passed live run 003, Day-one feasibility evidence, Earlier Grafana probe and corrected setup confounds, Failed setup/fixture attempts retained separately, Fixture tooling: implemented and verified (+8 more)

### Community 9 - "origin_demo.py"
Cohesion: 0.14
Nodes (7): docker(), main(), count(), launch(), request(), demo(), probe()

### Community 10 - "AGENTS.md"
Cohesion: 0.15
Nodes (12): After implementation, Agent skills, Banked usage resets, Before implementation, Context management, Domain docs, graphify, Issue tracker (+4 more)

### Community 11 - "main.go"
Cohesion: 0.09
Nodes (13): corpusSizes(), generate(), main(), TestCorpusGenerationVerificationAndPreservation(), verify(), newOrigin(), serve(), TestOriginRefusesMissingCorpus() (+5 more)

### Community 12 - "Domain docs"
Cohesion: 0.40
Nodes (4): Architecture decisions, Before exploring, Domain docs, Vocabulary

### Community 13 - "Issue tracker: Local Markdown"
Cohesion: 0.50
Nodes (3): Conventions, Issue tracker: Local Markdown, Publishing and reading

## Knowledge Gaps
- **1 isolated node(s):** `artifactrelay`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 130 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **18 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `Day-one feasibility evidence` connect `Day-one feasibility evidence` to `scope-for-approval.md`?**
  _High betweenness centrality (0.034) - this node is a cross-community bridge._
- **What connects `artifactrelay` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `scope-for-approval.md` be split into smaller, more focused modules?**
  _Cohesion score 0.09116809116809117 - nodes in this community are weakly interconnected._
- **Why does `ArtifactRelay design review` connect `ArtifactRelay design review` to `scope-for-approval.md`?**
  _High betweenness centrality (0.021) - this node is a cross-community bridge._
- **Should `Day-one feasibility evidence` be split into smaller, more focused modules?**
  _Cohesion score 0.125 - nodes in this community are weakly interconnected._
- **Why does `ArtifactRelay: consolidated scope for final approval` connect `ArtifactRelay: consolidated scope for final approval` to `scope-for-approval.md`?**
  _High betweenness centrality (0.019) - this node is a cross-community bridge._
- **Should `origin_demo.py` be split into smaller, more focused modules?**
  _Cohesion score 0.14153846153846153 - nodes in this community are weakly interconnected._