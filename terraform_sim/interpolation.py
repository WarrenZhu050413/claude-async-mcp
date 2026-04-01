"""
Interpolation - resolves ${...} expressions inside HCL strings.

Real Terraform's expression language is much richer, but the most important
patterns are the ones you'll use in every config:

  ${var.name}              -> look up a variable default / CLI override
  ${local.name}            -> look up a local value
  ${aws_vpc.main.id}       -> look up a resource attribute from state

How it works:
  - We scan every string value in the parsed config for ${...} patterns.
  - We route each expression to the right resolver.
  - If a resource attribute is referenced but that resource hasn't been
    applied yet, we return the sentinel "(known after apply)". This is
    exactly what real Terraform shows in `plan` output.

The second pass (resource-to-resource) is why terraform apply processes
resources in dependency order - by the time we interpolate aws_instance.web's
subnet_id, aws_subnet.public must already be in state.
"""

import re
from typing import Any

INTERP_RE = re.compile(r"\$\{([^}]+)\}")

KNOWN_AFTER_APPLY = "(known after apply)"


def resolve_value(
    value: Any,
    variables: dict,
    locals_: dict,
    state_resources: dict,  # {"aws_vpc.main": {"id": "vpc-abc123", ...}}
) -> Any:
    """
    Recursively walk a parsed config value and resolve all ${...} expressions.
    Works on strings, lists, and dicts.
    """
    if isinstance(value, str):
        return _resolve_string(value, variables, locals_, state_resources)
    if isinstance(value, list):
        return [resolve_value(v, variables, locals_, state_resources) for v in value]
    if isinstance(value, dict):
        return {k: resolve_value(v, variables, locals_, state_resources) for k, v in value.items()}
    return value  # number, bool, None - pass through unchanged


def resolve_config(
    config: dict,
    variables: dict,
    locals_: dict,
    state_resources: dict,
) -> dict:
    """
    Walk the entire parsed config and resolve interpolations everywhere.
    Returns a new dict with all ${...} expressions replaced.
    """
    return resolve_value(config, variables, locals_, state_resources)


def extract_variable_defaults(config: dict) -> dict:
    """Pull default values from all `variable` blocks."""
    defaults = {}
    for name, block in config.get("variable", {}).items():
        if "default" in block:
            defaults[name] = block["default"]
    return defaults


def extract_locals(config: dict, variables: dict) -> dict:
    """
    Evaluate `locals` block. Locals can reference variables but not resources
    (that would be circular). We do a single-pass resolve here.
    """
    raw_locals = config.get("locals", {})
    return {
        k: _resolve_string(v, variables, {}, {}) if isinstance(v, str) else v
        for k, v in raw_locals.items()
    }


def extract_deps_from_value(value: Any) -> set[str]:
    """
    Scan a config value for resource references like ${aws_vpc.main.id}.
    Returns a set of resource IDs like {"aws_vpc.main"}.
    This is used by graph.py to build the dependency graph.
    """
    deps: set[str] = set()
    _collect_deps(value, deps)
    return deps


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _resolve_string(
    s: str,
    variables: dict,
    locals_: dict,
    state_resources: dict,
) -> str:
    """
    Replace all ${...} in a string.
    If the entire string is one interpolation, return the typed value (not str).
    """
    # Special case: the whole string is one interpolation -> return typed value
    m = INTERP_RE.fullmatch(s.strip())
    if m:
        return _resolve_expr(m.group(1).strip(), variables, locals_, state_resources)

    # Otherwise substitute inline
    def replacer(match: re.Match) -> str:
        result = _resolve_expr(match.group(1).strip(), variables, locals_, state_resources)
        return str(result)

    return INTERP_RE.sub(replacer, s)


def _resolve_expr(
    expr: str,
    variables: dict,
    locals_: dict,
    state_resources: dict,
) -> Any:
    """
    Resolve a single expression like:
      var.region
      local.env
      aws_vpc.main.id
    """
    parts = expr.split(".")

    if parts[0] == "var" and len(parts) >= 2:
        name = parts[1]
        if name in variables:
            return variables[name]
        raise ValueError(f"Variable '{name}' not found (no default and not set via -var)")

    if parts[0] == "local" and len(parts) >= 2:
        name = parts[1]
        if name in locals_:
            return locals_[name]
        raise ValueError(f"Local '{name}' not defined")

    # Resource attribute reference: type.name.attr (3 parts)
    if len(parts) == 3:
        resource_id = f"{parts[0]}.{parts[1]}"
        attr = parts[2]
        if resource_id in state_resources:
            attrs = state_resources[resource_id]
            if attr in attrs:
                return attrs[attr]
            return KNOWN_AFTER_APPLY
        return KNOWN_AFTER_APPLY  # resource not yet applied

    # Unrecognised expression - return as-is
    return f"${{{expr}}}"


def _collect_deps(value: Any, deps: set[str]) -> None:
    """Recursively collect resource dependency IDs from a value."""
    if isinstance(value, str):
        for m in INTERP_RE.finditer(value):
            expr = m.group(1).strip()
            parts = expr.split(".")
            # Resource refs look like: type.name.attr  (not var.x or local.x)
            if len(parts) == 3 and parts[0] not in ("var", "local", "module"):
                deps.add(f"{parts[0]}.{parts[1]}")
    elif isinstance(value, list):
        for item in value:
            _collect_deps(item, deps)
    elif isinstance(value, dict):
        for v in value.values():
            _collect_deps(v, deps)
