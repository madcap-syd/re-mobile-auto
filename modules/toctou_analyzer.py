#!/usr/bin/env python3
"""Standalone wrapper for core.toctou_analyzer"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from core.toctou_analyzer import run_from_cli
if __name__ == "__main__":
    run_from_cli()
