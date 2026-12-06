"""LangGraph 그래프 그림(mermaid)을 코드에서 만들어 docs/final_project/langgraph_graph.md와 README에 넣는다.

    python scripts/draw_langgraph.py          # 문서 갱신
    python scripts/draw_langgraph.py --check  # 문서가 코드와 같은지 확인(다르면 종료 코드 1)
"""
from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bid_review.rag.workflow import create_bid_review_graph  # noqa: E402

DOC = ROOT / "docs/final_project/langgraph_graph.md"
README = ROOT / "README.md"
START, END = "<!-- langgraph-graph:start -->", "<!-- langgraph-graph:end -->"


def mermaid() -> str:
    return create_bid_review_graph().get_graph().draw_mermaid().strip()


def block() -> str:
    return f"{START}\n```mermaid\n{mermaid()}\n```\n{END}"


def doc_text() -> str:
    return ("# LangGraph 그래프\n\n`create_bid_review_graph().get_graph().draw_mermaid()`로 만든 그림이다"
            "(`python scripts/draw_langgraph.py`로 다시 만든다). 실선은 고정 Edge, 점선은 조건부 Edge다.\n\n"
            + block() + "\n")


def replace_block(text: str) -> str:
    return re.sub(re.escape(START) + ".*?" + re.escape(END), lambda _: block(), text, flags=re.S)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    readme = README.read_text(encoding="utf-8")
    if args.check:
        ok = DOC.read_text(encoding="utf-8") == doc_text() and replace_block(readme) == readme and START in readme
        print("그래프 그림이 코드와 같습니다." if ok else "그래프 그림이 코드와 다릅니다: python scripts/draw_langgraph.py")
        sys.exit(0 if ok else 1)
    DOC.write_text(doc_text(), encoding="utf-8")
    README.write_text(replace_block(readme), encoding="utf-8")
    print(f"갱신: {DOC.relative_to(ROOT)}, README.md")


if __name__ == "__main__":
    main()
