# Local risk API and PyTorch pilot

The API proxies live NASA FIRMS satellite detections and serves a fixed
1-degree global risk grid. The repository includes a trained checkpoint
through 2025-09-29; if the checkpoint is unavailable, the risk endpoint
returns clearly labeled synthetic demo data. The PyTorch-trained model
estimates the probability of a new detected active fire from location and
seasonality. It does not use weather forecasts, is not an operational
fire-danger rating, and must not be used for safety decisions.

## Download training data

1. Open the [NASA FIRMS Archive Download page](https://firms.modaps.eosdis.nasa.gov/download/)
   and sign in with Earthdata or the email-code option.
2. Select **VIIRS S-NPP 375 m active fire** standard archive data. For a global
   area, FIRMS limits each request to at most one year; request one calendar
   year at a time rather than combining multiple years into one request. Get at
   least three years of history; five or more is preferable for seasonal
   training and validation.
3. Save each yearly CSV in `data/raw/firms/`, for example
   `VIIRS_SNPP_SP_2021.csv`, `VIIRS_SNPP_SP_2022.csv`, and
   `VIIRS_SNPP_SP_2023.csv`. Use years available in the standard archive. The
   trainer reads and combines every `.csv` file in that directory, so you do
   not need to merge the downloads.

The archive covers data older than the most recent seven days and replaces
near-real-time data with standard-quality data as it becomes available. Training
reads the local files only; it does not call the FIRMS API or use
`NASA_FIRMS_API_KEY`. The ignored `data/` directory keeps raw downloads out of
Git.

## Train the model

From the repository root, create the environment, install dependencies, and
train:

```sh
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements-training.txt
PYTHONPATH=backend backend/.venv/bin/python -m app.train_model \
  --input data/raw/firms
```

The target is a cell-day with at least one nominal- or high-confidence VIIRS
detection after more than seven days without a detection in that same cell.
The trainer uses all one-degree cell-days, samples weighted negative examples
to keep CPU and memory use manageable, and holds out the final year for a
time-based Brier-score check against a constant-rate baseline. Model inputs
are fixed cell location and day of year only. This is a seasonal historical
baseline, not a weather-driven short-term forecast.

Training saves the portable checkpoint at
`backend/models/firms_detection_probability.json`. It contains only the small
trained weights and metadata, not the source CSVs or PyTorch package. Commit
this JSON artifact so deployments can load the trained model.

The API runtime installs only `backend/requirements.txt`; PyTorch is kept in
`backend/requirements-training.txt` for local training. The API uses NumPy for
inference so its Vercel function stays within the standard Python bundle size
limit.

## Deploy frontend and API together on Vercel

The repository-root `vercel.json` defines two Vercel Services: the React app
from `frontend/` and the FastAPI app from `backend/`. It routes `/api/*` to
FastAPI and other paths to the frontend. In Vercel, set the project's Root
Directory to the repository root and remove project-level build/output command
overrides so the service configuration is used.

Add `NASA_FIRMS_API_KEY` as a Vercel environment variable for the deployment
environments you use. Do not add the key to a `REACT_APP_` variable. The
frontend calls `/api/...` on the same origin; the Create React App `proxy`
setting forwards those requests to `localhost:8000` during local development.
Redeploy after changing the Vercel project settings or environment variables.

## Run the API

Set `NASA_FIRMS_API_KEY` in the repository-root `.env.local` file for the
separate current-fire layer, then start the API:

```sh
backend/.venv/bin/python -m uvicorn app.main:app --reload --app-dir backend
```

The API listens at `http://localhost:8000`. The risk endpoint accepts
`day_offset=0..4` and optional viewport bounds (`west`, `south`, `east`,
`north`). Each returned polygon keeps its full fixed one-degree boundaries;
zooming filters visible cells but does not change or refine the grid.

Run backend tests with:

```sh
PYTHONPATH=backend backend/.venv/bin/python -m unittest discover -s backend/tests
```
