from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from config import load_env
from extractors import extract_text
from fallback_extractor import fallback_extract
from llm import llm_extract
from schema_utils import load_schema, normalize_result


def main() -> None:
    if len(sys.argv) < 2:
        raise SystemExit("用法：python scripts/test_extract.py /path/to/bp.pdf")
    load_env()
    doc = extract_text(sys.argv[1])
    raw = llm_extract(doc.text, doc.filename) if "--llm" in sys.argv else fallback_extract(doc.text, doc.filename)
    result = normalize_result(raw, doc.filename, load_schema())
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

