# Outputs are values that Terraform prints after apply.
# In real configs, they're used to pass values between modules,
# or just to display useful info (IPs, ARNs, etc.) after apply.

output "vpc_id" {
  description = "The ID of the VPC"
  value       = "${aws_vpc.main.id}"
}

output "web_server_public_ip" {
  description = "Public IP of the web server"
  value       = "${aws_instance.web.public_ip}"
}

output "web_server_public_dns" {
  description = "Public DNS of the web server"
  value       = "${aws_instance.web.public_dns}"
}

output "assets_bucket_arn" {
  description = "ARN of the S3 assets bucket"
  value       = "${aws_s3_bucket.assets.arn}"
}
