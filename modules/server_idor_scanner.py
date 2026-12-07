#!/usr/bin/env python3
"""
Standalone wrapper: re-exports core.idor_scanner for CLI use.
Usage:
    python3 modules/server_idor_scanner.py --base-url http://TARGET:PORT --email x@x.com --password test123
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.idor_scanner import run_from_cli

if __name__ == "__main__":
    run_from_cli()
