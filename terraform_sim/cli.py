"""
CLI - wires all modules together, implementing the terraform command interface.

Commands:
  init     - initialise working directory (create .terraform/, seed empty state)
  plan     - show what changes would be made
  apply    - execute the changes (with confirmation prompt)
  destroy  - destroy all managed infrastructure
  state    - inspect the state file

This module is the only one that does I/O, prints output, and exits with
meaningful codes. All the logic lives in the other modules.
"""

import json
import os
import sys
from typing import NoReturn

from .hcl_parser import parse_directory, HCLSyntaxError
from .interpolation import extract_variable_defaults, extract_locals, resolve_value
from .graph import build_graph, CyclicDependencyError
from .state import load_state, save_state
from .planner import generate_plan, render_plan, Plan, Change
from .aws import registry as aws_registry
from .aws.registry import UnknownResourceTypeError

# Colours (same as planner.py - kept local to avoid import circularity)
GREEN  = "\033[32m"
RED    = "\033[31m"
YELLOW = "\033[33m"
CYAN   = "\033[36m"
BOLD   = "\033[1m"
RESET  = "\033[0m"


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _parse_vars(var_args: list[str]) -> dict:
    """Parse -var 'key=value' arguments into a dict."""
    result = {}
    for v in var_args or []:
        if "=" not in v:
            print(f"{RED}Error:{RESET} -var must be in format 'key=value', got: {v!r}")
            sys.exit(1)
        k, _, val = v.partition("=")
        result[k.strip()] = val.strip()
    return result


def _load_config(directory: str) -> dict:
    """Parse all .tf files in directory, exit gracefully on error."""
    try:
        return parse_directory(directory)
    except FileNotFoundError as e:
        print(f"{RED}Error:{RESET} {e}")
        print("Run 'terraform init' first or create a .tf config file.")
        sys.exit(1)
    except HCLSyntaxError as e:
        print(f"{RED}Syntax Error:{RESET} {e}")
        sys.exit(1)


def _confirm(prompt: str) -> bool:
    """Ask for yes/no confirmation."""
    try:
        answer = input(f"\n{prompt} [yes/no]: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print("\nAborted.")
        return False
    return answer == "yes"


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

def cmd_init(args) -> int:
    """
    terraform init

    In real Terraform, this downloads provider plugins. Here we just:
    1. Create the .terraform directory
    2. Create an empty state file if one doesn't exist
    """
    directory = args.chdir or "."
    terraform_dir = os.path.join(directory, ".terraform")

    os.makedirs(terraform_dir, exist_ok=True)

    state_path = os.path.join(directory, "terraform.tfstate")
    if not os.path.exists(state_path):
        state = load_state(directory)  # creates empty state
        save_state(state, directory)
        print(f"{GREEN}Created empty terraform.tfstate{RESET}")

    # Check that .tf files exist and are parseable
    try:
        config = _load_config(directory)
        resource_count = sum(
            len(instances)
            for instances in config.get("resource", {}).values()
        )
        print(f"Found {resource_count} resource(s) in configuration.")
    except SystemExit:
        pass  # config errors are not fatal for init

    print(f"\n{BOLD}Terraform has been successfully initialized!{RESET}\n")
    print("You may now run:")
    print("  terraform plan    - to see what changes are needed")
    print("  terraform apply   - to apply those changes")
    return 0


def cmd_plan(args) -> int:
    """
    terraform plan

    Exits 0 if no changes, 2 if changes exist (useful in CI pipelines).
    """
    directory = args.chdir or "."
    config = _load_config(directory)
    state = load_state(directory)
    extra_vars = _parse_vars(getattr(args, "var", None))

    # Build and validate the dependency graph
    try:
        graph = build_graph(config)
        graph.creation_order()  # validates no cycles
    except CyclicDependencyError as e:
        print(f"{RED}Error:{RESET} {e}")
        return 1

    plan = generate_plan(config, state, extra_vars)
    print(render_plan(plan))

    return 2 if plan.has_changes else 0


def cmd_apply(args) -> int:
    """
    terraform apply

    1. Generate plan
    2. Show plan and ask for confirmation (unless --auto-approve)
    3. Execute changes in dependency order
    4. Save state after each resource operation
    """
    directory = args.chdir or "."
    config = _load_config(directory)
    state = load_state(directory)
    extra_vars = _parse_vars(getattr(args, "var", None))

    try:
        graph = build_graph(config)
        creation_order = graph.creation_order()
    except CyclicDependencyError as e:
        print(f"{RED}Error:{RESET} {e}")
        return 1

    plan = generate_plan(config, state, extra_vars)

    if not plan.has_changes:
        print(render_plan(plan))
        return 0

    # Show plan first
    print(render_plan(plan))

    # Confirm
    if not getattr(args, "auto_approve", False):
        if not _confirm("Do you want to perform these actions?"):
            print("\nApply cancelled.")
            return 0
        print()

    # Execute
    variables = extract_variable_defaults(config)
    if extra_vars:
        variables.update(extra_vars)
    locals_ = extract_locals(config, variables)

    added = changed = destroyed = 0

    # Process creates and updates in dependency order
    for resource_id in creation_order:
        parts = resource_id.split(".", 1)
        if len(parts) != 2:
            continue
        resource_type, resource_name = parts

        resource_config_block = (
            config.get("resource", {})
            .get(resource_type, {})
            .get(resource_name)
        )
        if resource_config_block is None:
            continue  # resource in graph but not in config (shouldn't happen)

        # Resolve interpolations NOW (state has been updated by prior resources)
        resolved_config = resolve_value(
            resource_config_block,
            variables, locals_,
            state.as_flat_attrs(),
        )

        # Find the matching plan change
        change = next(
            (c for c in plan.changes if c.resource_id == resource_id),
            None,
        )
        if change is None or change.action == "no-change":
            continue

        handler = aws_registry.get(resource_type)

        try:
            if change.action == "create":
                print(f"  {GREEN}Creating{RESET} {resource_id}...")
                attrs = handler.create(resource_name, resolved_config, state.as_flat_attrs())
                deps = [d for d in graph.deps.get(resource_id, set())]
                state.upsert_resource(resource_type, resource_name, attrs, deps)
                save_state(state, directory)
                print(f"  {GREEN}Created{RESET}  {resource_id} (id={attrs.get('id', '?')})")
                added += 1

            elif change.action in ("update", "replace"):
                current = state.get_resource(resource_type, resource_name)
                old_attrs = current.attributes if current else {}

                if change.action == "replace":
                    print(f"  {RED}Destroying{RESET} {resource_id} (replacement)...")
                    handler.destroy(resource_name, old_attrs)
                    state.remove_resource(resource_type, resource_name)
                    save_state(state, directory)

                print(f"  {YELLOW}Updating{RESET} {resource_id}...")
                attrs = handler.update(resource_name, old_attrs, resolved_config, state.as_flat_attrs())
                deps = [d for d in graph.deps.get(resource_id, set())]
                state.upsert_resource(resource_type, resource_name, attrs, deps)
                save_state(state, directory)
                print(f"  {YELLOW}Updated{RESET}  {resource_id}")
                changed += 1

        except Exception as e:
            print(f"\n{RED}Error applying {resource_id}:{RESET} {e}")
            print("State has been saved up to this point.")
            return 1

    # Process destroys (in reverse dependency order)
    for resource_id in graph.destruction_order():
        change = next(
            (c for c in plan.changes if c.resource_id == resource_id and c.action == "destroy"),
            None,
        )
        if not change:
            continue

        resource_type, resource_name = resource_id.split(".", 1)
        handler = aws_registry.get(resource_type)

        print(f"  {RED}Destroying{RESET} {resource_id}...")
        current = state.get_resource(resource_type, resource_name)
        if current:
            handler.destroy(resource_name, current.attributes)
            state.remove_resource(resource_type, resource_name)
            save_state(state, directory)
        print(f"  {RED}Destroyed{RESET}  {resource_id}")
        destroyed += 1

    print(
        f"\n{BOLD}Apply complete!{RESET} Resources: "
        f"{GREEN}{added} added{RESET}, "
        f"{YELLOW}{changed} changed{RESET}, "
        f"{RED}{destroyed} destroyed{RESET}."
    )
    return 0


def cmd_destroy(args) -> int:
    """
    terraform destroy

    Syntactic sugar: creates a "destroy everything" plan and applies it.
    We modify the plan by marking ALL current resources as destroys.
    """
    directory = args.chdir or "."
    state = load_state(directory)

    if not state.resources:
        print("No resources in state. Nothing to destroy.")
        return 0

    print(f"\n{RED}Terraform will destroy the following resources:{RESET}\n")
    for r in state.resources:
        print(f"  {RED}- {r.resource_id}{RESET}")

    print(f"\n{BOLD}Plan:{RESET} 0 to add, 0 to change, {RED}{len(state.resources)} to destroy{RESET}.")

    if not getattr(args, "auto_approve", False):
        if not _confirm("Do you really want to destroy all resources?"):
            print("\nDestroy cancelled.")
            return 0
        print()

    try:
        config = _load_config(directory)
        graph = build_graph(config)
        destruction_order = graph.destruction_order()
    except SystemExit:
        # If config is broken, destroy in arbitrary order
        destruction_order = [r.resource_id for r in state.resources]

    destroyed = 0
    for resource_id in destruction_order:
        parts = resource_id.split(".", 1)
        if len(parts) != 2:
            continue
        resource_type, resource_name = parts
        current = state.get_resource(resource_type, resource_name)
        if not current:
            continue

        try:
            handler = aws_registry.get(resource_type)
        except UnknownResourceTypeError:
            pass  # still remove from state even if handler is unknown

        print(f"  {RED}Destroying{RESET} {resource_id}...")
        state.remove_resource(resource_type, resource_name)
        save_state(state, directory)
        print(f"  {RED}Destroyed{RESET}  {resource_id}")
        destroyed += 1

    print(f"\n{BOLD}Destroy complete!{RESET} Resources: {RED}{destroyed} destroyed{RESET}.")
    return 0


def cmd_state(args) -> int:
    """terraform state list | show <resource>"""
    directory = args.chdir or "."
    state = load_state(directory)

    if args.state_command == "list":
        ids = state.list_resource_ids()
        if not ids:
            print("No resources in state.")
        else:
            for rid in ids:
                print(rid)

    elif args.state_command == "show":
        if not args.resource_id:
            print(f"{RED}Error:{RESET} 'state show' requires a resource ID, e.g.: aws_vpc.main")
            return 1
        resource = state.get_by_id(args.resource_id)
        if resource is None:
            print(f"{RED}Error:{RESET} No resource '{args.resource_id}' in state.")
            return 1
        _print_state_resource(resource)

    return 0


def _print_state_resource(resource) -> None:
    """Pretty-print a resource's attributes in HCL-ish format."""
    print(f'\n# {resource.resource_id}')
    print(f'resource "{resource.type}" "{resource.name}" {{')
    for key, val in sorted(resource.attributes.items()):
        _print_attr(key, val, indent=2)
    print("}")
    if resource.dependencies:
        print(f"\n  Dependencies: {', '.join(resource.dependencies)}")
    print()


def _print_attr(key: str, val, indent: int) -> None:
    pad = " " * indent
    if isinstance(val, dict):
        if not val:
            print(f"{pad}{key} = {{}}")
        else:
            print(f"{pad}{key} = {{")
            for k, v in sorted(val.items()):
                _print_attr(k, v, indent + 2)
            print(f"{pad}}}")
    elif isinstance(val, list):
        if not val:
            print(f"{pad}{key} = []")
        elif all(isinstance(v, dict) for v in val):
            for item in val:
                print(f"{pad}{key} {{")
                for k, v in sorted(item.items()):
                    _print_attr(k, v, indent + 2)
                print(f"{pad}}}")
        else:
            inner = ", ".join(json.dumps(v) for v in val)
            print(f"{pad}{key} = [{inner}]")
    elif isinstance(val, bool):
        print(f"{pad}{key} = {'true' if val else 'false'}")
    elif isinstance(val, str):
        print(f'{pad}{key} = "{val}"')
    else:
        print(f"{pad}{key} = {val}")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(
        prog="terraform",
        description="Terraform simulator - learn how AWS + Terraform work",
    )
    parser.add_argument(
        "-chdir",
        metavar="DIR",
        default=".",
        help="Switch to DIR before running",
    )

    sub = parser.add_subparsers(dest="command", required=True)

    # init
    sub.add_parser("init", help="Prepare working directory")

    # plan
    plan_p = sub.add_parser("plan", help="Show execution plan")
    plan_p.add_argument("-var", action="append", metavar="'key=value'")

    # apply
    apply_p = sub.add_parser("apply", help="Apply changes")
    apply_p.add_argument("-auto-approve", dest="auto_approve", action="store_true")
    apply_p.add_argument("-var", action="append", metavar="'key=value'")

    # destroy
    destroy_p = sub.add_parser("destroy", help="Destroy all managed infrastructure")
    destroy_p.add_argument("-auto-approve", dest="auto_approve", action="store_true")

    # state
    state_p = sub.add_parser("state", help="State inspection")
    state_sub = state_p.add_subparsers(dest="state_command", required=True)
    state_sub.add_parser("list", help="List resources in state")
    show_p = state_sub.add_parser("show", help="Show a specific resource")
    show_p.add_argument("resource_id", nargs="?")

    args = parser.parse_args(argv)

    dispatch = {
        "init":    cmd_init,
        "plan":    cmd_plan,
        "apply":   cmd_apply,
        "destroy": cmd_destroy,
        "state":   cmd_state,
    }
    return dispatch[args.command](args)
