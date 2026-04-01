"""
State management - mirrors the real terraform.tfstate file format.

The state file is the source of truth for what Terraform *thinks* exists in
your infrastructure. It's a JSON file with this rough shape:

  {
    "version": 4,
    "serial": 3,               <-- incremented on every write (optimistic locking)
    "lineage": "<uuid>",       <-- unique ID for this state file
    "outputs": {},
    "resources": [
      {
        "mode": "managed",
        "type": "aws_vpc",
        "name": "main",
        "provider": "...",
        "instances": [
          {
            "attributes": { "id": "vpc-abc123", "cidr_block": "10.0.0.0/16", ... },
            "dependencies": ["aws_subnet.public"]
          }
        ]
      }
    ]
  }

Why does state exist?
  - Terraform needs to know what it previously created so it can detect drift
    (someone changed something outside Terraform) and generate correct plans.
  - Without state, Terraform would try to create everything fresh every time.

The `serial` field is key to understanding state locking:
  If two people run `terraform apply` concurrently, the second one will see
  that the serial it read is lower than what's in the remote state and abort.
"""

import json
import os
import uuid
from dataclasses import dataclass, field
from typing import Any


STATE_FILE = "terraform.tfstate"
STATE_VERSION = 4


@dataclass
class StateResource:
    type: str
    name: str
    attributes: dict[str, Any]
    dependencies: list[str] = field(default_factory=list)

    @property
    def resource_id(self) -> str:
        return f"{self.type}.{self.name}"

    def to_dict(self) -> dict:
        return {
            "mode": "managed",
            "type": self.type,
            "name": self.name,
            "provider": f'provider["registry.terraform.io/hashicorp/aws"]',
            "instances": [
                {
                    "schema_version": 1,
                    "attributes": self.attributes,
                    "dependencies": sorted(self.dependencies),
                }
            ],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "StateResource":
        instance = d["instances"][0]
        return cls(
            type=d["type"],
            name=d["name"],
            attributes=instance["attributes"],
            dependencies=instance.get("dependencies", []),
        )


@dataclass
class TerraformState:
    version: int = STATE_VERSION
    terraform_version: str = "1.5.0-sim"
    serial: int = 0
    lineage: str = field(default_factory=lambda: str(uuid.uuid4()))
    outputs: dict = field(default_factory=dict)
    resources: list[StateResource] = field(default_factory=list)

    # ── Dict-like access ──────────────────────────────────────────────────

    def get_resource(self, resource_type: str, name: str) -> StateResource | None:
        for r in self.resources:
            if r.type == resource_type and r.name == name:
                return r
        return None

    def get_by_id(self, resource_id: str) -> StateResource | None:
        """Look up by "aws_vpc.main" style ID."""
        parts = resource_id.split(".", 1)
        if len(parts) != 2:
            return None
        return self.get_resource(parts[0], parts[1])

    def upsert_resource(
        self,
        resource_type: str,
        name: str,
        attributes: dict,
        dependencies: list[str] | None = None,
    ) -> None:
        existing = self.get_resource(resource_type, name)
        if existing:
            existing.attributes = attributes
            existing.dependencies = dependencies or []
        else:
            self.resources.append(
                StateResource(
                    type=resource_type,
                    name=name,
                    attributes=attributes,
                    dependencies=dependencies or [],
                )
            )

    def remove_resource(self, resource_type: str, name: str) -> None:
        self.resources = [
            r for r in self.resources
            if not (r.type == resource_type and r.name == name)
        ]

    def list_resource_ids(self) -> list[str]:
        return sorted(r.resource_id for r in self.resources)

    # ── As a flat dict for interpolation ─────────────────────────────────

    def as_flat_attrs(self) -> dict[str, dict[str, Any]]:
        """
        Returns {"aws_vpc.main": {"id": "vpc-abc", ...}, ...}
        Used by the interpolation module to resolve ${aws_vpc.main.id}.
        """
        return {r.resource_id: r.attributes for r in self.resources}

    # ── Serialisation ─────────────────────────────────────────────────────

    def to_dict(self) -> dict:
        return {
            "version": self.version,
            "terraform_version": self.terraform_version,
            "serial": self.serial,
            "lineage": self.lineage,
            "outputs": self.outputs,
            "resources": [r.to_dict() for r in self.resources],
        }

    @classmethod
    def from_dict(cls, d: dict) -> "TerraformState":
        return cls(
            version=d.get("version", STATE_VERSION),
            terraform_version=d.get("terraform_version", "1.5.0-sim"),
            serial=d.get("serial", 0),
            lineage=d.get("lineage", str(uuid.uuid4())),
            outputs=d.get("outputs", {}),
            resources=[StateResource.from_dict(r) for r in d.get("resources", [])],
        )


# ---------------------------------------------------------------------------
# Load / Save
# ---------------------------------------------------------------------------

def load_state(directory: str = ".") -> TerraformState:
    """
    Load state from terraform.tfstate in the given directory.
    Returns an empty state if the file doesn't exist yet (before first apply).
    """
    path = os.path.join(directory, STATE_FILE)
    if not os.path.exists(path):
        return TerraformState()
    with open(path) as f:
        data = json.load(f)
    return TerraformState.from_dict(data)


def save_state(state: TerraformState, directory: str = ".") -> None:
    """
    Write state to disk, incrementing the serial number.
    Real Terraform writes state after EACH resource operation (not at the end)
    so that a crash mid-apply doesn't lose track of what was created.
    We do the same - callers should save after each resource.
    """
    state.serial += 1
    path = os.path.join(directory, STATE_FILE)
    with open(path, "w") as f:
        json.dump(state.to_dict(), f, indent=2, default=str)
        f.write("\n")
