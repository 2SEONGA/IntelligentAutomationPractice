"""FastAPI app: notices → CLI subprocess → SSE progress → results, checklist, approvals and decisions."""
from __future__ import annotations

from datetime import datetime
import hashlib
import json
import re
import shutil
import threading
import time
from typing import Literal
from urllib.parse import urlsplit
from uuid import uuid4

from dotenv import dotenv_values
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .. import company_refresh
from ..settings import PROJECT_ROOT, load_config
from . import criteria, langgraph_job, notices, runs
from .dashboard import compute_dashboard
from .jobs import JobBusy, JobManager, build_command

MAX_UPLOAD_BYTES = 50 * 1024 * 1024
LOCAL_HOSTS = ("127.0.0.1", "localhost")
WEB_DIST = PROJECT_ROOT / "web/dist"
WEB_FOLDER = re.compile(r"^\d{8}_\d{6}_[0-9a-f]{6}$")
ROLES = {"staff": "사업기획 담당자", "director": "사업본부장"}
ROLE_NOTE = "시작 화면의 역할 선택은 아직 보안 인증이 아닙니다. 같은 PC의 누구든 역할을 고를 수 있고, 실제 운영 때는 사내 계정 로그인으로 바꿉니다."
BUSY = "이미 실행 중인 검토가 있습니다. 끝난 뒤 다시 시작하세요."


class ChecklistBody(BaseModel):
    overrides: dict[str, str | int | None]


class DecisionBody(BaseModel):
    decision: str
    reason: str


class CollectBody(BaseModel):
    days: int | None = None
    keywords: list[str] | None = None


class ReviewBody(BaseModel):
    include: bool
    reason: str


class RunOptions(BaseModel):
    mode: str = "offline"


class CriteriaSetBody(BaseModel):
    values: dict


class ActiveBody(BaseModel):
    name: str


class WorkflowBody(BaseModel):
    action: str
    reason: str = ""
    request: str = ""


class CoreReviewBody(BaseModel):
    action: Literal["analyze", "approve_and_run_t2", "reject"]
    reason: str = ""
    confirmed_budget_krw: int | None = None


def _env() -> dict[str, str]:
    return {k: v for k, v in dotenv_values(PROJECT_ROOT / ".env").items() if v}


def _availability() -> tuple[bool, bool, bool]:
    env = _env()
    return (bool(env.get("OPENAI_API_KEY")), bool(env.get("G2B_SERVICE_KEY")),
            bool(env.get("G2B_BID_NOTICE_KEY") or env.get("G2B_SERVICE_KEY")))


def _company_info_status() -> dict:
    """회사 정보 자동 갱신 결과(마지막 갱신 시각·오류)와 웹 검색 사용 가능 여부. 화면에 문제를 드러내기 위한 값."""
    from ..evidence_search import cost_summary, web_search_status  # noqa: PLC0415
    path = company_refresh.generated_profile_path()
    try:
        update = json.loads(path.read_text(encoding="utf-8")).get("auto_update") or {}
    except (OSError, ValueError):
        update = {}
    return {"updated_at": update.get("updated_at"), "g2b": update.get("g2b"), "errors": update.get("errors") or [],
            "web_search": web_search_status(), "web_search_cost": cost_summary()}


def role_of(x_role: str | None = Header(None)) -> str | None:
    return x_role if x_role in ROLES else None


def require(*allowed: str):
    def check(role: str | None = Depends(role_of)) -> str:
        if role not in allowed:
            raise HTTPException(403, f"{' 또는 '.join(ROLES[r] for r in allowed)}만 할 수 있어요.")
        return role
    return check


def _check_options(mode: str) -> None:
    live, _, _ = _availability()
    if mode not in ("offline", "live"):
        raise HTTPException(400, "실행 방식은 offline 또는 live여야 합니다.")
    if mode == "live" and not live:
        raise HTTPException(400, ".env에 OPENAI_API_KEY가 없어 live로 실행할 수 없습니다.")


async def _read_pdf(upload: UploadFile, label: str) -> bytes:
    data = await upload.read()
    if not (upload.filename or "").lower().endswith(".pdf") or not data.startswith(b"%PDF-"):
        raise HTTPException(400, f"{label}는 PDF 파일이어야 합니다.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, f"{label}는 50MB 이하여야 합니다.")
    return data


async def _read_notice(upload: UploadFile) -> tuple[bytes, str]:
    """직접 올린 입찰공고문: PDF·HWPX·HWP(나라장터 첨부 자동 수집과 같은 형식). 확장자와 파일 앞부분이 맞아야 한다."""
    data = await upload.read()
    suffix = notices.notice_suffix(upload.filename or "")
    if not suffix or not data.startswith(notices.NOTICE_MAGIC[suffix]):
        raise HTTPException(400, "입찰공고문은 PDF·HWP·HWPX 파일이어야 합니다.")
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "입찰공고문은 50MB 이하여야 합니다.")
    return data, suffix


def _new_folder():
    folder = runs.OUTPUTS / "web" / f"{datetime.now(runs.KST):%Y%m%d_%H%M%S}_{uuid4().hex[:6]}"
    folder.mkdir(parents=True)
    return folder


def _write_upload(folder, **fields) -> None:
    path = folder / "upload.json"
    current = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
    path.write_text(json.dumps({**current, **fields}, ensure_ascii=False, indent=2), encoding="utf-8")


def create_app(job_manager: JobManager | None = None, allowed_hosts: tuple[str, ...] = LOCAL_HOSTS) -> FastAPI:
    manager = job_manager or JobManager(build_command, list(_env().values()))
    collect_lock = threading.Lock()
    app = FastAPI(title="공공 SI 입찰 검토")

    @app.middleware("http")
    async def local_only(request: Request, call_next):
        # Bound to 127.0.0.1, but any page the user opens could still POST here (CSRF) or reach it
        # through a rebound DNS name; a paid live run must only start from this app's own pages.
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host not in allowed_hosts:
            return JSONResponse({"detail": "허용되지 않은 호스트입니다."}, status_code=400)
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and urlsplit(origin).hostname not in allowed_hosts:
            return JSONResponse({"detail": "다른 사이트에서 보낸 요청은 받지 않습니다."}, status_code=403)
        response = await call_next(request)
        if response.headers.get("content-type", "").startswith("text/html"):
            # index.html names the hashed bundle; revalidate it so a rebuild shows up without a hard refresh
            response.headers["Cache-Control"] = "no-cache"
        return response

    @app.exception_handler(runs.Conflict)
    async def conflict(_: Request, exc: runs.Conflict):
        return JSONResponse({"detail": str(exc), "status": exc.status}, status_code=409)

    @app.exception_handler(PermissionError)
    async def forbidden(_: Request, exc: PermissionError):
        return JSONResponse({"detail": str(exc)}, status_code=403)

    def start_job(folder, options: dict, after=None) -> dict:
        def finish(report):
            runs.record_run(report, options["mode"])
            if after:
                after(report)
        try:
            job = manager.start(folder, options, on_finish=finish)
        except JobBusy:
            raise HTTPException(409, BUSY) from None
        # after start, so a busy refusal keeps the case's old snapshot; the checklist is only read once the run is done
        criteria.snapshot(folder)
        return {"job_id": job.id}

    # --- status / read-only views -------------------------------------------------
    @app.get("/api/status")
    def status() -> dict:
        live, _, notice = _availability()
        current = manager.current()
        return {"live_available": live, "notice_available": notice,
                "checklist_version": load_config("checklist")["version"], "running_job_id": current.id if current else None,
                "role_note": ROLE_NOTE, "company_info": _company_info_status()}

    @app.get("/api/dashboard")
    def dashboard() -> dict:
        return compute_dashboard(notices.load_notices(), runs.list_cases(), datetime.now(runs.KST).replace(tzinfo=None))

    @app.get("/api/approvals")
    def approvals() -> dict:
        cases = runs.list_cases()
        return {"pending": [c for c in cases if c["status"] == "결재 대기"],
                "supplement": [c for c in cases if c["status"] == "보완 요청"], "all": cases}

    @app.get("/api/decisions")
    def decisions() -> dict:
        decided = sorted((c for c in runs.list_cases() if c["decision"]), key=lambda c: c["decided_at"], reverse=True)
        return {"counts": {d: sum(c["decision"] == d for c in decided) for d in runs.DECISIONS}, "items": decided}

    @app.get("/api/criteria")
    def get_criteria(set: str | None = None) -> dict:
        awards = runs._read_json(runs.AWARDS_FILE) or {}
        try:
            selected = criteria.resolve(set)
        except KeyError:
            raise HTTPException(404, "판단 기준을 찾을 수 없습니다.") from None
        return {"notice_filter": selected["notice_filter"], "checklist": selected["checklist"],
                "sets": criteria.list_sets(), "active": criteria.active_name(), "selected": selected["name"],
                "values": criteria.values_of(selected["name"]),
                "awards_meta": {**awards.get("meta", {}), "count": len(awards.get("awards", []))}, "role_note": ROLE_NOTE}

    @app.put("/api/criteria/sets/{name}")
    def put_criteria_set(name: str, body: CriteriaSetBody, _: str = Depends(require("staff", "director"))) -> dict:
        try:
            return {"name": criteria.save_set(name, body.values)["name"]}
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.delete("/api/criteria/sets/{name}")
    def delete_criteria_set(name: str, _: str = Depends(require("staff", "director"))) -> dict:
        try:
            criteria.delete_set(name)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        except KeyError:
            raise HTTPException(404, "판단 기준을 찾을 수 없습니다.") from None
        return {"ok": True}

    @app.put("/api/criteria/active")
    def put_active_criteria(body: ActiveBody, _: str = Depends(require("director"))) -> dict:
        try:
            criteria.set_active(body.name)
        except KeyError:
            raise HTTPException(404, "판단 기준을 찾을 수 없습니다.") from None
        return {"active": criteria.active_name()}

    # --- ① 수집 · ② 필터 · ②-1 HITL-2 · ③ 문서 확보 -----------------------------------
    @app.get("/api/notices")
    def list_notices(verdict: str | None = None) -> dict:
        store = notices.load_notices()
        current = {}
        for folder in {n["case_folder"] for n in store["notices"].values() if n.get("case_folder")}:
            case = runs.OUTPUTS / "web" / folder
            if case.is_dir() and any(runs._is_report(p) for p in case.glob("*.json")):
                current[folder] = runs.encode_run_id(runs.current_report(case))
        items = [{"id": nid, **n, "run_id": current.get(n.get("case_folder"))} for nid, n in store["notices"].items()]
        counts = {v: sum(i["verdict"] == v for i in items) for v in ("검토 대상", "확인 필요", "제외")}
        counts["started"] = sum(bool(i["case_folder"]) for i in items)
        if verdict:
            items = [i for i in items if i["verdict"] == verdict]
        # 같은 마감이면 선별 기준(VAT 환산) 금액이 큰 순. 예전에 판정된 공고는 환산 금액이 없어 원금액을 쓴다.
        items.sort(key=lambda i: (i["judged"].get("deadline") or "9999",
                                  -(i["judged"].get("amount_basis_krw") or i["judged"].get("amount_krw") or 0)))
        return {"notices": items, "counts": counts, "runs": store["runs"], "notice_available": _availability()[2]}

    @app.post("/api/notices/collect")
    def collect(body: CollectBody, _: str = Depends(require("staff"))) -> dict:
        rules = criteria.resolve()["notice_filter"]
        if not collect_lock.acquire(blocking=False):
            raise HTTPException(409, "이미 공고를 수집하는 중입니다.")
        try:
            result = notices.collect(body.days or rules["default_days"], body.keywords or rules["collect_keywords"])
        except notices.NoticeError as exc:
            raise HTTPException(502, str(exc)) from None
        finally:
            collect_lock.release()
        # 공고를 새로 수집할 때마다 회사 정보도 새로 만든다(나라장터 업체정보 + 낙찰 실적 추정). 실패해도 수집 결과는 돌려준다.
        if company_refresh.refresh_enabled():
            try:
                result["company_refresh"] = company_refresh.refresh_company_profile(session=notices.requests.Session())
            except Exception as exc:  # noqa: BLE001
                result["company_refresh"] = {"status": "failed", "reason": type(exc).__name__}
        return result

    @app.put("/api/notices/{nid}/review")
    def review_notice(nid: str, body: ReviewBody, role: str = Depends(require("staff"))) -> dict:
        try:
            return notices.set_review(nid, body.include, body.reason, role)
        except KeyError:
            raise HTTPException(404, "공고를 찾을 수 없습니다.") from None
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.post("/api/notices/{nid}/start")
    def start_notice(nid: str, body: RunOptions, _: str = Depends(require("staff"))) -> dict:
        entry = notices.load_notices()["notices"].get(nid)
        if not entry:
            raise HTTPException(404, "공고를 찾을 수 없습니다.")
        _check_options(body.mode)
        if manager.current() or batch["running"]:
            raise HTTPException(409, BUSY)
        return prepare_and_start(nid, entry, body)

    def prepare_and_start(nid: str, entry: dict, body: RunOptions) -> dict:
        folder = _new_folder()
        fetched = notices.fetch_attachments(nid, folder)
        _check_options(body.mode)
        rfp_attachment = fetched.get("rfp_attachment")
        rfp_name = rfp_attachment["name"] if rfp_attachment else None
        notice_attachment = fetched.get("notice_attachment") or (
            next((a for a in entry["attachments"] if a["kind"] == "notice"), None) if fetched["notice"] else None)
        notice_name = notice_attachment["name"] if notice_attachment else None
        rfp_path = folder / "rfp.pdf"
        if rfp_attachment and rfp_path.is_file():
            rfp_bytes = rfp_path.read_bytes()
            (folder / "rfp_attachment.json").write_text(json.dumps({
                "notice_id": nid,
                "notice_no": entry.get("bidNtceNo"),
                "notice_order": entry.get("bidNtceOrd"),
                "attachment_name": rfp_name,
                "source_url": rfp_attachment.get("url"),
                "selection_reason": fetched.get("rfp_selection_reason"),
                "downloaded_at": datetime.now(runs.KST).isoformat(timespec="seconds"),
                "local_file": rfp_path.name,
                "sha256": hashlib.sha256(rfp_bytes).hexdigest(),
                "source_note": "원문 단서가 있는 첨부를 우선 선택했습니다. 요약·개요 파일만 있으면 자동 검토를 시작하지 않습니다.",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        notice_path = runs.notice_file(folder)
        if notice_attachment and notice_path:
            notice_bytes = notice_path.read_bytes()
            (folder / "notice_attachment.json").write_text(json.dumps({
                "notice_id": nid,
                "notice_no": entry.get("bidNtceNo"),
                "notice_order": entry.get("bidNtceOrd"),
                "attachment_name": notice_name,
                "source_url": notice_attachment.get("url"),
                "downloaded_at": datetime.now(runs.KST).isoformat(timespec="seconds"),
                "local_file": notice_path.name,
                "sha256": hashlib.sha256(notice_bytes).hexdigest(),
                "source_note": "기존 공고 수집 저장소의 첨부 URL에서 내려받음. 이번 실행 중 API 재조회 사실을 뜻하지 않음.",
            }, ensure_ascii=False, indent=2), encoding="utf-8")
        _write_upload(folder, project_name=entry["bidNtceNm"], rfp_name=rfp_name or entry["bidNtceNm"], notice_name=notice_name, mode=body.mode,
                      notice_id=nid)
        notices.attach_case(nid, folder.name)
        info = {"notice_pdf": fetched["notice"], "skipped": fetched["skipped"], "rfp_guessed": fetched["rfp_guessed"],
                "rfp_attachment_name": rfp_name, "rfp_selection_reason": fetched.get("rfp_selection_reason"),
                "rfp_summary_only": fetched.get("rfp_summary_only", False),
                "rfp_summary_candidates": fetched.get("rfp_summary_candidates", [])}
        if not fetched["rfp"]:
            return {"needs_upload": True, "folder_id": folder.name, **info}
        return {**start_job(folder, {"mode": body.mode, "notice": fetched["notice"]}), **info}

    # --- 전체 검토 시작: 검토 대상 공고를 한 건씩 차례로 (JobManager는 한 번에 하나) ---------------
    batch: dict = {"running": False, "stopped": False, "total": 0, "current": None, "done": [], "waiting": [], "failed": [], "mode": None}

    def run_batch(targets: list[tuple[str, dict]], body: RunOptions) -> None:
        for nid, entry in targets:
            if batch["stopped"]:
                break
            item = {"id": nid, "name": entry["bidNtceNm"]}
            batch["current"] = item
            try:
                started = prepare_and_start(nid, entry, body)
            except HTTPException as exc:
                batch["failed"].append({**item, "reason": exc.detail})
                continue
            except Exception as exc:  # network/attachment errors must not kill the rest of the batch
                batch["failed"].append({**item, "reason": str(exc)})
                continue
            if started.get("needs_upload"):
                batch["waiting"].append(item)
                continue
            # ponytail: poll the single job slot; an event from on_finish would miss failed runs
            while manager.current() is not None:
                time.sleep(0.2)
            job = manager.get(started["job_id"])
            ok = job is not None and job.status == "done"
            (batch["done"] if ok else batch["failed"]).append(item if ok else {**item, "reason": "실행 실패 — 진행 로그 확인"})
        batch.update(running=False, current=None)

    @app.post("/api/notices/start-all")
    def start_all(body: RunOptions, _: str = Depends(require("staff"))) -> dict:
        _check_options(body.mode)
        if manager.current() or batch["running"]:
            raise HTTPException(409, BUSY)
        store = notices.load_notices()["notices"]
        targets = sorted(((nid, n) for nid, n in store.items() if n["verdict"] == "검토 대상" and not n.get("case_folder")),
                         key=lambda t: t[1]["judged"].get("deadline") or "9999")
        if not targets:
            raise HTTPException(409, "새로 시작할 검토 대상 공고가 없어요.")
        options = RunOptions(mode=body.mode)
        batch.update(running=True, stopped=False, total=len(targets), current=None, done=[], waiting=[], failed=[], mode=body.mode)
        threading.Thread(target=run_batch, args=(targets, options), daemon=True).start()
        return {"total": len(targets), "mode": body.mode}

    @app.get("/api/notices/batch")
    def batch_state() -> dict:
        return batch

    @app.post("/api/notices/batch/stop")
    def stop_batch(_: str = Depends(require("staff"))) -> dict:
        batch["stopped"] = True  # the run in progress finishes; the rest are not started
        return batch

    # --- 검토 실행 -------------------------------------------------------------------
    @app.post("/api/runs", status_code=201)
    async def start_run(rfp: UploadFile = File(...), notice: UploadFile | None = File(None),
                        mode: str = Form("offline"), folder_id: str | None = Form(None),
                        notice_no: str = Form(""), _: str = Depends(require("staff"))) -> dict:
        existing = None
        if folder_id is not None:
            existing = runs.OUTPUTS / "web" / folder_id
            if not WEB_FOLDER.match(folder_id) or not existing.is_dir():
                raise HTTPException(400, "잘못된 검토 폴더입니다.")
            if any(runs._is_report(p) for p in existing.glob("*.json")):
                # a report exists: changing it now would bypass the approval flow; use 다시 실행 instead
                raise runs.Conflict("이미 보고서가 있는 검토 건이에요. 결재 흐름의 '다시 실행'을 쓰세요.", runs.workflow(existing)["status"])
        key = {}
        if notice_no.strip():  # 직접 업로드 건도 나라장터 조회·교차검증을 하도록 공고번호를 받는다
            from ..rag.state_history import parse_g2b_notice  # noqa: PLC0415
            parsed = parse_g2b_notice(notice_no)
            if not parsed or parsed[0] != notice_no.strip().upper().split("-")[0].strip():
                raise HTTPException(400, "나라장터 공고번호 형식이 아니에요. 예: R26BK01762350 또는 R26BK01762350-000")
            key = {"notice_no": parsed[0], "notice_order": parsed[1] or "000"}
        has_notice = bool(notice) or bool(existing and runs.notice_file(existing))
        _check_options(mode)
        if manager.current():
            raise HTTPException(409, BUSY)
        rfp_bytes = await _read_pdf(rfp, "제안요청서")
        notice_bytes, notice_suffix = await _read_notice(notice) if notice else (None, None)
        folder = existing or _new_folder()
        (folder / "rfp.pdf").write_bytes(rfp_bytes)
        if notice_bytes:
            for name in runs.NOTICE_FILES:  # 다른 형식의 예전 공고문이 남아 있으면 PDF 우선 규칙 때문에 그쪽이 쓰인다
                (folder / name).unlink(missing_ok=True)
            (folder / f"notice{notice_suffix}").write_bytes(notice_bytes)
        _write_upload(folder, rfp_name=rfp.filename, mode=mode,
                      **({"notice_name": notice.filename} if notice else {}), **key)
        try:
            return start_job(folder, {"mode": mode, "notice": has_notice})
        except HTTPException:
            if not existing:
                shutil.rmtree(folder)
            raise

    @app.get("/api/jobs/{job_id}/events")
    def job_events(job_id: str) -> StreamingResponse:
        if not manager.get(job_id):
            raise HTTPException(404, "실행을 찾을 수 없습니다.")

        async def sse():
            async for event in manager.stream(job_id):
                yield f"data: {json.dumps(event, ensure_ascii=False)}\n\n"
        return StreamingResponse(sse(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/runs")
    def list_runs() -> list[dict]:
        return runs.list_runs()

    @app.get("/api/runs/{run_id}")
    def get_run(run_id: str) -> dict:
        try:
            return runs.load_run(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.post("/api/runs/{run_id}/core-review")
    def core_review(run_id: str, body: CoreReviewBody, role: str = Depends(require("staff"))) -> dict:
        try:
            path = runs.decode_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        if not runs.load_run(run_id)["is_current"]:
            raise runs.Conflict("옛 실행 결과에서는 핵심정보 검토를 진행할 수 없어요.", runs.workflow(path.parent)["status"])
        status = runs.workflow(path.parent)["status"]
        if status not in ("검토 완료", "보완 요청"):
            raise runs.Conflict(f"결재 상태가 {status}인 실행은 핵심정보 검토를 변경할 수 없어요.", status)
        pdf_path = runs._find_pdf(path)
        if pdf_path is None:
            raise runs.Conflict("검토할 RFP 원본 PDF가 없습니다.", status)

        prior = runs.load_core_review(path.parent, path)
        try:
            from ..rag import hitl_runtime
            from ..rag.hitl_review import budget_confirmation_required
        except ImportError as exc:
            raise HTTPException(503, "LangGraph 의존성을 사용할 수 없습니다. 프로젝트 가상환경 설치를 확인하세요.") from exc
        try:
            if body.action in ("approve_and_run_t2", "reject"):
                # 저장된 중단 지점에서 이어 간다(T1을 다시 실행하지 않음). 입력 파일이 바뀌었으면 실행기가 거부한다.
                approve = body.action == "approve_and_run_t2"
                if not body.reason.strip():
                    raise HTTPException(400, "미확인/충돌 항목을 확인했다는 검토 사유를 입력하세요." if approve else "검토 반려 사유를 입력하세요.")
                if not prior or prior.get("decision") != "human_review_required":
                    raise runs.Conflict("먼저 T1.5 검토를 실행하고 사람 검토 결과를 확인해야 합니다.", status)
                paused = prior.get("hitl") or {}
                if not paused.get("thread_id") or not paused.get("interrupt_id"):
                    raise runs.Conflict("이전 방식으로 저장된 검토입니다. 검증을 다시 실행해 주세요.", status)
                if approve and budget_confirmation_required(prior.get("verification")):
                    amount = body.confirmed_budget_krw
                    if isinstance(amount, bool) or not isinstance(amount, int) or amount <= 0:
                        raise HTTPException(400, "사업금액 원문 확인이 필요합니다. 확인한 사업금액(원)을 입력하세요.")
                snapshot = hitl_runtime.resume_review(paused["thread_id"], paused["interrupt_id"], {
                    "action": "approve" if approve else "reject", "reviewer": role,
                    "note": body.reason.strip(), "corrections": {},
                    "confirmed_budget_krw": body.confirmed_budget_krw})
            else:
                if prior and prior.get("decision") == "human_approved_company_matching_complete":
                    raise runs.Conflict("T2 분석까지 끝난 실행입니다. 새 검토 실행을 만들어 주세요.", status)
                snapshot = hitl_runtime.start_review(
                    pdf_path, company_path=None,  # 기본 회사 자료(settings.default_company_path)
                    notice_pdf_path=runs.notice_file(path.parent),  # notice.pdf 또는 HWP·HWPX
                    retrieval_limit=1, thread_id=f"web-{uuid4().hex}", grow_indexes=True,
                    **langgraph_job.notice_key(path.parent, prior))
        except ValueError as exc:  # 오래된 중단 지점·입력 파일 변경 등
            raise runs.Conflict(str(exc), status) from None
        except (HTTPException, runs.Conflict):
            raise
        except Exception as exc:
            raise HTTPException(500, f"핵심정보 검토 실행 실패: {type(exc).__name__}: {exc}") from exc
        if snapshot["status"] == "failed":
            raise HTTPException(500, "핵심정보 검토 실행 실패: " + "; ".join(snapshot["task_errors"]))
        if body.action == "reject":  # 반려는 보고서를 새로 만들지 않고 현재 보고서에 기록만 남긴다
            return {**runs.save_core_review(run_id, langgraph_job.core_result(snapshot), action=body.action,
                                            reason=body.reason, role=role), "run_id": run_id}
        # 검증·승인 결과는 새 보고서로 쓴다(승인 → T4 보고서). 화면은 돌려준 run_id로 이동한다.
        with runs._workflow_lock:
            if path != runs.current_report(path.parent):
                raise runs.Conflict("옛 보고서는 핵심정보 검토를 진행할 수 없어요.", status)
            mode = runs._mode(path) or "offline"  # 이전 보고서의 실행 방식을 이어받는다(live면 T4 뒤 CrewAI 브리핑)
            report = langgraph_job.write_artifacts(path.parent, snapshot, action=body.action, reason=body.reason,
                                                   role=role, live=mode == "live")
            runs.record_run(report, mode)
        saved = runs.load_core_review(path.parent, report)
        return {"result": saved, "audit": runs._read_json(path.parent / "core_review_audit.json"),
                "run_id": runs.encode_run_id(report)}

    @app.get("/api/runs/{run_id}/state-history")
    def state_history(run_id: str) -> dict:
        """LangGraph checkpoint 기록(Time Travel 읽기 전용). 핵심정보 검토를 거친 실행만 있다."""
        try:
            path = runs.decode_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        thread_id = ((runs.load_core_review(path.parent, path) or {}).get("hitl") or {}).get("thread_id")
        if not thread_id:
            raise HTTPException(404, "이 실행에는 저장된 단계별 상태 기록이 없어요.")
        try:
            from ..rag import hitl_runtime
        except ImportError as exc:
            raise HTTPException(503, "LangGraph 의존성을 사용할 수 없습니다. 프로젝트 가상환경 설치를 확인하세요.") from exc
        try:
            return {"thread_id": thread_id, "entries": hitl_runtime.state_timeline(thread_id)}
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None

    @app.get("/api/runs/{run_id}/review-memory")
    def review_memory(run_id: str) -> dict:
        """장기 메모리(M52): 같은 수요기관(없으면 같은 공고)의 다른 실행에서 남긴 담당자 검토 메모. 참고용이며 판정에 쓰지 않는다."""
        try:
            path = runs.decode_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        saved = runs.load_core_review(path.parent, path) or {}
        try:
            from ..rag import hitl_runtime
            from ..rag.review_memory import scope_of
        except ImportError as exc:
            raise HTTPException(503, "LangGraph 의존성을 사용할 수 없습니다. 프로젝트 가상환경 설치를 확인하세요.") from exc
        scope = scope_of(saved)
        thread_id = (saved.get("hitl") or {}).get("thread_id")
        return {"scope": scope[1] if scope else None,
                "memories": hitl_runtime.recall_memories(scope[0], exclude_run=thread_id) if scope else []}

    @app.get("/api/runs/{run_id}/files/{name}")
    def get_file(run_id: str, name: str) -> Response:
        if name == "checklist.json":  # the full evaluation (AI values, overrides, summary), not just the overrides file
            try:
                checklist = runs.load_run(run_id)["checklist"]
            except ValueError:
                raise HTTPException(404, "파일을 찾을 수 없습니다.") from None
            return JSONResponse(checklist, headers={"Content-Disposition": 'attachment; filename="checklist.json"'})
        try:
            path = runs.resolve_file(run_id, name)
        except ValueError:
            path = None
        if path is None:
            raise HTTPException(404, "파일을 찾을 수 없습니다.")
        inline = name in ("rfp.pdf", "notice.pdf")  # PDF는 브라우저에서 쪽 번호로 연다. HWP·HWPX는 내려받는다
        return FileResponse(path, filename=runs._nfc(path.name), content_disposition_type="inline" if inline else "attachment")

    # --- 체크리스트 · 결재 · 결정 · 다시 실행 ---------------------------------------------
    @app.put("/api/runs/{run_id}/checklist")
    def put_checklist(run_id: str, body: ChecklistBody, _: str = Depends(require("staff"))) -> dict:
        try:
            return runs.save_overrides(run_id, body.overrides)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.put("/api/runs/{run_id}/decision")
    def put_decision(run_id: str, body: DecisionBody, role: str = Depends(require("director"))) -> dict:
        try:
            path = runs.decode_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        if body.decision not in runs.DECISIONS or not (body.reason or "").strip():
            raise HTTPException(400, "결정(Go·보류·No-Go)과 결정 사유를 입력하세요")
        status = runs.workflow(path.parent)["status"]
        if status not in ("결재 대기", "결정 완료") or path != runs.current_report(path.parent):
            raise runs.Conflict(f"지금 상태({status})에서는 결정할 수 없어요.", status)
        try:  # 그래프가 최종 검토(final_review)에서 멈춰 있으면 결정을 그 지점에 전달해 LangGraph 실행을 끝낸다
            langgraph_job.resume_final_review(path.parent, path, decision=body.decision, note=body.reason.strip(), role=role)
        except ValueError as exc:
            raise runs.Conflict(str(exc), status) from None
        try:
            return runs.save_decision(run_id, body.decision, body.reason)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None

    @app.put("/api/runs/{run_id}/workflow")
    def put_workflow(run_id: str, body: WorkflowBody, role: str = Depends(require("staff", "director"))) -> dict:
        if body.action == "rerun":
            raise HTTPException(400, "다시 실행은 /rerun으로 요청하세요.")
        try:
            runs.decode_run_id(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        try:
            flow = runs.transition(run_id, body.action, role, body.reason, body.request)
        except ValueError as exc:
            raise HTTPException(400, str(exc)) from None
        if body.action == "reject":  # 본부장 반려: 최종 검토 중단 지점이 있으면 반려로 재개(같은 결재 흐름 하나)
            path = runs.decode_run_id(run_id)
            try:
                langgraph_job.resume_final_review(path.parent, path, decision=None, note=body.reason.strip(), role=role)
            except ValueError:
                pass  # 그래프 쪽 반려 기록 실패는 웹 결재 기록을 되돌리지 않는다
        return flow

    @app.post("/api/runs/{run_id}/rerun")
    def rerun(run_id: str, body: RunOptions, role: str = Depends(require("staff"))) -> dict:
        try:
            inputs = runs.rerun_inputs(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        status = runs.workflow(runs.case_of(run_id))["status"]
        if inputs is None:
            raise runs.Conflict("원본 RFP를 찾을 수 없어 다시 실행할 수 없어요.", status)
        _check_options(body.mode)
        if status != "보완 요청" or not runs.load_run(run_id)["is_current"]:
            raise runs.Conflict(f"지금 상태({status})에서는 다시 실행할 수 없어요.", status)
        if manager.current():
            raise HTTPException(409, BUSY)
        # The case moves to 검토 완료 only when the re-run produced a new report; a failed run keeps 보완 요청.
        return start_job(runs.case_of(run_id), {"mode": body.mode, "notice": inputs["notice"], "rfp_path": inputs["rfp_path"]},
                         after=lambda report: runs.transition(runs.encode_run_id(report), "rerun", role))

    @app.post("/api/runs/{run_id}/notice")
    async def add_notice_and_rerun(run_id: str, notice: UploadFile = File(...), mode: str = Form("offline"),
                                   role: str = Depends(require("staff"))) -> dict:
        """보류된 검토 건에 입찰공고문을 추가(또는 교체)하고 같은 제안요청서로 다시 실행한다.

        결재 대기·결정 완료 건은 결재 흐름을 건너뛰게 되므로 막는다. 보완 요청 건은 다시 실행과 같은 전이를 쓴다.
        """
        try:
            run = runs.load_run(run_id)
            inputs = runs.rerun_inputs(run_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from None
        case = runs.case_of(run_id)
        status = runs.workflow(case)["status"]
        if (run.get("report") or {}).get("decision_status") != "보류":
            raise runs.Conflict("보류된 검토 건에만 입찰공고문을 추가해 다시 실행할 수 있어요.", status)
        if not run["is_current"] or status not in {"검토 완료", "보완 요청"}:
            raise runs.Conflict(f"지금 상태({status})에서는 입찰공고문을 추가해 다시 실행할 수 없어요.", status)
        if inputs is None:
            raise runs.Conflict("원본 제안요청서를 찾을 수 없어 다시 실행할 수 없어요.", status)
        _check_options(mode)
        if manager.current():
            raise HTTPException(409, BUSY)
        notice_bytes, notice_suffix = await _read_notice(notice)
        for name in runs.NOTICE_FILES:  # 예전 공고문이 남아 있으면 PDF 우선 규칙 때문에 그쪽이 쓰인다
            (case / name).unlink(missing_ok=True)
        (case / f"notice{notice_suffix}").write_bytes(notice_bytes)
        _write_upload(case, notice_name=notice.filename, notice_added_for_hold=True)
        after = (lambda report: runs.transition(runs.encode_run_id(report), "rerun", role)) if status == "보완 요청" else None
        return start_job(case, {"mode": mode, "notice": True, "rfp_path": inputs["rfp_path"]}, after=after)

    if WEB_DIST.is_dir():
        app.mount("/", StaticFiles(directory=WEB_DIST, html=True), name="web")
    return app
