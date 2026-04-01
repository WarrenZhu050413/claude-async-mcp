"""
aws_security_group - A virtual firewall for EC2 instances.

Security groups have ingress (inbound) and egress (outbound) rules.
Each rule block specifies: port range, protocol, and source/destination CIDRs.

In HCL, ingress/egress are nested blocks, so the parser produces a list of dicts:

  resource "aws_security_group" "web" {
    vpc_id = "${aws_vpc.main.id}"

    ingress {
      from_port   = 80
      to_port     = 80
      protocol    = "tcp"
      cidr_blocks = ["0.0.0.0/0"]
    }

    egress {
      from_port   = 0
      to_port     = 0
      protocol    = "-1"
      cidr_blocks = ["0.0.0.0/0"]
    }
  }
"""

from .base import AWSResource, ACCOUNT_ID, REGION, UNKNOWN


class AWSSecurityGroup(AWSResource):
    resource_type = "aws_security_group"
    forces_replace = {"vpc_id", "name"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        sg_id = self._gen_id("sg")
        return {
            "id": sg_id,
            "arn": self._gen_arn("ec2", f"security-group/{sg_id}"),
            "name": config.get("name", name),
            "description": config.get("description", "Managed by Terraform"),
            "vpc_id": config.get("vpc_id", ""),
            "owner_id": ACCOUNT_ID,
            "ingress": self._normalize_rules(config.get("ingress", [])),
            "egress": self._normalize_rules(config.get("egress", [])),
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        return {
            "id": UNKNOWN,
            "arn": UNKNOWN,
            "name": config.get("name", name),
            "description": config.get("description", "Managed by Terraform"),
            "vpc_id": config.get("vpc_id", UNKNOWN),
            "owner_id": ACCOUNT_ID,
            "ingress": self._normalize_rules(config.get("ingress", [])),
            "egress": self._normalize_rules(config.get("egress", [])),
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }

    def _normalize_rules(self, rules) -> list:
        """Ensure rules is always a list of dicts (parser may give a single dict)."""
        if isinstance(rules, dict):
            rules = [rules]
        normalized = []
        for r in rules:
            normalized.append({
                "from_port": r.get("from_port", 0),
                "to_port": r.get("to_port", 0),
                "protocol": r.get("protocol", "-1"),
                "cidr_blocks": r.get("cidr_blocks", []),
                "ipv6_cidr_blocks": r.get("ipv6_cidr_blocks", []),
                "prefix_list_ids": r.get("prefix_list_ids", []),
                "security_groups": r.get("security_groups", []),
                "self": r.get("self", False),
                "description": r.get("description", ""),
            })
        return normalized
