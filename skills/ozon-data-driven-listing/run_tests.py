"""Run the full test suite from the project root.

Usage:
    python run_tests.py            # 全部测试
    python run_tests.py -v         # 详细模式
"""
from __future__ import annotations

import os
import sys
import unittest

ROOT = os.path.dirname(os.path.abspath(__file__))


def main(argv: list[str]) -> int:
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    os.chdir(ROOT)
    args = ["unittest", "discover", "-s", "tests", "-t", ".", "-p", "test_*.py"]
    args += argv[1:] or ["-v"]
    unittest.main(module=None, argv=args)
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
