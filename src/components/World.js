import {
    Map as MapLibreMap,
    NavigationControl,
    Popup,
    setWorkerUrl,
} from 'maplibre-gl';
import 'maplibre-gl/dist/maplibre-gl.css';
import { useEffect, useRef, useState } from 'react';

const riskApiUrl = (process.env.REACT_APP_RISK_API_URL || 'http://localhost:8000')
    .replace(/\/$/, '');
const DEFAULT_CENTER = { lat: 20, lng: 0 };
const BASEMAP_STYLE = 'https://tiles.openfreemap.org/styles/liberty';
const EMPTY_FEATURE_COLLECTION = { type: 'FeatureCollection', features: [] };
const FORECAST_WINDOWS = [
    { label: 'Next 24 hours', dayOffset: 0 },
    { label: '24–48 hours', dayOffset: 1 },
    { label: '48–72 hours', dayOffset: 2 },
    { label: '72–96 hours', dayOffset: 3 },
    { label: '96–120 hours', dayOffset: 4 },
];
const RISK_COLORS = {
    low: '#2f9e44',
    moderate: '#f0c419',
    high: '#f08c00',
    extreme: '#d62828',
};
const FIRE_DETECTION_TIMEOUT_MS = 25000;
const FIRE_REFRESH_INTERVAL_MS = 15 * 60 * 1000;

const formatForecastTime = value => new Date(value).toLocaleString([], {
    month: 'short',
    day: 'numeric',
    hour: 'numeric',
    minute: '2-digit',
});

const World = ({ center = DEFAULT_CENTER }) => {
    const mapContainerRef = useRef(null);
    const [map, setMap] = useState(null);
    const [mapError, setMapError] = useState('');
    const [activeLayer, setActiveLayer] = useState('fires');
    const [viewports, setViewports] = useState(null);
    const [fireDetections, setFireDetections] = useState([]);
    const [fireRefreshCycle, setFireRefreshCycle] = useState(0);
    const [dayOffset, setDayOffset] = useState(0);
    const [riskForecast, setRiskForecast] = useState(null);
    const [riskError, setRiskError] = useState('');
    const [riskLoading, setRiskLoading] = useState(false);
    const { lat: centerLat, lng: centerLng } = center;

    useEffect(() => {
        if (!mapContainerRef.current) return undefined;

        setWorkerUrl(`${process.env.PUBLIC_URL || ''}/maplibre-gl-worker.mjs`);
        const instance = new MapLibreMap({
            container: mapContainerRef.current,
            style: BASEMAP_STYLE,
            center: [centerLng, centerLat],
            zoom: 1.8,
            minZoom: 1,
            maxZoom: 18,
            attributionControl: true,
        });
        let styleLoaded = false;

        instance.addControl(new NavigationControl(), 'bottom-right');
        instance.on('error', event => {
            if (!styleLoaded && event.error) {
                setMapError(event.error.message || 'Unable to load the basemap.');
            }
        });
        instance.once('load', () => {
            styleLoaded = true;
            instance.setProjection({ type: 'globe' });
            instance.setSky({
                'sky-color': '#000000',
                'horizon-color': '#000000',
                'fog-color': '#000000',
                'sky-horizon-blend': 0,
                'horizon-fog-blend': 0,
                'fog-ground-blend': 0,
                'atmosphere-blend': 0,
            });
            instance.addSource('fire-detections', {
                type: 'geojson',
                data: EMPTY_FEATURE_COLLECTION,
                cluster: true,
                clusterRadius: 50,
                clusterMaxZoom: 5,
            });
            instance.addLayer({
                id: 'fire-clusters',
                type: 'circle',
                source: 'fire-detections',
                filter: ['has', 'point_count'],
                paint: {
                    'circle-color': [
                        'step',
                        ['get', 'point_count'],
                        '#ffeda0',
                        20, '#feb24c',
                        100, '#fd8d3c',
                        500, '#f03b20',
                        1000, '#bd0026',
                    ],
                    'circle-radius': [
                        'step',
                        ['get', 'point_count'],
                        14,
                        20, 18,
                        100, 23,
                        500, 28,
                    ],
                    'circle-opacity': 0.88,
                    'circle-stroke-color': '#fff',
                    'circle-stroke-width': 1,
                },
            });
            instance.addLayer({
                id: 'fire-cluster-count',
                type: 'symbol',
                source: 'fire-detections',
                filter: ['has', 'point_count'],
                layout: {
                    'text-field': ['get', 'point_count_abbreviated'],
                    'text-size': 12,
                },
                paint: { 'text-color': '#202124' },
            });
            instance.addLayer({
                id: 'fire-points',
                type: 'circle',
                source: 'fire-detections',
                filter: ['!', ['has', 'point_count']],
                paint: {
                    'circle-radius': [
                        'interpolate',
                        ['linear'],
                        ['sqrt', ['max', ['get', 'fire_radiative_power_mw'], 0]],
                        0, 3,
                        10, 7,
                    ],
                    'circle-color': '#ff4b23',
                    'circle-opacity': 0.9,
                    'circle-stroke-color': '#64190a',
                    'circle-stroke-width': 1,
                },
            });
            instance.addSource('risk-forecast', {
                type: 'geojson',
                data: EMPTY_FEATURE_COLLECTION,
            });
            instance.addLayer({
                id: 'risk-cells',
                type: 'fill',
                source: 'risk-forecast',
                paint: {
                    'fill-color': [
                        'match',
                        ['get', 'risk_level'],
                        'low', RISK_COLORS.low,
                        'moderate', RISK_COLORS.moderate,
                        'high', RISK_COLORS.high,
                        'extreme', RISK_COLORS.extreme,
                        '#808080',
                    ],
                    'fill-opacity': 0.4,
                    'fill-outline-color': [
                        'match',
                        ['get', 'risk_level'],
                        'low', RISK_COLORS.low,
                        'moderate', RISK_COLORS.moderate,
                        'high', RISK_COLORS.high,
                        'extreme', RISK_COLORS.extreme,
                        '#808080',
                    ],
                },
                layout: { visibility: 'none' },
            });
            const zoomToCluster = event => {
                const cluster = event.features?.[0];
                if (!cluster) return;
                const source = instance.getSource('fire-detections');
                source.getClusterExpansionZoom(cluster.properties.cluster_id)
                    .then(zoom => instance.easeTo({
                        center: cluster.geometry.coordinates,
                        zoom,
                    }))
                    .catch(error => {
                        setMapError(error.message || 'Unable to expand fire cluster.');
                    });
            };
            instance.on('click', 'fire-clusters', zoomToCluster);
            instance.on('click', 'fire-cluster-count', zoomToCluster);
            instance.on('click', 'fire-points', event => {
                const feature = event.features?.[0];
                if (!feature) return;
                const { properties = {} } = feature;
                const content = document.createElement('div');
                const heading = document.createElement('strong');
                heading.textContent = 'NASA FIRMS satellite detection';
                const detail = document.createElement('div');
                detail.textContent =
                    `Observed: ${formatForecastTime(properties.observed_at)} · ` +
                    `FRP: ${properties.fire_radiative_power_mw} MW · ` +
                    `Confidence: ${properties.confidence}`;
                content.append(heading, detail);
                new Popup()
                    .setLngLat(event.lngLat)
                    .setDOMContent(content)
                    .addTo(instance);
            });
            instance.on('click', 'risk-cells', event => {
                const feature = event.features?.[0];
                if (!feature) return;
                const {
                    risk_level: level,
                    risk_score: score,
                    probability,
                    is_demo: isDemo,
                    day_offset: forecastDay,
                } = feature.properties;
                const content = document.createElement('div');
                const heading = document.createElement('strong');
                heading.textContent = `${level[0].toUpperCase()}${level.slice(1)} risk`;
                const detail = document.createElement('div');
                detail.textContent = isDemo
                    ? `Demo index: ${score}/100.`
                    : `${(probability * 100).toFixed(2)}% chance of a new detected ` +
                        `fire for forecast day ${forecastDay + 1}.`;
                content.append(heading, detail);
                new Popup()
                    .setLngLat(event.lngLat)
                    .setDOMContent(content)
                    .addTo(instance);
            });
            ['fire-clusters', 'fire-cluster-count', 'fire-points', 'risk-cells'].forEach(layerId => {
                instance.on('mouseenter', layerId, () => {
                    instance.getCanvas().style.cursor = 'pointer';
                });
                instance.on('mouseleave', layerId, () => {
                    instance.getCanvas().style.cursor = '';
                });
            });
            setMapError('');
            setMap(instance);
        });

        return () => {
            instance.remove();
            setMap(null);
        };
    }, [centerLat, centerLng]);

    useEffect(() => {
        if (!map) return undefined;

        const updateViewport = () => {
            const bounds = map.getBounds();
            if (!bounds) return;

            const west = Math.max(-180, bounds.getWest());
            const east = Math.min(180, bounds.getEast());
            const south = Math.max(-90, bounds.getSouth());
            const north = Math.min(90, bounds.getNorth());
            const visibleAreas = west <= east
                ? [{ west, south, east, north }]
                : [
                    { west, south, east: 180, north },
                    { west: -180, south, east, north },
                ];
            setViewports(visibleAreas);
        };

        map.on('moveend', updateViewport);
        updateViewport();
        return () => map.off('moveend', updateViewport);
    }, [map]);

    useEffect(() => {
        if (activeLayer !== 'fires' || !viewports) return undefined;

        const controller = new AbortController();
        let timedOut = false;
        const timeoutId = window.setTimeout(
            () => {
                timedOut = true;
                controller.abort();
            },
            FIRE_DETECTION_TIMEOUT_MS
        );
        const refreshIntervalId = window.setInterval(
            () => setFireRefreshCycle(count => count + 1),
            FIRE_REFRESH_INTERVAL_MS
        );
        const fetchDetections = async () => {
            try {
                const results = await Promise.all(viewports.map(async viewport => {
                    const params = new URLSearchParams({
                        west: String(viewport.west),
                        south: String(viewport.south),
                        east: String(viewport.east),
                        north: String(viewport.north),
                    });
                    const response = await fetch(
                        `${riskApiUrl}/api/v1/fires?${params}`,
                        { signal: controller.signal }
                    );
                    if (!response.ok) {
                        let message = `Fire API returned HTTP ${response.status}.`;
                        try {
                            const errorBody = await response.json();
                            if (typeof errorBody.detail === 'string') {
                                message = errorBody.detail;
                            }
                        } catch (error) {
                            if (!(error instanceof SyntaxError)) throw error;
                        }
                        throw new Error(message);
                    }
                    const data = await response.json();
                    if (!Array.isArray(data.features) || !data.metadata) {
                        throw new Error('Fire API returned an invalid response.');
                    }
                    return data;
                }));
                const featuresById = new Map();
                results.forEach(result => {
                    result.features.forEach(feature => featuresById.set(feature.id, feature));
                });
                setFireDetections([...featuresById.values()]);
            } catch (error) {
                if (error instanceof Error && error.name === 'AbortError') {
                    if (timedOut) {
                        console.error('NASA FIRMS request timed out after 25 seconds.');
                    }
                    return;
                }
                console.error('Unable to load NASA FIRMS satellite detections.', error);
            }
        };

        const debounceId = window.setTimeout(fetchDetections, 500);
        return () => {
            window.clearTimeout(debounceId);
            window.clearTimeout(timeoutId);
            window.clearInterval(refreshIntervalId);
            controller.abort();
        };
    }, [activeLayer, fireRefreshCycle, viewports]);

    useEffect(() => {
        if (activeLayer !== 'risk' || !viewports) return undefined;

        const controller = new AbortController();
        const fetchRisk = async () => {
            setRiskLoading(true);
            setRiskError('');
            setRiskForecast(null);

            try {
                const results = await Promise.all(viewports.map(async viewport => {
                    const params = new URLSearchParams({
                        day_offset: String(dayOffset),
                        west: String(viewport.west),
                        south: String(viewport.south),
                        east: String(viewport.east),
                        north: String(viewport.north),
                    });
                    const response = await fetch(
                        `${riskApiUrl}/api/v1/risk?${params}`,
                        { signal: controller.signal }
                    );
                    if (!response.ok) {
                        throw new Error(`Risk API returned HTTP ${response.status}.`);
                    }
                    return response.json();
                }));
                const featuresById = new Map();
                results.forEach(result => {
                    result.features.forEach(feature => featuresById.set(feature.id, feature));
                });
                setRiskForecast({
                    ...results[0],
                    features: [...featuresById.values()],
                });
            } catch (error) {
                if (error.name !== 'AbortError') {
                    setRiskError(
                        error instanceof Error
                            ? error.message
                            : 'Unable to load the risk forecast.'
                    );
                }
            } finally {
                if (!controller.signal.aborted) setRiskLoading(false);
            }
        };

        fetchRisk();
        return () => controller.abort();
    }, [activeLayer, dayOffset, viewports]);

    useEffect(() => {
        if (!map) return;
        const visibility = activeLayer === 'fires' ? 'visible' : 'none';
        ['fire-clusters', 'fire-cluster-count', 'fire-points'].forEach(layerId => {
            map.setLayoutProperty(layerId, 'visibility', visibility);
        });
        map.setLayoutProperty(
            'risk-cells',
            'visibility',
            activeLayer === 'risk' ? 'visible' : 'none'
        );
        map.getSource('fire-detections')?.setData({
            type: 'FeatureCollection',
            features: fireDetections,
        }).catch(error => {
            console.error('Unable to display NASA FIRMS satellite detections.', error);
        });
    }, [activeLayer, fireDetections, map]);

    useEffect(() => {
        if (!map || !riskForecast) return;
        map.getSource('risk-forecast')?.setData(riskForecast).catch(error => {
            setRiskError(error.message || 'Unable to display the risk forecast.');
        });
    }, [map, riskForecast]);

    return (
        <div className="world-map">
            <div ref={mapContainerRef} className="world-map-canvas" />
            <section className="map-layer-panel" aria-label="Map display controls">
                <div className="map-layer-buttons" role="group" aria-label="Map layer">
                    <button
                        type="button"
                        aria-pressed={activeLayer === 'fires'}
                        className={activeLayer === 'fires' ? 'active' : ''}
                        onClick={() => setActiveLayer('fires')}
                    >
                        Current fires
                    </button>
                    <button
                        type="button"
                        aria-pressed={activeLayer === 'risk'}
                        className={activeLayer === 'risk' ? 'active' : ''}
                        onClick={() => setActiveLayer('risk')}
                    >
                        Risk forecast
                    </button>
                </div>

                {activeLayer === 'risk' && (
                    <>
                        <label className="forecast-select-label" htmlFor="forecast-window">
                            Forecast window
                        </label>
                        <select
                            id="forecast-window"
                            value={dayOffset}
                            onChange={event => setDayOffset(Number(event.target.value))}
                        >
                            {FORECAST_WINDOWS.map(window => (
                                <option key={window.dayOffset} value={window.dayOffset}>
                                    {window.label}
                                </option>
                            ))}
                        </select>
                        {riskForecast?.metadata && (
                            <>
                                <p className="demo-warning">
                                    {riskForecast.metadata.disclaimer}
                                </p>
                                <p className="forecast-period">
                                    Forecast: {formatForecastTime(riskForecast.metadata.forecast_start)}
                                    {' – '}
                                    {formatForecastTime(riskForecast.metadata.forecast_end)}
                                    <br />
                                    Grid updated: {formatForecastTime(riskForecast.metadata.generated_at)}
                                </p>
                            </>
                        )}
                        {riskLoading && <p role="status">Loading risk grid…</p>}
                        {riskError && (
                            <p className="map-control-error" role="alert">
                                Risk API unavailable: {riskError}
                                <br />
                                Start it with the instructions in backend/README.md.
                            </p>
                        )}
                        <div className="risk-legend" aria-label="Risk probability legend">
                            {Object.entries(RISK_COLORS).map(([level, color]) => (
                                <span key={level}>
                                    <i style={{ backgroundColor: color }} />
                                    {riskForecast?.metadata.data_status === 'trained_climatology'
                                        ? ({
                                            low: 'Low (<1%)',
                                            moderate: '1–5%',
                                            high: '5–20%',
                                            extreme: '≥20%',
                                        }[level])
                                        : level[0].toUpperCase() + level.slice(1)}
                                </span>
                            ))}
                        </div>
                    </>
                )}
            </section>

            {mapError && (
                <div role="alert" className="map-load-error">
                    Map could not be loaded: {mapError}
                </div>
            )}
            <button
                onClick={() => { window.location.hash = '#/'; }}
                className="button"
                aria-label="Back to home"
            >
                <span style={{ fontSize: 16, lineHeight: 1 }}>&larr;</span>
            </button>
        </div>
    );
};

export default World;
