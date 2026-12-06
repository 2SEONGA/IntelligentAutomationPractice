"""예전 검토를 지금 규칙으로 다시 돌린다(웹 '다시 실행'과 같은 명령, 한 건씩 차례로).

    python scripts/rerun_reviews.py            # 다시 돌릴 대상만 보여준다(실행하지 않음)
    python scripts/rerun_reviews.py --run      # 실제로 다시 돌린다
    python scripts/rerun_reviews.py --run --before 2026-12-07   # 이 날짜 전에 만든 검토만

- 대상: outputs/web 아래 검토 폴더 중 원본 제안요청서(rfp.pdf)가 있는 것.
- 결재에 올렸거나 본부장이 결정한 건은 건드리지 않는다(결재 기록이 새 보고서와 어긋나지 않게). --include-approved로 포함.
- 같은 폴더에 새 보고서가 추가되고, 예전 보고서는 그대로 남는다(웹 화면에는 최신 보고서가 보인다).
- 웹 서버가 검토를 돌리는 중이면 겹치지 않게 서버를 끄고 실행한다.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from bid_review.web import jobs, runs  # noqa: E402

LOCKED = {"결재 대기", "결정 완료", "승인", "반려", "보류 결정"}


def latest_report(case: Path) -> Path | None:
    reports = [p for p in case.glob("*.json") if runs._is_report(p)]
    return max(reports, key=lambda p: p.stat().st_mtime) if reports else None


def targets(before: str | None, include_approved: bool) -> list[tuple[Path, str]]:
    found = []
    for case in sorted((runs.OUTPUTS / "web").glob("*")):
        if not case.is_dir() or not (case / "rfp.pdf").is_file():
            continue
        report = latest_report(case)
        made = datetime.fromtimestamp(report.stat().st_mtime).date().isoformat() if report else "-"
        if before and report and made >= before:
            continue
        status = runs.workflow(case)["status"]
        if status in LOCKED and not include_approved:
            print(f"  건너뜀(결재 진행 중: {status}) {case.name}")
            continue
        found.append((case, made))
    return found


def main() -> None:
    parser = argparse.ArgumentParser(description="예전 검토를 지금 규칙으로 다시 돌린다")
    parser.add_argument("--run", action="store_true", help="실제로 실행(없으면 대상만 보여줌)")
    parser.add_argument("--before", help="이 날짜(YYYY-MM-DD) 전에 만든 검토만")
    parser.add_argument("--include-approved", action="store_true", help="결재 중·결정된 건도 포함")
    args = parser.parse_args()
    items = targets(args.before, args.include_approved)
    print(f"다시 돌릴 검토 {len(items)}건")
    for case, made in items:
        upload = runs._read_json(case / "upload.json") or {}
        print(f"  {made}  {upload.get('rfp_name') or case.name}")
    if not args.run:
        print("\n실행하려면 --run 을 붙이세요.")
        return
    env = {**os.environ, "PYTHONUTF8": "1", "PYTHONPATH": str(ROOT / "src") + os.pathsep + os.environ.get("PYTHONPATH", "")}
    done = failed = 0
    for i, (case, _) in enumerate(items, 1):
        upload = runs._read_json(case / "upload.json") or {}
        options = {"mode": upload.get("mode") or "offline", "notice": runs.notice_file(case) is not None}
        print(f"\n[{i}/{len(items)}] {upload.get('rfp_name') or case.name}", flush=True)
        result = subprocess.run(jobs.build_command(case, options), cwd=ROOT, env=env, text=True, encoding="utf-8",
                                errors="replace", capture_output=True)
        last = [line for line in result.stdout.splitlines() if line.startswith("[LangGraph]") or "[실패]" in line]
        print("  " + (last[-1] if last else result.stdout.strip().splitlines()[-1:] and result.stdout.strip().splitlines()[-1] or ""))
        if result.returncode == 0:
            done += 1
            report = latest_report(case)
            if report:
                data = json.loads(report.read_text(encoding="utf-8"))
                print(f"  → {data.get('decision_label') or data.get('decision_status')}")
        else:
            failed += 1
            print("  실패: " + (result.stdout + result.stderr).strip()[-400:])
    print(f"\n완료 {done}건, 실패 {failed}건")


if __name__ == "__main__":
    main()
