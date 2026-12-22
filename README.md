# Wildfire Tracker

<<<<<<< HEAD
A React Application that visualizes recent wildfire events on a Google Map using NASA's EONET API and `@vis.gl/react-google-maps`.

![Map](wildfire.png)
=======
A small React app that visualizes recent wildfire events on a Google Map using NASA's EONET API and the `maps3d` library.
>>>>>>> 597a153 (fix: api)

**Quick overview**
- Landing page (`/`) with an Open button that navigates to the app.
- Interactive map page (`#/app`) that shows wildfire markers from the EONET feed.
- Markers are displayed as fire icons; each marker is positioned using the most recent geometry from the event.

**Features**
- Live event fetch from EONET (https://eonet.gsfc.nasa.gov/api/v3/events)
<<<<<<< HEAD
- Google Maps rendering via `@vis.gl/react-google-maps`
- Simple landing page and back navigation
=======
- Google Maps 3D rendering via the Maps JavaScript API `maps3d` library
- Simple landing page and back navigation
>>>>>>> 597a153 (fix: api)
