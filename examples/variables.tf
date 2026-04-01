variable "environment" {
  description = "Deployment environment (dev, staging, prod)"
  default     = "dev"
}

variable "region" {
  description = "AWS region to deploy into"
  default     = "us-east-1"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  default     = "10.0.0.0/16"
}

variable "instance_type" {
  description = "EC2 instance type"
  default     = "t2.micro"
}

variable "app_name" {
  description = "Application name, used as a prefix for resource names"
  default     = "myapp"
}
