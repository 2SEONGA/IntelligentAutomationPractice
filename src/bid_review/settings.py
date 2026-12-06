from __future__ import annotations

from pathlib import Path
from typing import Any

import os

import yaml

PROJECT_ROOT = Path(__file__).resolve().parents[2]
CONFIG_DIR = PROJECT_ROOT / "config"


def load_settings(path: str | Path = CONFIG_DIR / "settings.yaml") -> dict[str, Any]:
    with Path(path).open(encoding="utf-8") as handle:
        return yaml.safe_load(handle) or {}


def load_config(name: str) -> dict[str, Any]:
    """Load `config/<name>.yaml` (agents, tasks, policy, settings)."""
    return load_settings(CONFIG_DIR / f"{name}.yaml")


COMPANY_PATH_ENV = "BID_REVIEW_COMPANY_PATH"


def default_company_path() -> Path | None:
    """회사 역량 원자료 경로. 진입점(웹·CLI·스크립트·LangGraph)과 실행 위치에 관계없이 같은 파일을 쓴다.

    우선순위: 환경변수 BID_REVIEW_COMPANY_PATH → 자동 갱신 파일(company_generated_file)
    → 기본 회사 자료(company_profile_file, data/company/company). 상대경로는 프로젝트 루트 기준. 없으면 None.
    """
    env = os.environ.get(COMPANY_PATH_ENV)
    settings = load_settings()
    # 자동 갱신된 회사 정보(기본 회사 자료 + 나라장터 업체정보 + 낙찰 실적 추정)가 있으면 그것을 쓴다.
    candidates = [env] if env else [settings.get("company_generated_file"), settings.get("company_profile_file") or "data/company/company"]
    for configured in filter(None, candidates):
        path = Path(configured).expanduser()
        path = path if path.is_absolute() else PROJECT_ROOT / path
        if path.is_file():
            return path.resolve()
    return None


def resolve_company_path(company_path: str | Path | None) -> Path | None:
    """명시한 경로가 있으면 그것을, 없으면 기본 회사 자료를 쓴다. 명시한 경로가 없는 파일이면 오류."""
    if company_path:
        path = Path(company_path).expanduser().resolve()
        if not path.is_file():
            raise FileNotFoundError(path)
        return path
    if not os.environ.get(COMPANY_PATH_ENV):
        from .company_refresh import ensure_fresh  # 지연 import: company_refresh가 settings를 쓴다
        ensure_fresh()  # 회사 정보 자동 갱신(오래됐을 때만). 실패해도 검토는 계속
    return default_company_path()
