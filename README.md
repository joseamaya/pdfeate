# PDFeate

![CI](https://github.com/joseamaya/pdfeate/actions/workflows/ci.yml/badge.svg)

Browser-based PDF manipulation platform. Inspired by iLovePDF.

## Features

| Feature | Description |
|---|---|
| **Merge PDFs** | Combine multiple PDFs and images into a single PDF |
| **Split PDF** | Split by page, every N pages, or custom ranges |
| **Organize pages** | Reorder, rotate, and delete pages with drag & drop |
| **Extract pages** | Extract specific pages as ZIP (individual files) or single PDF |
| **Compress PDF** | Reduce file size (Ghostscript or Pillow fallback) |
| **Watermark** | Vector text overlay (opacity, position) that keeps the original text selectable |
| **Protect PDF** | Add password encryption |
| **Unlock PDF** | Remove password protection |
| **PDF → JPG** | Convert each page to JPG and download as ZIP |

## Stack

- **Backend:** Python 3.12+, FastAPI, Uvicorn
- **Frontend:** React 19, TypeScript 6, Vite 8
- **Key libraries:**
  - `pypdf` — PDF read/write (split, extract, protect, unlock, organize)
  - `pdf2image` + `Pillow` — PDF ↔ image conversion and compression
  - `reportlab` — vector watermark overlay (no rasterizing)
  - `Ghostscript` — professional PDF compression
  - `@dnd-kit` — drag & drop for page organization

## System requirements

- Python 3.12+
- Node.js 22+
- `poppler-utils` (required by pdf2image)
- `ghostscript` (recommended for compression)

### Install system dependencies (Debian/Ubuntu)

```bash
sudo apt install poppler-utils ghostscript
```

## Setup & run

```bash
git clone <repo-url> && cd pdfeate

make install      # install Python + Node dependencies
make dev          # start backend (:8000) and frontend (:5173)
```

Open http://localhost:5173

## Available commands

```bash
make install    # Install Python + Node dependencies
make install-dev # Install test dependencies too (pytest, httpx)
make dev        # Start backend and frontend simultaneously
make backend    # Backend only (port 8000)
make frontend   # Frontend only (port 5173)
make test       # Run backend (pytest) and frontend (vitest) tests
make clean      # Kill servers and remove temporary files
```

## Limits & configuration

All limits are environment variables with sensible defaults; the server rejects oversized work with `400`/`413` before doing any expensive conversion, and returns `503` when the job queue is saturated.

| Variable | Default | Meaning |
|---|---|---|
| `MAX_FILE_SIZE` | `52428800` (50 MB) | Max size per uploaded file |
| `MAX_TOTAL_UPLOAD` | `104857600` (100 MB) | Max combined size per request |
| `MAX_FILES_PER_REQUEST` | `20` | Max files in a single upload/merge |
| `MAX_PAGES` | `100` | Max pages for rasterizing operations (convert, merge, compress, watermark) |
| `SPLIT_MAX_PAGES` | `200` | Max pages for split, extract, protect and unlock |
| `ORGANIZE_MAX_PAGES` | `200` | Max pages for the page organizer |
| `MAX_JOB_CONCURRENCY` | `2` | Concurrent heavy jobs before answering `503` |
| `MAX_BACKGROUND_CONCURRENCY` | `1` | Concurrent background jobs (they wait instead of 503) |
| `JOB_TTL_SECONDS` | `1800` | How long finished/failed jobs are kept |
| `MAX_JOBS` | `1000` | Maximum tracked jobs (terminal ones are evicted first) |
| `MAX_IMAGE_PIXELS` | `25000000` | Max pixels for images merged into a PDF |
| `UPLOAD_TTL_SECONDS` | `3600` | Generated ZIP/PDF files are deleted after this age |
| `CLEANUP_INTERVAL_SECONDS` | `600` | How often the cleanup sweep runs |
| `ALLOWED_ORIGINS` | empty | Comma-separated CORS origins; empty means same-origin only |
| `RATE_LIMIT_ENABLED` | `true` | Enable per-IP throttling on `/api/*` (health is exempt) |
| `RATE_LIMIT_REQUESTS` | `120` | Write requests (POST/DELETE) allowed per window and IP |
| `RATE_LIMIT_GET_REQUESTS` | `600` | Read requests (GET, downloads, thumbnails) per window and IP |
| `RATE_LIMIT_WINDOW_SECONDS` | `60` | Sliding window length |
| `TRUST_PROXY_HEADERS` | `false` | Use `CF-Connecting-IP`/`True-Client-IP` for the client IP (enable behind Render) |
| `UPLOAD_MB_PER_MINUTE` | `200` | Upload bytes allowed per IP per window |
| `LOG_LEVEL` | `INFO` | Root log level (access lines always stay on) |
| `SENTRY_DSN` | unset | Enables Sentry error reporting when set |
| `ENV` | unset | Set to `production` to disable `/docs`, `/redoc` and `/openapi.json` |

Every response carries `X-Request-ID` (echoed when a valid one is sent), including errors and CORS preflights. Non-exempt `/api/*` responses also carry `X-RateLimit-Limit` / `X-RateLimit-Remaining`, and throttled requests return `429` with `Retry-After`. Upload endpoints additionally enforce a per-IP byte budget (`UPLOAD_MB_PER_MINUTE`, default 200) from `Content-Length`; chunked uploads without it are rejected with `411`. The limiter is in-process: running multiple workers or instances multiplies the effective limit.

`X-Forwarded-For` is **not** trusted: on Render it is client-controlled. With `TRUST_PROXY_HEADERS=true` the app reads Cloudflare's `CF-Connecting-IP` (falling back to `True-Client-IP`), which clients cannot forge. If neither header is present (the service is not behind Cloudflare), the socket peer is used, so all clients share one bucket.

Background jobs (`/api/jobs`) live in memory: they survive client disconnects but are lost if the container restarts, and the UI asks the user to retry in that case. The classic synchronous endpoints remain available and unchanged.

Generated files are streamed page by page (peak memory stays flat regardless of page count), merges use native `pypdf` so text remains selectable, and uploaded files are removed automatically after the TTL.

The main upload screens also count PDF pages in the browser (lazy-loaded `pdf-lib`) and reject oversized documents before uploading; the server remains the source of truth.

## Deploy on Render

The repo ships a `Dockerfile` (frontend build + FastAPI + `poppler-utils` + `ghostscript`) and a `render.yaml` blueprint. FastAPI serves the built SPA, so the frontend and the API share a single origin.

1. Push the repo to GitHub.
2. In Render, choose **New → Blueprint**, connect this repo, and apply `render.yaml`.
3. Render builds the image and serves it at `https://<service>.onrender.com`.

Local Docker check:

```bash
docker build -t pdfeate .
docker run -p 8000:8000 pdfeate
```

Free plan caveats:

- The service spins down after 15 minutes of inactivity; the first request can take 30–60 s.
- 512 MB RAM. Very large PDFs at 200 DPI may exceed memory.
- `backend/uploads/` lives on the ephemeral container disk, so generated files are lost on redeploy or restart.

## API

All routes are under `/api`.

| Method | Route | Description |
|---|---|---|
| `POST` | `/api/upload` | Upload PDF(s) → ZIP of JPGs |
| `GET` | `/api/download/{zip_id}` | Download ZIP |
| `POST` | `/api/merge` | Merge PDFs + images → single PDF |
| `POST` | `/api/split` | Split PDF (modes: all/every/ranges) |
| `POST` | `/api/extract` | Extract specific pages |
| `POST` | `/api/compress` | Compress PDF (quality, reduce_dpi) |
| `POST` | `/api/watermark` | Add watermark text |
| `POST` | `/api/protect` | Encrypt with password |
| `POST` | `/api/unlock` | Remove password protection |
| `POST` | `/api/organize/upload` | Upload PDF for page editing |
| `GET` | `/api/organize/thumbnail/{id}/{page}` | Page thumbnail |
| `POST` | `/api/organize/apply` | Apply page changes |
| `DELETE` | `/api/organize/cleanup/{id}` | Clean up temporary files |
| `GET` | `/api/download-pdf/{file_id}` | Download PDF |
| `GET` | `/api/limits` | Current limits (used for client-side validation) |
| `POST` | `/api/jobs` | Start a background job (`convert`, `merge`, `split`, `compress`) |
| `GET` | `/api/jobs/{job_id}` | Job status, stage and progress |

## Project structure

```
pdfeate/
├── backend/
│   ├── app/
│   │   ├── config.py          # Limits, paths, quality settings
│   │   ├── main.py            # FastAPI app + CORS + lifespan
│   │   ├── routers/
│   │   │   └── pdf_router.py  # All endpoints
│   │   └── services/
│   │       └── pdf_service.py # Business logic (PDF → PDF)
│   ├── uploads/               # Generated ZIPs and PDFs
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api/client.ts      # HTTP client
│   │   ├── components/        # React components (one per feature)
│   │   ├── App.tsx            # Main page
│   │   └── App.css            # Styles
│   └── package.json
├── Makefile
└── README.md
```

## Notes

- The backend must run from the `backend/` directory (handled by the Makefile).
- Generated ZIP and PDF files persist in `backend/uploads/` until `make clean`.
- No authentication and no database.
