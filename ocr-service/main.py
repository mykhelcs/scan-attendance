import os
import threading
import time
from fastapi import FastAPI, File, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel
from rapidocr_onnxruntime import RapidOCR

from storage import AttendanceStore

DATA_DIR = os.environ.get("DATA_DIR", "/app/data")
BASE_DIR = os.path.dirname(__file__)
DASHBOARD_PATH = os.path.join(BASE_DIR, "dashboard.html")
GUIDE_PATH = os.path.join(BASE_DIR, "guide.html")

app = FastAPI()
ocr = RapidOCR()
ocr_lock = threading.Lock()
store = AttendanceStore(DATA_DIR)


class CreateEventRequest(BaseModel):
    name: str
    activate: bool = True


class CheckInRequest(BaseModel):
    student_id: str
    full_name: str = ""
    course: str = ""
    timestamp: str = ""
    event_id: int | None = None
    mode: str = "in"


class TimeOutRequest(BaseModel):
    student_id: str
    event_id: int | None = None


class MarkSyncedItem(BaseModel):
    event_id: int
    student_id: str


class MarkSyncedRequest(BaseModel):
    items: list[MarkSyncedItem] = []
    student_ids: list[str] = []


def _read_html(path: str) -> HTMLResponse:
    with open(path, "r", encoding="utf-8") as f:
        return HTMLResponse(f.read())


@app.get("/", response_class=HTMLResponse)
def server_dashboard():
    """Serve the multi-event attendance Server Dashboard UI."""
    return _read_html(DASHBOARD_PATH)


@app.get("/guide", response_class=HTMLResponse)
def officer_guide():
    """Serve the officer & co-officer setup instruction page."""
    return _read_html(GUIDE_PATH)


@app.post("/ocr")
def extract_text(file: UploadFile = File(...)):
    """Extract raw text and line scores from an uploaded ID image."""
    t0 = time.perf_counter()
    image_bytes = file.file.read()
    with ocr_lock:
        result, _ = ocr(image_bytes)
    ocr_ms = round((time.perf_counter() - t0) * 1000)

    if not result:
        return {"raw_text": "", "lines": [], "ocr_ms": ocr_ms}

    lines = [{"text": line[1], "confidence": round(float(line[2]), 3)} for line in result]
    raw_text = "\n".join(item["text"] for item in lines)
    return {"raw_text": raw_text, "lines": lines, "ocr_ms": ocr_ms}


@app.get("/api/events")
def list_events():
    return {"events": store.list_events()}


@app.get("/api/active-event")
def get_active_event():
    return {"event": store.get_active_event()}


@app.post("/api/events")
def create_event(payload: CreateEventRequest):
    try:
        ev = store.create_event(payload.name, activate=payload.activate)
        return {"event": ev}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/events/{event_id}/activate")
def activate_event(event_id: int):
    try:
        ev = store.activate_event(event_id)
        return {"event": ev}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/events/{event_id}/attendance")
def get_event_attendance(event_id: int):
    try:
        return store.list_attendance(event_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/events/{event_id}/csv")
def download_event_csv(event_id: int):
    try:
        csv_path = store.get_event_csv_path(event_id)
        return FileResponse(csv_path, media_type="text/csv", filename=os.path.basename(csv_path))
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@app.get("/api/events/{event_id}/search")
def search_event_students(event_id: int, q: str = Query("")):
    return {"rows": store.search_attendance(event_id, q)}


@app.get("/api/timeout/search")
def search_active_event_students(q: str = Query("")):
    ev = store.get_active_event()
    return {"event": ev, "rows": store.search_attendance(ev["id"], q)}


@app.post("/api/timeout")
def record_timeout(payload: TimeOutRequest):
    try:
        return store.record_timeout(payload.event_id, payload.student_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/checkin")
def local_checkin(payload: CheckInRequest):
    try:
        return store.scan_action(
            student_id=payload.student_id,
            full_name=payload.full_name,
            course=payload.course,
            mode=payload.mode,
            timestamp=payload.timestamp or None,
            event_id=payload.event_id,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.get("/pending-sync")
def pending_sync():
    return {"rows": store.get_pending_sync()}


@app.post("/mark-synced")
def mark_synced(payload: MarkSyncedRequest):
    items = [item.model_dump() for item in payload.items]
    if not items and payload.student_ids:
        active = store.get_active_event()
        items = [{"event_id": active["id"], "student_id": sid} for sid in payload.student_ids]
    return {"updated": store.mark_synced(items)}


@app.get("/attendance.csv")
def download_active_csv():
    active = store.get_active_event()
    csv_path = store.get_event_csv_path(active["id"])
    return FileResponse(csv_path, media_type="text/csv", filename=os.path.basename(csv_path))
