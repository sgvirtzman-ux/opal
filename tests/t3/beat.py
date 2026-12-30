"""Append a line to <file> every 10 seconds for <minutes>: does a background process outlive the turn that started it?

Usage: python3 tests/t3/beat.py <file> <minutes>
"""
import sys
import time
from datetime import datetime, timezone

path, end = sys.argv[1], time.monotonic() + float(sys.argv[2]) * 60
while time.monotonic() < end:
    with open(path, "a", encoding="utf-8") as f:
        f.write(datetime.now(timezone.utc).strftime("%H:%M:%SZ") + "\n")
    time.sleep(10)
