"""
aws_subnet - A subnet inside a VPC.

Subnets carve the VPC CIDR into smaller ranges and are tied to an
Availability Zone. Resources like EC2 instances are launched into subnets,
not VPCs directly.

The vpc_id attribute is typically set via interpolation:
  vpc_id = "${aws_vpc.main.id}"

This creates the dependency: aws_vpc.main must exist before aws_subnet.public.
"""

from .base import AWSResource, ACCOUNT_ID, REGION, UNKNOWN


_AZS = ["us-east-1a", "us-east-1b", "us-east-1c"]
_AZ_INDEX = 0  # round-robin across AZs


class AWSSubnet(AWSResource):
    resource_type = "aws_subnet"
    forces_replace = {"vpc_id", "cidr_block", "availability_zone"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        global _AZ_INDEX
        subnet_id = self._gen_id("subnet")
        az = config.get("availability_zone", _AZS[_AZ_INDEX % len(_AZS)])
        _AZ_INDEX += 1

        return {
            "id": subnet_id,
            "arn": self._gen_arn("ec2", f"subnet/{subnet_id}"),
            "vpc_id": config["vpc_id"],
            "cidr_block": config["cidr_block"],
            "availability_zone": az,
            "availability_zone_id": az.replace("-", "") + "1",
            "map_public_ip_on_launch": config.get("map_public_ip_on_launch", False),
            "assign_ipv6_address_on_creation": False,
            "default_for_az": False,
            "available_ip_address_count": 251,
            "owner_id": ACCOUNT_ID,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        return {
            "id": UNKNOWN,
            "arn": UNKNOWN,
            "vpc_id": config.get("vpc_id", UNKNOWN),
            "cidr_block": config["cidr_block"],
            "availability_zone": config.get("availability_zone", UNKNOWN),
            "availability_zone_id": UNKNOWN,
            "map_public_ip_on_launch": config.get("map_public_ip_on_launch", False),
            "assign_ipv6_address_on_creation": False,
            "default_for_az": False,
            "available_ip_address_count": UNKNOWN,
            "owner_id": ACCOUNT_ID,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }
