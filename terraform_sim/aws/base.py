"""
Base class for all AWS resource handlers.

Every resource type (aws_vpc, aws_instance, etc.) subclasses AWSResource.
The contract is:
  - create()  : called when terraform apply creates a new resource
  - update()  : called when an attribute changed and update is possible in-place
  - destroy() : called when terraform destroy removes the resource
  - plan_attributes() : called during `terraform plan` to show what attrs will
                        look like BEFORE actually applying (some are unknowable)

The `forces_replace` class variable lists attributes whose change requires
destroy + recreate (rather than an in-place update). Real examples:
  - aws_vpc: changing cidr_block requires a new VPC
  - aws_instance: changing ami requires a new instance
"""

import uuid
from abc import ABC, abstractmethod
from typing import Any

# These constants are used by all resource handlers to build realistic ARNs
ACCOUNT_ID = "123456789012"
REGION = "us-east-1"


class AWSResource(ABC):
    resource_type: str = ""          # e.g. "aws_vpc"
    forces_replace: set[str] = set() # attrs that require destroy+recreate

    # ── Contract ──────────────────────────────────────────────────────────

    @abstractmethod
    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        """
        Simulate resource creation. Returns the full attributes dict that
        will be stored in terraform.tfstate.

        `state_attrs` is the flat attribute map of all currently applied
        resources, used to resolve references like vpc_id.
        """
        ...

    def update(self, name: str, old_attrs: dict, new_config: dict, state_attrs: dict) -> dict:
        """
        Simulate an in-place update. Default: destroy then recreate.
        Override in resource types that support true in-place updates
        (e.g. updating tags on an EC2 instance doesn't require replacement).
        """
        return self.create(name, new_config, state_attrs)

    def destroy(self, name: str, attrs: dict) -> None:
        """
        Simulate resource destruction. In a real provider this would make
        DELETE API calls. Here we just validate and print a log line.
        The actual removal from state is handled by the executor.
        """
        pass  # default: nothing special needed

    @abstractmethod
    def plan_attributes(self, name: str, config: dict) -> dict:
        """
        Return attributes as they would look AFTER apply, but replace
        any values that can't be known before creation with the sentinel
        string "(known after apply)".

        This is what `terraform plan` shows for + creates.
        """
        ...

    # ── Helpers ───────────────────────────────────────────────────────────

    def _gen_id(self, prefix: str) -> str:
        """Generate a realistic AWS-style resource ID."""
        suffix = uuid.uuid4().hex[:8]
        return f"{prefix}-{suffix}"

    def _gen_arn(self, service: str, resource: str) -> str:
        return f"arn:aws:{service}:{REGION}:{ACCOUNT_ID}:{resource}"

    def _needs_replace(self, old_attrs: dict, new_config: dict) -> bool:
        """Check if any force-replace attributes have changed."""
        for attr in self.forces_replace:
            if old_attrs.get(attr) != new_config.get(attr):
                return True
        return False


UNKNOWN = "(known after apply)"
