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
- Risk forecast layer with selectable 24-hour windows. Risk values are
  synthetic demo data, not PyTorch predictions or official warnings.

Satellite detections indicate observed heat, not confirmed fire perimeters.

## Run locally

Start the backend using the instructions in [backend/README.md](./backend/README.md).
Then, in a second terminal:

```sh
npm install
npm start
```

The map uses OpenFreeMap's public Liberty style and requires no map API key.
Map data is provided by OpenStreetMap contributors; map attribution is shown
on the globe. Keep `NASA_FIRMS_API_KEY` in the root `.env.local` file without a
`REACT_APP_` prefix so the NASA key stays on the backend.
