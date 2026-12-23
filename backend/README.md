# Local risk API

This API returns clearly labeled synthetic risk-grid data and proxies live NASA
FIRMS satellite fire detections for the frontend map.

From the repository root, install the backend dependencies and start the API:

```sh
python3 -m venv backend/.venv
backend/.venv/bin/python -m pip install -r backend/requirements.txt
backend/.venv/bin/python -m uvicorn app.main:app --reload --app-dir backend
```

Set `NASA_FIRMS_API_KEY` in the repository-root `.env.local` file.

The API listens at `http://localhost:8000`.


Run backend tests with:

```sh
PYTHONPATH=backend python3 -m unittest discover -s backend/tests
```

The values are not PyTorch predictions, calibrated probabilities, or official
warnings. Replace `demo_risk_score` in `app/model.py` with validated model
inference before presenting the scores as real-world risk.
