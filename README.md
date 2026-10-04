# NeuroLens EEG Seizure Dashboard

NeuroLens is a doctor-facing EEG analysis dashboard built with Next.js and React. It uploads EDF recordings to a Flask backend, tracks live processing progress, renders seizure probability and explainability outputs, stores results in patient analytics, and exports a structured clinical PDF report.

## What This App Does

- Uploads EDF recordings for AI-based seizure analysis.
- Polls backend progress in near real time (queue, preprocess, inference, postprocess).
- Visualizes seizure probability over time.
- Displays seizure events with timing, duration, and confidence.
- Shows explainability outputs:
	- Brain topography image (channel saliency mapped to scalp)
	- Top 3 important channels
	- Temporal attention bars for the 4-second seizure window
	- Raw attention image
- Saves completed analyses to patient analytics (local storage).
- Exports a sectioned PDF report for clinical review.

## Tech Stack

- Next.js 16.2.1
- React 19
- TypeScript
- Tailwind CSS v4
- Chart.js + react-chartjs-2
- jsPDF

## Project Structure

- `src/app/dashboard/DashboardClient.tsx`: Main dashboard workflow (upload, polling, rendering, report export).
- `src/app/dashboard/page.tsx`: Dashboard route entry.
- `src/components/dashboard/*`: Additional dashboard UI components.
- `app.py`: Flask backend API for EDF preprocessing and seizure inference.

## Prerequisites

- Node.js 20+
- npm 10+
- Python 3.10+ (project tested with Python 3.13 on Windows)

## Setup

### 1. Install Frontend Dependencies

```bash
npm install
```

### 2. Install Backend Dependencies

Use your virtual environment and install Python requirements used by `app.py`.

```bash
pip install -r requirements_streamlit.txt
```

If ONNX Runtime is required for accelerated CPU inference:

```bash
pip install onnxruntime onnxscript
```

### 3. Run Backend

```bash
python app.py
```

Default backend URL: `http://127.0.0.1:5055`

### 4. Run Frontend

```bash
npm run dev
```

Frontend URL: `http://localhost:3000`

## Environment Configuration

Optional frontend environment variable:

- `NEXT_PUBLIC_API_BASE_URL` (default: `http://127.0.0.1:5055`)

Example `.env.local`:

```env
NEXT_PUBLIC_API_BASE_URL=http://127.0.0.1:5055
```

## API Endpoints Used by Frontend

- `GET /health`
	- Backend readiness and runtime info.
- `POST /predict`
	- Multipart upload (`file`, optional `request_id`, etc.), returns analysis JSON.
- `GET /progress/<request_id>`
	- Progress object for current request.

## Frontend Analysis Flow

1. Doctor selects patient and uploads EDF file.
2. Frontend generates `request_id` and sends `POST /predict`.
3. Frontend polls `GET /progress/<request_id>` every 1.5s.
4. On success, frontend renders results and stores them in local storage.
5. Stored results are available in Patient Analytics history.

## Data Persistence

The app stores dashboard data in browser local storage:

- `neurolens_patients`: patient registry.
- `neurolens_recordings`: analysis history per patient, including full result payload.
- `neurolens_clinical_notes`: clinician notes.

## Explainability Outputs

### Brain Topography

- Generated from channel saliency for the highest-probability seizure window.
- Displays interpolated scalp map image and top 3 channels with scores.
- Includes primary focus channel and source window metadata in UI.

Important note: this is model explainability (importance), not direct clinical source localization.

### Temporal Attention

- 4 bars corresponding to 0-1s, 1-2s, 2-3s, 3-4s within the seizure window.
- Highest-attention second highlighted in red.
- Raw temporal attention image is displayed below bars.

## PDF Report Export

The generated PDF includes these sections in order:

1. Cover Page
	- Title, patient/doctor, date, report ID, disclaimer.
2. Event Timeline
	- Timeline bar and event cards (when, duration, confidence, interpretation).
3. Brain Topography
	- Topography image, color legend, top channels with importance scores.
4. Doctor's Notes
	- Clinician note text and verification status.
5. Next Steps
	- Template recommendation checkboxes and closing statement.

## Scripts

- `npm run dev`: start development server.
- `npm run build`: create production build.
- `npm run start`: start production server.
- `npm run lint`: run ESLint.

## Known Notes

- Tailwind class optimization suggestions may appear in editor diagnostics; these are style suggestions and not runtime blockers.
- For best local performance, keep the workspace on a fast local disk (not a slow network path).

## Troubleshooting

### Frontend loads but analysis fails

- Confirm backend is running on port 5055.
- Verify `NEXT_PUBLIC_API_BASE_URL` if using non-default backend URL.
- Check backend logs for EDF parsing errors.

### No topography or raw attention image

- These require seizure-positive analysis and enabled explainability generation on backend.
- Retry with a known seizure-containing EDF.

### ONNX runtime not used

- Install `onnxruntime` and `onnxscript` in the same Python environment used by backend.
- Verify `/health` reports `inference_runtime: onnxruntime`.