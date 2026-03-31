#!/usr/bin/env python3
"""
一键：扫描 data/raw/ppt 下 PDF，对新增项执行 lecture-chain（render → scaffold → vision → llm，无字稿）。

等价于::

    python -m knowledge lecture-chain batch-from-raw

可在项目根目录直接::

    python scripts/lecture_batch_from_raw.py
    python scripts/lecture_batch_from_raw.py --dry-run
    python scripts/lecture_batch_from_raw.py --recursive
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from knowledge.lecture_chain.batch_from_raw import main

if __name__ == "__main__":
    raise SystemExit(main())
