"""새로 clone한 뒤 필요한 검색 색인을 한 번에 만든다(outputs/rag, Git 제외).

    python scripts/setup_indexes.py              # OpenAI 키가 있으면 의미 검색·과거 사업 색인까지
    python scripts/setup_indexes.py --no-openai  # 키가 있어도 키 없는 색인만(비용 없음)

순서
1. 문서 RAG 코퍼스 + 키워드(FTS5) 색인      scripts/setup_rag.py (= build_rag_corpus.py → build_rag_search_index.py)
2. 회사 자료 키워드 색인                    scripts/build_company_rag_index.py
3. (OpenAI 키) 문서 의미 검색 색인           scripts/setup_rag.py --semantic (= build_semantic_index.py)
4. (OpenAI 키) T3 과거 사업 색인            scripts/build_past_projects.py --index-only (data/past_rfps, 나라장터 호출 없음)
검토할 문서(RFP·공고문)는 검토를 실행할 때 T1.5가 자동으로 색인에 넣는다.
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def has_openai_key() -> bool:
    if os.getenv("OPENAI_API_KEY"):
        return True
    try:
        from dotenv import dotenv_values  # noqa: PLC0415
        return bool(dotenv_values(ROOT / ".env").get("OPENAI_API_KEY"))
    except Exception:  # noqa: BLE001
        return False


def run(label: str, *args: str) -> bool:
    print(f"\n[{label}] python {' '.join(args)}", flush=True)
    env = {**os.environ, "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", ""), "PYTHONUTF8": "1"}
    ok = subprocess.run([sys.executable, *args], cwd=ROOT, env=env).returncode == 0
    print(f"[{label}] {'완료' if ok else '실패'}", flush=True)
    return ok


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--no-openai", action="store_true", help="OpenAI 키가 있어도 의미 검색·과거 사업 색인은 만들지 않는다")
    args = parser.parse_args()
    openai = has_openai_key() and not args.no_openai
    results = {"1 문서 RAG(키워드)": run("1 문서 RAG 코퍼스·키워드 색인", "scripts/setup_rag.py"),
               "2 회사 자료 색인": run("2 회사 자료 키워드 색인", "scripts/build_company_rag_index.py")}
    if openai:
        results["3 문서 의미 검색"] = run("3 문서 의미 검색 색인(OpenAI)", "scripts/setup_rag.py", "--semantic")
        results["4 과거 사업 색인"] = run("4 T3 과거 사업 색인(OpenAI)", "scripts/build_past_projects.py", "--index-only")
    else:
        print("\n[3·4] OpenAI 키가 없어(또는 --no-openai) 의미 검색·과거 사업 색인은 건너뜀 → 키워드 검색만, T3는 unavailable")
    print("\n요약: " + ", ".join(f"{k} {'○' if v else '×'}" for k, v in results.items()))
    sys.exit(0 if all(results.values()) else 1)


if __name__ == "__main__":
    main()
