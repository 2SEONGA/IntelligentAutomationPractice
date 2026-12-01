"""Create the local RAG indexes required after cloning the repository.

This script is deliberately cross-platform: run it with the project's Python
interpreter on macOS or Windows.  Generated indexes remain under outputs/rag/
and are never committed to Git.

Examples:
    .venv/bin/python scripts/setup_rag.py                         # macOS
    .\\.venv\\Scripts\\python.exe scripts\\setup_rag.py            # Windows
    ... setup_rag.py --semantic                                    # OpenAI embeddings too
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import sys


PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from bid_review.rag.corpus import write_local_corpus  # noqa: E402
from bid_review.rag.retriever import build_keyword_index  # noqa: E402
from bid_review.rag.semantic import build_semantic_index  # noqa: E402


def _has_openai_key() -> bool:
    if os.getenv("OPENAI_API_KEY"):
        return True
    try:
        from dotenv import dotenv_values

        return bool(dotenv_values(PROJECT_ROOT / ".env").get("OPENAI_API_KEY"))
    except Exception:
        return False


def _remove_stale_semantic_index(output_dir: Path) -> list[str]:
    """A corpus rebuild invalidates its vector-to-chunk correspondence.

    Keep the embedding cache: it is safe to reuse and avoids charging again for
    identical text.  Only the derived matrix and its metadata must be rebuilt.
    """
    matrix = output_dir / "embeddings.npy"
    metadata = output_dir / "embeddings_meta.json"
    chunks = output_dir / "chunks.jsonl"
    if matrix.is_file() and metadata.is_file():
        try:
            meta = json.loads(metadata.read_text(encoding="utf-8"))
            if meta.get("chunks_sha256") == hashlib.sha256(chunks.read_bytes()).hexdigest():
                return []  # Same corpus: keep the valid, potentially costly semantic index.
        except (OSError, ValueError):
            pass

    removed: list[str] = []
    for name in ("embeddings.npy", "embeddings_meta.json"):
        path = output_dir / name
        if path.is_file():
            path.unlink()
            removed.append(name)
    return removed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clone 후 필요한 RAG 코퍼스·키워드 색인을 만들고, 선택 시 OpenAI 의미 색인까지 생성합니다."
    )
    parser.add_argument("--semantic", action="store_true",
                        help="OPENAI_API_KEY를 사용해 의미(임베딩) 검색 색인도 생성합니다. API 비용이 발생할 수 있습니다.")
    parser.add_argument("--input-dir", type=Path, default=PROJECT_ROOT / "data/input",
                        help="RFP PDF 입력 폴더 (기본: data/input)")
    parser.add_argument("--output-dir", type=Path, default=PROJECT_ROOT / "outputs/rag",
                        help="생성한 로컬 색인 폴더 (기본: outputs/rag, Git 제외)")
    args = parser.parse_args()

    input_dir = args.input_dir.resolve()
    output_dir = args.output_dir.resolve()
    if not input_dir.is_dir():
        parser.error(f"입력 폴더를 찾을 수 없습니다: {input_dir}")
    if args.semantic and not _has_openai_key():
        parser.error("--semantic에는 .env 또는 환경변수의 OPENAI_API_KEY가 필요합니다.")

    output_dir.mkdir(parents=True, exist_ok=True)
    manifest = write_local_corpus(output_dir, input_dir)
    keyword_count = build_keyword_index(output_dir / "chunks.jsonl", output_dir / "retrieval.sqlite3")

    stale_semantic = _remove_stale_semantic_index(output_dir)
    result: dict[str, object] = {
        "output_dir": str(output_dir),
        "source_count": manifest["source_count"],
        "chunk_count": manifest["chunk_count"],
        "keyword_indexed_chunks": keyword_count,
        "errors": manifest["errors"],
        "semantic": "not_requested",
    }
    if args.semantic:
        result["semantic"] = build_semantic_index(output_dir / "chunks.jsonl", output_dir)
    elif stale_semantic:
        result["semantic"] = "removed_stale_index; run again with --semantic to recreate it"

    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
