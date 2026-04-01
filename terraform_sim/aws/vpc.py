"""
aws_vpc - Virtual Private Cloud

A VPC is the foundational networking resource in AWS. Everything else
(subnets, instances, etc.) lives inside a VPC. The key attribute is
`cidr_block`, which defines the IP address range for the whole VPC.

Changing cidr_block forces replacement - you can't resize a VPC in-place.

Real attributes documented at:
  https://registry.terraform.io/providers/hashicorp/aws/latest/docs/resources/vpc
"""

from .base import AWSResource, ACCOUNT_ID, REGION, UNKNOWN


class AWSVPC(AWSResource):
    resource_type = "aws_vpc"
    forces_replace = {"cidr_block"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        vpc_id = self._gen_id("vpc")
        return {
            "id": vpc_id,
            "arn": self._gen_arn("ec2", f"vpc/{vpc_id}"),
            "cidr_block": config["cidr_block"],
            "enable_dns_hostnames": config.get("enable_dns_hostnames", False),
            "enable_dns_support": config.get("enable_dns_support", True),
            "instance_tenancy": config.get("instance_tenancy", "default"),
            "main_route_table_id": self._gen_id("rtb"),
            "default_network_acl_id": self._gen_id("acl"),
            "default_security_group_id": self._gen_id("sg"),
            "dhcp_options_id": self._gen_id("dopt"),
            "owner_id": ACCOUNT_ID,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        return {
            "id": UNKNOWN,
            "arn": UNKNOWN,
            "cidr_block": config["cidr_block"],
            "enable_dns_hostnames": config.get("enable_dns_hostnames", False),
            "enable_dns_support": config.get("enable_dns_support", True),
            "instance_tenancy": config.get("instance_tenancy", "default"),
            "main_route_table_id": UNKNOWN,
            "default_network_acl_id": UNKNOWN,
            "default_security_group_id": UNKNOWN,
            "dhcp_options_id": UNKNOWN,
            "owner_id": ACCOUNT_ID,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }
