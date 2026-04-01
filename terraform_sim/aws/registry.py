"""
Resource Registry - maps resource type strings to handler instances.

When Terraform reads `resource "aws_vpc" "main" { ... }`, it looks up
"aws_vpc" in its provider registry to find the right CRUD implementation.
This module simulates that registry.
"""

from .vpc import AWSVPC
from .subnet import AWSSubnet
from .security_group import AWSSecurityGroup
from .instance import AWSInstance
from .s3_bucket import AWSS3Bucket
from .iam_role import AWSIAMRole
from .base import AWSResource


class UnknownResourceTypeError(Exception):
    pass


# Instantiate one handler per resource type (they're stateless)
_REGISTRY: dict[str, AWSResource] = {
    cls.resource_type: cls()  # type: ignore[abstract]
    for cls in [AWSVPC, AWSSubnet, AWSSecurityGroup, AWSInstance, AWSS3Bucket, AWSIAMRole]
}


def get(resource_type: str) -> AWSResource:
    if resource_type not in _REGISTRY:
        supported = ", ".join(sorted(_REGISTRY))
        raise UnknownResourceTypeError(
            f"Unsupported resource type: '{resource_type}'\n"
            f"Supported types: {supported}"
        )
    return _REGISTRY[resource_type]


def list_types() -> list[str]:
    return sorted(_REGISTRY.keys())
