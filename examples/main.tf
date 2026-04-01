# ============================================================
# A realistic 3-tier web application infrastructure.
#
# Dependency chain (read bottom-up = creation order):
#
#   aws_iam_role.ec2_role      (no deps)
#   aws_vpc.main               (no deps)
#     aws_subnet.public        (needs vpc)
#       aws_security_group.web (needs vpc)
#         aws_instance.web     (needs subnet + sg + iam)
#   aws_s3_bucket.assets       (no deps)
# ============================================================

locals {
  name_prefix = "${var.app_name}-${var.environment}"
  common_tags = {
    Environment = "${var.environment}"
    ManagedBy   = "terraform-sim"
    App         = "${var.app_name}"
  }
}

# ── Networking ────────────────────────────────────────────────────────────

resource "aws_vpc" "main" {
  cidr_block           = "${var.vpc_cidr}"
  enable_dns_hostnames = true
  enable_dns_support   = true

  tags = {
    Name        = "${local.name_prefix}-vpc"
    Environment = "${var.environment}"
  }
}

resource "aws_subnet" "public" {
  vpc_id                  = "${aws_vpc.main.id}"
  cidr_block              = "10.0.1.0/24"
  map_public_ip_on_launch = true

  tags = {
    Name = "${local.name_prefix}-public-subnet"
    Tier = "public"
  }
}

resource "aws_security_group" "web" {
  name        = "${local.name_prefix}-web-sg"
  description = "Allow HTTP and SSH inbound traffic"
  vpc_id      = "${aws_vpc.main.id}"

  ingress {
    description = "HTTP from internet"
    from_port   = 80
    to_port     = 80
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  ingress {
    description = "SSH from anywhere (use a bastion in prod!)"
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
  }

  egress {
    description = "All outbound traffic"
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }

  tags = {
    Name = "${local.name_prefix}-web-sg"
  }
}

# ── IAM ───────────────────────────────────────────────────────────────────

resource "aws_iam_role" "ec2_role" {
  name        = "${local.name_prefix}-ec2-role"
  description = "IAM role for EC2 instances"

  # This policy says: EC2 service is allowed to assume this role
  assume_role_policy = "{\"Version\":\"2012-10-17\",\"Statement\":[{\"Effect\":\"Allow\",\"Principal\":{\"Service\":\"ec2.amazonaws.com\"},\"Action\":\"sts:AssumeRole\"}]}"

  tags = {
    Name = "${local.name_prefix}-ec2-role"
  }
}

# ── Compute ───────────────────────────────────────────────────────────────

resource "aws_instance" "web" {
  ami           = "ami-0c55b159cbfafe1f0"
  instance_type = "${var.instance_type}"
  subnet_id     = "${aws_subnet.public.id}"

  vpc_security_group_ids = ["${aws_security_group.web.id}"]
  iam_instance_profile   = "${aws_iam_role.ec2_role.name}"

  tags = {
    Name = "${local.name_prefix}-web-server"
    Role = "web"
  }
}

# ── Storage ───────────────────────────────────────────────────────────────

resource "aws_s3_bucket" "assets" {
  bucket        = "${var.app_name}-assets-${var.environment}"
  force_destroy = true

  tags = {
    Name    = "Assets bucket"
    Purpose = "static-assets"
  }
}
