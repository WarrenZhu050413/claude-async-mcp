"""
aws_iam_role - An IAM (Identity and Access Management) role.

IAM roles define what AWS services/users are ALLOWED to do. A role has:
  - A name (unique within account)
  - An assume_role_policy: a JSON document saying WHO can assume this role
    (e.g., "ec2.amazonaws.com" can assume this role -> used by EC2 instances)
  - Optionally, inline or attached policies saying WHAT they can do

The arn is deterministic (based on account + role name), which means
it can be partially predicted at plan time.
"""

import json as json_lib
from .base import AWSResource, ACCOUNT_ID, UNKNOWN


class AWSIAMRole(AWSResource):
    resource_type = "aws_iam_role"
    forces_replace = {"name"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        role_name = config.get("name", name)
        return {
            "id": role_name,
            "name": role_name,
            "arn": f"arn:aws:iam::{ACCOUNT_ID}:role/{role_name}",
            "unique_id": f"AROA{self._gen_id('').upper().replace('-', '')[:16]}",
            "path": config.get("path", "/"),
            "description": config.get("description", ""),
            "assume_role_policy": config.get("assume_role_policy", "{}"),
            "max_session_duration": config.get("max_session_duration", 3600),
            "permissions_boundary": config.get("permissions_boundary", ""),
            "force_detach_policies": config.get("force_detach_policies", False),
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
            "inline_policy": [],
            "managed_policy_arns": [],
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        role_name = config.get("name", name)
        return {
            "id": role_name,
            "name": role_name,
            "arn": f"arn:aws:iam::{ACCOUNT_ID}:role/{role_name}",  # known at plan time
            "unique_id": UNKNOWN,
            "path": config.get("path", "/"),
            "description": config.get("description", ""),
            "assume_role_policy": config.get("assume_role_policy", "{}"),
            "max_session_duration": config.get("max_session_duration", 3600),
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def update(self, name: str, old_attrs: dict, new_config: dict, state_attrs: dict) -> dict:
        # Role name can't change (forces_replace), but policy/tags can update in-place
        updated = dict(old_attrs)
        updated["assume_role_policy"] = new_config.get("assume_role_policy", old_attrs["assume_role_policy"])
        updated["description"] = new_config.get("description", old_attrs["description"])
        updated["max_session_duration"] = new_config.get("max_session_duration", old_attrs["max_session_duration"])
        updated["tags"] = new_config.get("tags", {})
        updated["tags_all"] = new_config.get("tags", {})
        return updated
