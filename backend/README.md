# Local risk API and PyTorch pilot

The API proxies live NASA FIRMS satellite detections and serves a fixed
1-degree global risk grid. Before a model checkpoint is trained, the risk
endpoint returns clearly labeled synthetic demo data. The first trained
PyTorch model estimates the probability of a new detected active fire from
location and seasonality. It does not use weather forecasts, is not an
operational fire-danger rating, and must not be used for safety decisions.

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
backend/.venv/bin/python -m pip install -r backend/requirements.txt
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

The checkpoint is saved at
`backend/models/firms_detection_probability.pt` (ignored by Git). Restart the
API after training so it loads the checkpoint. Without a checkpoint, the API
continues to return demo scores and labels them as demo.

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
