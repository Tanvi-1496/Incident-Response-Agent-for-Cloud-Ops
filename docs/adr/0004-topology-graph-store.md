# ADR-0004: NetworkX + PostgreSQL for the topology graph (no Neo4j in MVP)

**Status:** Accepted

**Context.** Blast-radius analysis and correlation need a dependency graph of services, pods, nodes, deployments and incidents. The demo environment has tens to low hundreds of nodes.

**Decision.** Build the graph in-process with NetworkX from the Kubernetes API and OpenTelemetry service-graph metrics; persist snapshots (nodes, edges, timestamps) in PostgreSQL. Access it through a `TopologyStore` interface.

**Alternatives considered.** Neo4j — powerful Cypher queries and good for large, long-lived graphs, but adds a JVM service (memory pressure on a laptop) for traversals that take milliseconds in memory at this scale.

**Consequences.** Fewer moving parts. If a measured need appears (graph size, historical graph queries), a Neo4j implementation of `TopologyStore` can be added without touching callers.
