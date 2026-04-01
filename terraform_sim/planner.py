"""
Planner - the heart of `terraform plan`.

Given:
  - desired: the config from your .tf files (what you WANT)
  - current: the terraform.tfstate (what currently EXISTS)

The planner diffs them and produces a list of Change objects.

Three kinds of changes:
  CREATE  (+)   resource in config, not in state
  DESTROY (-)   resource in state, not in config
  UPDATE  (~)   resource in both, but attributes differ
  REPLACE (-/+) update required, but a force-replace attribute changed

Key insight: Terraform doesn't actually call the AWS API during plan.
It just computes what WOULD happen. This is safe to run repeatedly.
The planner uses plan_attributes() (not create()) to show values
before they exist - some will be "(known after apply)".
"""

from dataclasses import dataclass, field
from typing import Any, Literal

from .state import TerraformState
from .interpolation import (
    resolve_value,
    extract_variable_defaults,
    extract_locals,
    KNOWN_AFTER_APPLY,
)
from .graph import build_graph
from .aws import registry as aws_registry


# ANSI colour codes - no external deps needed
GREEN  = "\033[32m"
RED    = "\033[31m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"
BOLD   = "\033[1m"
DIM    = "\033[2m"
RESET  = "\033[0m"


# ---------------------------------------------------------------------------
# Data model for a plan
# ---------------------------------------------------------------------------

@dataclass
class AttributeDiff:
    key: str
    before: Any
    after: Any
    forces_replace: bool = False

    def is_changed(self) -> bool:
        return self.before != self.after


@dataclass
class Change:
    action: Literal["create", "update", "destroy", "replace", "no-change"]
    resource_type: str
    resource_name: str
    before: dict | None      # current state attributes (None for creates)
    after: dict | None       # desired attributes (None for destroys)
    attribute_diffs: list[AttributeDiff] = field(default_factory=list)

    @property
    def resource_id(self) -> str:
        return f"{self.resource_type}.{self.resource_name}"

    @property
    def symbol(self) -> str:
        return {
            "create":    f"{GREEN}+{RESET}",
            "destroy":   f"{RED}-{RESET}",
            "update":    f"{YELLOW}~{RESET}",
            "replace":   f"{RED}-{RESET}/{GREEN}+{RESET}",
            "no-change": " ",
        }[self.action]

    @property
    def action_label(self) -> str:
        labels = {
            "create":    f"{GREEN}will be created{RESET}",
            "destroy":   f"{RED}will be destroyed{RESET}",
            "update":    f"{YELLOW}will be updated in-place{RESET}",
            "replace":   f"{RED}must be replaced{RESET}",
            "no-change": "is unchanged",
        }
        return labels[self.action]


@dataclass
class Plan:
    changes: list[Change] = field(default_factory=list)

    @property
    def creates(self) -> int:
        return sum(1 for c in self.changes if c.action == "create")

    @property
    def updates(self) -> int:
        return sum(1 for c in self.changes if c.action in ("update", "replace"))

    @property
    def destroys(self) -> int:
        return sum(1 for c in self.changes if c.action in ("destroy", "replace"))

    @property
    def has_changes(self) -> bool:
        return any(c.action != "no-change" for c in self.changes)


# ---------------------------------------------------------------------------
# Plan generation
# ---------------------------------------------------------------------------

def generate_plan(
    config: dict,
    state: TerraformState,
    extra_vars: dict | None = None,
) -> Plan:
    """
    Core planning algorithm. Steps:
      1. Resolve variables (defaults + CLI overrides)
      2. Evaluate locals
      3. Resolve interpolations using current state attributes
      4. For each resource in config: compare with state -> create/update
      5. For each resource in state: if absent from config -> destroy
    """
    # Step 1-2: Variables and locals
    variables = extract_variable_defaults(config)
    if extra_vars:
        variables.update(extra_vars)
    locals_ = extract_locals(config, variables)

    # Step 3: Resolve all interpolations using current state
    state_attrs = state.as_flat_attrs()
    resolved = resolve_value(
        config.get("resource", {}),
        variables, locals_, state_attrs,
    )

    changes: list[Change] = []
    config_resource_ids: set[str] = set()

    # Step 4: Creates and updates
    for resource_type, instances in resolved.items():
        handler = aws_registry.get(resource_type)

        for resource_name, resource_config in instances.items():
            resource_id = f"{resource_type}.{resource_name}"
            config_resource_ids.add(resource_id)

            current_resource = state.get_resource(resource_type, resource_name)

            if current_resource is None:
                # CREATE: resource doesn't exist in state yet
                planned_attrs = handler.plan_attributes(resource_name, resource_config)
                changes.append(Change(
                    action="create",
                    resource_type=resource_type,
                    resource_name=resource_name,
                    before=None,
                    after=planned_attrs,
                    attribute_diffs=_diff_attrs({}, planned_attrs, handler.forces_replace),
                ))
            else:
                # UPDATE or REPLACE: compare current state with desired config.
                # Use plan_attributes() to normalize the config (e.g. security
                # group rules become lists), then skip attributes where the
                # desired value is UNKNOWN (computed by AWS, not user-controlled).
                planned_attrs = handler.plan_attributes(resource_name, resource_config)
                desired_for_diff = {
                    k: v for k, v in planned_attrs.items()
                    if v != KNOWN_AFTER_APPLY
                }
                diffs = _diff_attrs(
                    current_resource.attributes,
                    desired_for_diff,
                    handler.forces_replace,
                )
                # Only flag attributes the user explicitly configured (after is not None).
                # Attributes in state-only (after=None) are computed by AWS - skip them.
                changed_diffs = [d for d in diffs if d.is_changed() and d.after is not None]

                if not changed_diffs:
                    continue  # no-op, don't add to changes

                needs_replace = any(d.forces_replace for d in changed_diffs)
                action = "replace" if needs_replace else "update"
                changes.append(Change(
                    action=action,
                    resource_type=resource_type,
                    resource_name=resource_name,
                    before=current_resource.attributes,
                    after=planned_attrs,
                    attribute_diffs=changed_diffs,
                ))

    # Step 5: Destroys - resources in state that are no longer in config
    for state_resource in state.resources:
        if state_resource.resource_id not in config_resource_ids:
            changes.append(Change(
                action="destroy",
                resource_type=state_resource.type,
                resource_name=state_resource.name,
                before=state_resource.attributes,
                after=None,
                attribute_diffs=_diff_attrs(state_resource.attributes, {}, set()),
            ))

    return Plan(changes=changes)


def _diff_attrs(
    before: dict,
    after: dict,
    forces_replace_keys: set[str],
) -> list[AttributeDiff]:
    """
    Compute per-attribute diffs between before and after.
    Only include keys that appear in either dict.
    """
    all_keys = sorted(set(before) | set(after))
    diffs = []
    for key in all_keys:
        b = before.get(key)
        a = after.get(key)
        diffs.append(AttributeDiff(
            key=key,
            before=b,
            after=a,
            forces_replace=(key in forces_replace_keys and b != a and b is not None),
        ))
    return diffs


# ---------------------------------------------------------------------------
# Plan rendering
# ---------------------------------------------------------------------------

def render_plan(plan: Plan) -> str:
    """
    Render the plan as coloured text, mimicking real `terraform plan` output.
    """
    if not plan.has_changes:
        return (
            f"\n{GREEN}No changes.{RESET} Your infrastructure matches the configuration.\n\n"
            "Terraform has compared your real infrastructure against your configuration\n"
            "and found no differences, so no changes are needed.\n"
        )

    lines = ["\nTerraform used the selected providers to generate the following execution"]
    lines.append("plan. Resource actions are indicated with the following symbols:")
    lines.append(f"  {GREEN}+{RESET} create")
    lines.append(f"  {RED}-{RESET} destroy")
    lines.append(f"  {YELLOW}~{RESET} update in-place")
    lines.append(f"  {RED}-{RESET}/{GREEN}+{RESET} destroy and then create replacement")
    lines.append("\nTerraform will perform the following actions:\n")

    for change in plan.changes:
        _render_change(change, lines)

    lines.append(
        f"\n{BOLD}Plan:{RESET} "
        f"{GREEN}{plan.creates} to add{RESET}, "
        f"{YELLOW}{plan.updates} to change{RESET}, "
        f"{RED}{plan.destroys} to destroy{RESET}."
    )
    return "\n".join(lines)


def _render_change(change: Change, lines: list[str]) -> None:
    """Render a single resource change block."""
    lines.append(
        f"  # {BOLD}{change.resource_id}{RESET} {change.action_label}"
    )
    lines.append(f"  {change.symbol} resource \"{change.resource_type}\" \"{change.resource_name}\" {{")

    attrs = change.after if change.action in ("create", "update", "replace") else change.before
    if attrs:
        for key, val in sorted(attrs.items()):
            diff = next((d for d in change.attribute_diffs if d.key == key), None)
            formatted_val = _format_val(val)

            if diff and diff.is_changed() and change.action in ("update", "replace"):
                lines.append(
                    f"      {YELLOW}~{RESET} {key} = {_format_val(diff.before)} {YELLOW}->{RESET} {formatted_val}"
                    + (f"  {RED}# forces replacement{RESET}" if diff.forces_replace else "")
                )
            elif change.action == "create":
                color = GREEN
                lines.append(f"      {color}+{RESET} {key} = {formatted_val}")
            elif change.action == "destroy":
                lines.append(f"      {RED}-{RESET} {key} = {formatted_val}")
            else:
                lines.append(f"        {key} = {formatted_val}")

    lines.append(f"  {change.symbol} }}")
    lines.append("")


def _format_val(val: Any) -> str:
    """Format a value for plan output, similar to Terraform's style."""
    if val is None:
        return "null"
    if val == "(known after apply)":
        return f"{CYAN}(known after apply){RESET}"
    if isinstance(val, bool):
        return "true" if val else "false"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return f'"{val}"'
    if isinstance(val, list):
        if not val:
            return "[]"
        inner = ", ".join(_format_val(v) for v in val)
        return f"[{inner}]"
    if isinstance(val, dict):
        if not val:
            return "{}"
        inner = ", ".join(f"{k} = {_format_val(v)}" for k, v in sorted(val.items()))
        return f"{{{inner}}}"
    return repr(val)
