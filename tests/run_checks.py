"""
tests/run_checks.py — Automated acceptance checks for Sahay.
Delegates to tests/evaluate.py for the exact 11 assessment scenarios.
"""
import sys
import os

project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, project_root)

from tests.evaluate import run_evaluation

if __name__ == "__main__":
    success = run_evaluation()
    sys.exit(0 if success else 1)
