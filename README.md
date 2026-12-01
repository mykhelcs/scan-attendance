# ACLC Scan Attendance

An offline-first, multi-event student ID attendance scanner built with **FastAPI**, **RapidOCR**, **SQLite**, **n8n**, and **Docker**. Officers can scan student IDs from multiple phones over a local Windows Mobile Hotspot (or Wi-Fi), log **Time In** and **Time Out** per event, export per-event `.csv` files, and automatically sync new check-ins to Google Sheets whenever internet access is available.

---

## Description

**ACLC Scan Attendance** replaces manual attendance sheets with a fast local scanning stack running on a single host laptop:

- **Mobile Web Scanner (`/webhook/scanner`)**: Served by n8n to co-officer phones with no app installation required, featuring three modes:
  - **Time In (Photo Scan)**: Snap or upload an ID photo to extract Student ID, Name, and Course via local OCR and log check-in.
  - **Time Out (Fast Search)**: Search by surname or student ID and tap **Time Out** in one second without taking a photo.
  - **Kiosk Auto (Hands-Free)**: Continuous camera detection with audio feedback for stationary stand-mounted Android phones.
- **Server Dashboard (`http://localhost:8000/`)**: Hosted by the FastAPI OCR service for creating/switching active events, monitoring live check-in/time-out counts, performing fast surname time-outs, and downloading event CSVs.
- **Built-in Officer Guide (`http://localhost:8000/guide`)**: Quick-reference setup page with one-click copy buttons for hotspot URLs and Chrome kiosk flags.
- **Local-First Storage & Google Sheets Sync**: Every check-in and time-out is persisted immediately in SQLite (`data/attendance.db`) and mirrored to per-event CSV files (`data/events/<event-slug>.csv`). When online, the n8n schedule trigger checks `/pending-sync`, appends new rows to Google Sheets, and calls `/mark-synced`.

---

## Project Structure

```text
scan-attendance/
├── docker-compose.yaml           # Orchestrates n8n (port 5678) and local OCR service (port 8000)
├── start-attendance.ps1          # PowerShell launcher that starts Docker & prints hotspot/Wi-Fi URLs
├── n8n-attendance-workflow.json  # Exported n8n workflow (scanner UI, OCR parser, timeout, Google Sheets sync)
├── ocr-service/
│   ├── Dockerfile                # Python 3.10 + FastAPI + Uvicorn + RapidOCR ONNX Runtime
│   ├── main.py                   # FastAPI server, OCR endpoint, event/attendance APIs, dashboard & guide routes
│   ├── storage.py                # Thread-safe SQLite + atomic per-event CSV persistence (AttendanceStore)
│   ├── dashboard.html            # Host laptop Server Dashboard UI
│   ├── guide.html                # Officer & co-officer setup guide UI
│   └── test_main.py              # Unit tests for AttendanceStore
└── data/                         # Runtime SQLite DB and per-event CSV exports (auto-created on startup)
```

---

## Prerequisites

- **Windows 10/11** host laptop (for `start-attendance.ps1` and Windows Mobile Hotspot)
- **Docker Desktop** installed and running
- **Android / iOS phones** with Chrome (connected to the laptop's Mobile Hotspot or same Wi-Fi)
- *(Optional)* Google account connected in n8n for automatic Google Sheets syncing

---

## Setup & Officer Guide

### 1. First-Time Stack Setup

1. Clone the repository and enter the project directory:
   ```powershell
   git clone https://github.com/mykhelcs/scan-attendance.git
   cd scan-attendance
   ```
2. Make sure **Docker Desktop** is open and running.
3. Start the containers:
   ```powershell
   docker compose up -d --build
   ```
4. Import and activate the n8n workflow:
   - Open `http://localhost:5678` in your browser and complete initial n8n setup if prompted.
   - Import `n8n-attendance-workflow.json`.
   - *(Optional)* In the **Google Sheets Read Existing IDs** and **Google Sheets Append Row** nodes, attach your Google Sheets credential and set your target `documentId` / sheet name.
   - **Activate** (publish) the workflow so `/webhook/scanner` and the scheduled sync are live.

> **Note:** `docker-compose.yaml` sets `N8N_HOST` and `N8N_WEBHOOK_URL` (`192.168.1.125` by default). Update those environment variables if you want n8n webhook URLs to match a specific static LAN IP, or access the scanner directly via the hotspot IP printed by `start-attendance.ps1`.

---

### 2. Host Laptop Setup (Once Per Session)

1. Turn on **Windows Mobile Hotspot** (**Settings -> Network & internet -> Mobile hotspot -> On**).
2. Run the startup script in PowerShell from the repository root:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\start-attendance.ps1
   ```
   The script starts Docker Compose, waits until both `http://localhost:8000/` and `http://localhost:5678/webhook/scanner` return `200 OK`, and prints the exact Mobile Hotspot and Wi-Fi URLs.
3. Open the **Server Dashboard** at `http://localhost:8000/` (or view the in-app guide at `http://localhost:8000/guide`).
4. Create today's event (or select an existing one) and ensure it is marked **Active** for incoming phone scans.

---

### 3. Connect Co-Officer Phones

1. Connect each co-officer phone to the host laptop's **Mobile Hotspot Wi-Fi**.
2. Open Chrome on each phone and visit the Scanner URL (bookmark it or **Add to Home screen**):
   ```text
   http://192.168.137.1:5678/webhook/scanner
   ```
3. Choose the tab matching your station:
   - **Time In (Photo Scan)**: No extra setup required. Tap **Take / Upload ID Photo**, snap the student ID, and it auto-submits with a live progress timer and scan log.
   - **Time Out (Fast Search)**: Type a student's surname or ID number and tap **Time Out** — no photo needed.
   - **Kiosk Auto (Hands-Free)**: Mount a phone on a stand for continuous automatic ID scanning with audio chime feedback.

---

### 4. Hands-Free Kiosk Setup (One-Time on Static Android Phone)

Browsers require a secure context for live `getUserMedia` camera streaming over an HTTP hotspot IP. On the dedicated Android kiosk phone:

1. Open Chrome and navigate to:
   ```text
   chrome://flags/#unsafely-treat-insecure-origin-as-secure
   ```
2. Set the flag to **Enabled** and enter the exact origin:
   ```text
   http://192.168.137.1:5678
   ```
3. Tap **Relaunch**, reopen `http://192.168.137.1:5678/webhook/scanner`, switch to the **Kiosk Auto** tab, and choose **Auto Time-In** or **Auto Time-Out**.

---

### 5. After the Event & CSV Export

- Open the **Server Dashboard** (`http://localhost:8000/`), select the event, and click **Download .CSV**.
- CSV files are also maintained continuously on disk at `data/events/<event-slug>.csv` with columns:
  ```text
  Student ID,Student Name,Course,Time In,Time Out
  ```
- Whenever the host laptop has internet access and the n8n Google Sheets nodes are configured, unsynced check-ins sync automatically in the background.

---

## API Reference (`ocr-service`, Port `8000`)

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/` | Multi-event Server Dashboard UI |
| `GET` | `/guide` | Officer & co-officer setup guide UI |
| `POST` | `/ocr` | Run RapidOCR on uploaded ID image (`file`) |
| `GET` | `/api/events` | List all events with attendee counts |
| `GET` | `/api/active-event` | Get currently active event |
| `POST` | `/api/events` | Create (and optionally activate) a new event |
| `POST` | `/api/events/{event_id}/activate` | Set an event as active |
| `GET` | `/api/events/{event_id}/attendance` | Get attendance rows and summary stats |
| `GET` | `/api/events/{event_id}/csv` | Download CSV for a specific event |
| `GET` | `/api/events/{event_id}/search?q=` | Search attendees within an event |
| `GET` | `/api/timeout/search?q=` | Search attendees in the active event |
| `POST` | `/api/timeout` | Record time-out for a student |
| `POST` | `/checkin` | Record Time-In or Time-Out (`mode`: `"in"` / `"out"`) |
| `GET` | `/pending-sync` | List attendance rows pending Google Sheets sync |
| `POST` | `/mark-synced` | Mark attendance rows as synced |
| `GET` | `/attendance.csv` | Download CSV for the active event |

---

## Running Tests

Run the `AttendanceStore` unit tests inside the `local-ocr` container (or with Python 3.10+ locally from `ocr-service/`):

```powershell
# Using the running Docker container
docker cp .\ocr-service\test_main.py local-ocr:/app/test_main.py
docker exec local-ocr python -m unittest test_main.py -v
```
