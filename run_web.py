"""웹페이지 실행: `.venv/bin/python run_web.py` → http://127.0.0.1:8000"""
from pathlib import Path
import os
import sys
import threading
import webbrowser

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT / "src"))
os.environ.setdefault("PYTHONUTF8", "1")
URL = "http://127.0.0.1:8000"

def _newest(paths) -> float:
    return max((p.stat().st_mtime for base in paths for p in ([base] if base.is_file() else base.rglob("*")) if p.is_file()),
               default=0.0)


def ensure_web_build() -> None:
    """화면 코드(web/src)가 빌드 결과(web/dist)보다 새로우면 다시 빌드한다. git pull 뒤 예전 화면이 뜨는 문제를 막는다."""
    import shutil
    import subprocess
    web = ROOT / "web"
    built = web / "dist/index.html"
    stale = not built.is_file() or _newest([web / "src", web / "index.html", web / "package.json"]) > built.stat().st_mtime
    if not stale:
        return
    npm = shutil.which("npm")  # Windows는 npm.cmd
    if not npm:
        if built.is_file():
            print("[경고] 화면 코드가 바뀌었지만 npm이 없어 다시 빌드하지 못했습니다. 예전 화면이 보일 수 있어요: cd web && npm run build")
            return
        raise SystemExit("웹 화면이 빌드되지 않았습니다. Node.js 설치 후 실행하세요: cd web && npm install && npm run build")
    print("화면 코드가 바뀌어 웹 화면을 다시 빌드합니다(1분 정도)...")
    if not (web / "node_modules").is_dir():
        subprocess.run([npm, "install"], cwd=web, check=False)
    result = subprocess.run([npm, "run", "build"], cwd=web, check=False)
    if result.returncode != 0:
        if built.is_file():
            print("[경고] 웹 화면 빌드에 실패해 예전 화면으로 실행합니다. cd web && npm run build 로 오류를 확인하세요.")
        else:
            raise SystemExit("웹 화면 빌드 실패: cd web && npm install && npm run build 로 오류를 확인하세요.")


if __name__ == "__main__":
    ensure_web_build()
    try:
        import uvicorn
        from bid_review.web.app import create_app
    except ModuleNotFoundError as exc:
        raise SystemExit(f"필수 패키지 '{exc.name}'가 없습니다. .venv/bin/pip install -e . 를 실행하세요.") from exc
    threading.Timer(1.5, webbrowser.open, args=(URL,)).start()
    print(f"공공 SI 입찰 검토 웹페이지: {URL}  (종료: Ctrl+C)")
    uvicorn.run(create_app(), host="127.0.0.1", port=8000, log_level="warning")
