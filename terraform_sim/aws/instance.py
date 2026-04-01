"""
aws_instance - An EC2 (Elastic Compute Cloud) virtual machine.

This is the most complex resource because it has the most attributes.
Key points:
  - Requires an AMI (Amazon Machine Image) - the OS image ID
  - Lives in a subnet, so depends on aws_subnet
  - Can belong to security groups
  - Gets a private IP from the subnet's CIDR range
  - Gets a public IP if map_public_ip_on_launch is true on the subnet
  - Changing the AMI or instance type requires replacement (can't resize in-place)

Interesting attributes generated on creation:
  - private_ip: random IP within the subnet CIDR (simplified: just picked a fixed offset)
  - public_ip: a simulated elastic IP
  - private_dns: internal AWS DNS name
  - public_dns: external AWS DNS name
"""

import random
from .base import AWSResource, ACCOUNT_ID, REGION, UNKNOWN


class AWSInstance(AWSResource):
    resource_type = "aws_instance"
    forces_replace = {"ami", "instance_type", "subnet_id"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        instance_id = self._gen_id("i")
        private_ip = self._pick_private_ip(config.get("subnet_id", ""))
        public_ip = f"54.{random.randint(1,254)}.{random.randint(1,254)}.{random.randint(1,254)}"

        return {
            "id": instance_id,
            "arn": self._gen_arn("ec2", f"instance/{instance_id}"),
            "ami": config["ami"],
            "instance_type": config["instance_type"],
            "subnet_id": config.get("subnet_id", ""),
            "vpc_security_group_ids": config.get("vpc_security_group_ids", []),
            "iam_instance_profile": config.get("iam_instance_profile", ""),
            "key_name": config.get("key_name", ""),
            "user_data": config.get("user_data", ""),
            "private_ip": private_ip,
            "public_ip": public_ip,
            "private_dns": f"ip-{private_ip.replace('.', '-')}.{REGION}.compute.internal",
            "public_dns": f"ec2-{public_ip.replace('.', '-')}.{REGION}.compute.amazonaws.com",
            "availability_zone": config.get("availability_zone", "us-east-1a"),
            "instance_state": "running",
            "cpu_core_count": self._cpu_cores(config["instance_type"]),
            "cpu_threads_per_core": 2,
            "ebs_optimized": config.get("ebs_optimized", False),
            "monitoring": config.get("monitoring", False),
            "root_block_device": [{
                "volume_id": self._gen_id("vol"),
                "volume_type": "gp2",
                "volume_size": 8,
                "delete_on_termination": True,
                "encrypted": False,
                "iops": 100,
            }],
            "disable_api_termination": False,
            "source_dest_check": True,
            "tenancy": "default",
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        return {
            "id": UNKNOWN,
            "arn": UNKNOWN,
            "ami": config["ami"],
            "instance_type": config["instance_type"],
            "subnet_id": config.get("subnet_id", UNKNOWN),
            "vpc_security_group_ids": config.get("vpc_security_group_ids", [UNKNOWN]),
            "iam_instance_profile": config.get("iam_instance_profile", ""),
            "private_ip": UNKNOWN,
            "public_ip": UNKNOWN,
            "private_dns": UNKNOWN,
            "public_dns": UNKNOWN,
            "instance_state": UNKNOWN,
            "availability_zone": UNKNOWN,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def update(self, name: str, old_attrs: dict, new_config: dict, state_attrs: dict) -> dict:
        # Tags can be updated in-place; other changes force replacement
        if self._needs_replace(old_attrs, new_config):
            return self.create(name, new_config, state_attrs)
        # In-place update: just refresh tags and security groups
        updated = dict(old_attrs)
        updated["tags"] = new_config.get("tags", {})
        updated["tags_all"] = new_config.get("tags", {})
        updated["vpc_security_group_ids"] = new_config.get(
            "vpc_security_group_ids", old_attrs["vpc_security_group_ids"]
        )
        return updated

    def _pick_private_ip(self, subnet_id: str) -> str:
        # We can't know the subnet CIDR here easily, so simulate a 10.0.x.x address
        return f"10.0.{random.randint(0, 254)}.{random.randint(4, 254)}"

    def _cpu_cores(self, instance_type: str) -> int:
        cores = {"t2.micro": 1, "t2.small": 1, "t2.medium": 2, "t3.micro": 1,
                 "m5.large": 1, "m5.xlarge": 2, "c5.large": 1, "c5.xlarge": 2}
        return cores.get(instance_type, 1)
