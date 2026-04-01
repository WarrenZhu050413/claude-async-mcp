"""
aws_s3_bucket - Simple Storage Service bucket.

S3 buckets are globally unique across ALL AWS accounts. The bucket name is
the primary identifier and, once set, cannot be changed (forces replacement).

Unlike EC2 resources, S3 buckets are region-aware but globally named.
The bucket ARN doesn't include a region or account ID - just the name.
"""

from .base import AWSResource, REGION, UNKNOWN


class AWSS3Bucket(AWSResource):
    resource_type = "aws_s3_bucket"
    forces_replace = {"bucket"}

    def create(self, name: str, config: dict, state_attrs: dict) -> dict:
        bucket_name = config.get("bucket", name)
        return {
            "id": bucket_name,
            "arn": f"arn:aws:s3:::{bucket_name}",
            "bucket": bucket_name,
            "bucket_domain_name": f"{bucket_name}.s3.amazonaws.com",
            "bucket_regional_domain_name": f"{bucket_name}.s3.{REGION}.amazonaws.com",
            "hosted_zone_id": "Z3AQBSTGFYJSTF",  # us-east-1 S3 hosted zone
            "region": REGION,
            "request_payer": "BucketOwner",
            "versioning": [{"enabled": False, "mfa_delete": False}],
            "logging": [],
            "website": [],
            "cors_rule": [],
            "lifecycle_rule": [],
            "replication_configuration": [],
            "server_side_encryption_configuration": [],
            "object_lock_configuration": [],
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
            "force_destroy": config.get("force_destroy", False),
        }

    def plan_attributes(self, name: str, config: dict) -> dict:
        bucket_name = config.get("bucket", name)
        return {
            "id": bucket_name,  # known at plan time (it's the bucket name!)
            "arn": f"arn:aws:s3:::{bucket_name}",
            "bucket": bucket_name,
            "bucket_domain_name": f"{bucket_name}.s3.amazonaws.com",
            "bucket_regional_domain_name": f"{bucket_name}.s3.{REGION}.amazonaws.com",
            "region": REGION,
            "tags": config.get("tags", {}),
            "tags_all": config.get("tags", {}),
        }
