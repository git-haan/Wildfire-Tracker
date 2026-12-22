import { useEffect, useMemo, useRef, useState } from 'react';

const apiKey = process.env.REACT_APP_GOOGLE_MAPS_API_KEY;
const DEFAULT_CENTER = { lat: 33.7490, lng: -84.3880 };
let maps3dReadyPromise;

const loadMaps3d = () => {
    if (!apiKey) {
        return Promise.reject(
            new Error('Set REACT_APP_GOOGLE_MAPS_API_KEY in .env.local.')
        );
    }

    if (!maps3dReadyPromise) {
        maps3dReadyPromise = new Promise((resolve, reject) => {
            const script = document.createElement('script');
            const params = new URLSearchParams({
                key: apiKey,
                v: 'beta',
                libraries: 'maps3d',
                loading: 'async',
            });

            script.src = `https://maps.googleapis.com/maps/api/js?${params}`;
            script.async = true;
            script.onload = () => {
                customElements.whenDefined('gmp-map-3d').then(resolve, reject);
            };
            script.onerror = () => {
                reject(new Error('Failed to load the Google Maps JavaScript API.'));
            };
            document.head.appendChild(script);
        }).catch(error => {
            maps3dReadyPromise = null;
            throw error;
        });
    }

    return maps3dReadyPromise;
};

const World = ({
    eventData,
    center = DEFAULT_CENTER,
}) => {
    const mapContainerRef = useRef(null);
    const [maps3d, setMaps3d] = useState(null);
    const [mapError, setMapError] = useState('');
    const { lat: centerLat, lng: centerLng } = center;

    const wildfireMarkers = useMemo(
        () => eventData.flatMap(event => {
            const isWildfire = event.categories?.some(
                category => category.id === 'wildfires' || category.title === 'Wildfires'
            );
            const coords = event.geometry?.[0]?.coordinates;

            if (!isWildfire || !coords) return [];

            const [lng, lat] = coords;
            return [{ id: event.id, title: event.title, position: { lat, lng } }];
        }),
        [eventData]
    );

    useEffect(() => {
        let cancelled = false;

        loadMaps3d()
            .then(() => {
                if (cancelled || !mapContainerRef.current) return;

                const map = document.createElement('gmp-map-3d');
                map.setAttribute('center', `${centerLat},${centerLng},0`);
                map.setAttribute('mode', 'HYBRID');
                map.setAttribute('range', '10000000');
                map.setAttribute('tilt', '0');
                map.style.width = '100%';
                map.style.height = '100%';
                mapContainerRef.current.replaceChildren(map);
                setMaps3d(map);
            })
            .catch(error => {
                if (!cancelled) {
                    setMapError(
                        error instanceof Error
                            ? error.message
                            : 'Unable to load Google Maps 3D.'
                    );
                }
            });

        return () => {
            cancelled = true;
        };
    }, [centerLat, centerLng]);

    useEffect(() => {
        if (!maps3d) return;

        const markers = wildfireMarkers.map(fire => {
            const marker = document.createElement('gmp-marker');
            marker.setAttribute(
                'position',
                `${fire.position.lat},${fire.position.lng}`
            );
            marker.setAttribute('title', fire.title);
            const icon = document.createElement('span');
            icon.className = 'fire-marker';
            icon.textContent = '🔥';
            marker.appendChild(icon);
            return marker;
        });

        maps3d.replaceChildren(...markers);
    }, [maps3d, wildfireMarkers]);

    return (
        <div style={{ height: '100vh', width: '100%', position: 'relative' }}>
            <div ref={mapContainerRef} style={{ height: '100%', width: '100%' }} />
            {mapError && (
                <div role="alert" style={{ position: 'absolute', top: 16, left: 16 }}>
                    Google Maps could not be loaded: {mapError}
                </div>
            )}
            <button
                onClick={() => { window.location.hash = '#/'; }}
                className='button'
            >
                <span style={{ fontSize: 16, lineHeight: 1 }}>&larr;</span>
            </button>
        </div>
    );
};

export default World;
