const fs = require('fs');
const path = require('path');

const source = require.resolve('maplibre-gl/dist/maplibre-gl-worker.mjs');
const destination = path.resolve(__dirname, '../public/maplibre-gl-worker.mjs');

fs.copyFileSync(source, destination);
