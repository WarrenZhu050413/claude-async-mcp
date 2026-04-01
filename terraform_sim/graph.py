"""
Dependency Graph - determines the ORDER in which resources must be created or destroyed.

When you write:

  resource "aws_subnet" "public" {
    vpc_id = "${aws_vpc.main.id}"
    ...
  }

Terraform must create aws_vpc.main BEFORE aws_instance.public, because the subnet
needs the VPC's ID attribute, which only exists after the VPC is created.

We model this as a Directed Acyclic Graph (DAG):
  - Nodes are resource IDs like "aws_vpc.main"
  - An edge A -> B means "A depends on B" (B must be created first)

Topological sort gives us the creation order.
Reversed topological sort gives the destruction order (destroy dependents first).

We use Kahn's algorithm for the topological sort:
  1. Find all nodes with no incoming edges (no dependencies) -> start queue
  2. Process queue: output node, reduce in-degree of its dependents
  3. If a dependent reaches in-degree 0, add to queue
  4. If we can't process all nodes, there's a cycle (Terraform would error too)
"""

from collections import defaultdict, deque
from dataclasses import dataclass, field
from typing import Any

from .interpolation import extract_deps_from_value


class CyclicDependencyError(Exception):
    pass


@dataclass
class DependencyGraph:
    # node -> set of nodes it depends on  (forward edges)
    deps: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))
    # all known nodes
    nodes: set[str] = field(default_factory=set)

    def add_resource(self, resource_id: str, depends_on: set[str]) -> None:
        """Register a resource and its explicit dependencies."""
        self.nodes.add(resource_id)
        for dep in depends_on:
            self.deps[resource_id].add(dep)
            self.nodes.add(dep)

    def dependents_of(self, node: str) -> list[str]:
        """Which nodes depend ON this node? (reverse edges, needed for Kahn's)"""
        return [n for n, deps in self.deps.items() if node in deps]

    def creation_order(self) -> list[str]:
        """
        Topological sort: return nodes in order they should be CREATED.
        Dependencies come first.

        Algorithm: Kahn's (iterative BFS, no recursion, handles any size graph).
        """
        # in-degree = number of dependencies for each node
        in_degree: dict[str, int] = {n: 0 for n in self.nodes}
        for node in self.nodes:
            for dep in self.deps.get(node, set()):
                in_degree[node] = in_degree.get(node, 0)  # already initialised
            in_degree[node] = len(self.deps.get(node, set()))

        # Start with nodes that have no dependencies
        queue: deque[str] = deque(
            sorted(n for n, d in in_degree.items() if d == 0)
        )
        order: list[str] = []

        while queue:
            node = queue.popleft()
            order.append(node)
            # For every node that depends on this one, reduce its in-degree
            for dependent in sorted(self.dependents_of(node)):
                in_degree[dependent] -= 1
                if in_degree[dependent] == 0:
                    queue.append(dependent)

        if len(order) != len(self.nodes):
            # Find the cycle for a helpful error message
            remaining = self.nodes - set(order)
            raise CyclicDependencyError(
                f"Cycle detected among resources: {', '.join(sorted(remaining))}"
            )

        return order

    def destruction_order(self) -> list[str]:
        """
        Return nodes in the order they should be DESTROYED.
        This is simply the reverse of creation order:
        you must destroy dependents before destroying what they depend on.
        """
        return list(reversed(self.creation_order()))


# ---------------------------------------------------------------------------
# Build a graph from a parsed config
# ---------------------------------------------------------------------------

def build_graph(config: dict) -> DependencyGraph:
    """
    Scan all resources in the parsed config and build the dependency graph
    by looking for ${type.name.attr} interpolations in their attribute values.
    """
    graph = DependencyGraph()

    for resource_type, instances in config.get("resource", {}).items():
        for resource_name, attrs in instances.items():
            resource_id = f"{resource_type}.{resource_name}"
            deps = extract_deps_from_value(attrs)

            # Remove self-reference (shouldn't happen, but be safe)
            deps.discard(resource_id)

            graph.add_resource(resource_id, deps)

    return graph
