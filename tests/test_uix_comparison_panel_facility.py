"""Exercise the Facility Location comparison DOM and its judgment gates."""

import subprocess
from pathlib import Path

import pytest


def test_facility_location_comparison_panel():
    runner = Path(__file__).with_name("uix_comparison_panel_facility_runner.js")
    try:
        result = subprocess.run(["node", str(runner)], capture_output=True, text=True, timeout=30, check=False)
    except FileNotFoundError:
        pytest.skip("Node.js not available")
    if "Cannot find module 'jsdom'" in result.stderr:
        pytest.skip("jsdom not installed (run: npm ci)")
    assert result.returncode == 0, result.stderr