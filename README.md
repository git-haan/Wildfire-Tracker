# Wildfire Tracker

A React app for viewing NASA FIRMS near-real-time satellite fire detections and
an experimental wildfire-risk layer on a MapLibre globe.

## Features

- Current-fire layer backed by NASA FIRMS VIIRS near-real-time data.
- Clustered fire detections at low zoom; individual detections appear
  when zoomed in. Clicking a point shows its observation time, confidence, and
  fire radiative power.
- A spherical globe with a black space background, using the OpenFreeMap
  Liberty vector style.
- 1-degree global risk cells with a next-24-hour forecast window.
  The API uses the included historical model when available and labels
  fallback values as synthetic demo data.

Satellite detections indicate observed heat, not confirmed fire perimeters.
The first trained PyTorch model estimates historical detection climatology from
location and seasonality; it does not use weather forecasts and is not an
official warning.

## Run locally

Start the backend using the instructions in [backend/README.md](./backend/README.md).
Then, in a second terminal:

```sh
cd frontend
npm install
npm start
```

Vercel deployment configuration is in the repository-root `vercel.json`; see
[backend/README.md](./backend/README.md) for the API environment variable and
Root Directory settings.

The map uses OpenFreeMap's public Liberty style and requires no map API key.
Map data is provided by OpenStreetMap contributors; map attribution is shown
on the globe. Keep `NASA_FIRMS_API_KEY` in the root `.env.local` file without a
`REACT_APP_` prefix so the NASA key stays on the backend. See
[backend/README.md](./backend/README.md) for the historical FIRMS download and
PyTorch training instructions.
