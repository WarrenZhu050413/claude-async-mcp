#!/usr/bin/env python3
"""
Entry point for the Terraform simulator.

Usage:
  python terraform.py -chdir examples init
  python terraform.py -chdir examples plan
  python terraform.py -chdir examples apply -auto-approve
  python terraform.py -chdir examples state list
  python terraform.py -chdir examples state show aws_vpc.main
  python terraform.py -chdir examples destroy -auto-approve
"""

import sys
import os

# Make sure the package is importable from this directory
sys.path.insert(0, os.path.dirname(__file__))

from terraform_sim.cli import main

sys.exit(main())
