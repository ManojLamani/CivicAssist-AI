"use client";
import { Fragment, useMemo, useState } from "react";
import {
  Circle,
  CircleMarker,
  MapContainer,
  Popup,
  TileLayer,
  Tooltip,
  useMapEvents,
} from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { MapIssue } from "@/lib/community";

function Layers({
  issues,
  onPick,
  selected,
  hotspots,
}: {
  issues: MapIssue[];
  onPick?: (lat: number, lon: number) => void;
  selected?: [number, number];
  hotspots: boolean;
}) {
  const [zoom, setZoom] = useState(13);
  const map = useMapEvents({
    click(event) {
      onPick?.(event.latlng.lat, event.latlng.lng);
    },
    zoomend() {
      setZoom(map.getZoom());
    },
  });
  const clusters = useMemo(() => {
    const size = 360 / 2 ** (zoom + 3);
    const groups = new Map<string, MapIssue[]>();
    for (const issue of issues) {
      const key = `${Math.floor(issue.latitude / size)}:${Math.floor(issue.longitude / size)}`;
      groups.set(key, [...(groups.get(key) ?? []), issue]);
    }
    return [...groups.values()];
  }, [issues, zoom]);
  return (
    <>
      {selected && (
        <CircleMarker
          bubblingMouseEvents={false}
          center={selected}
          radius={11}
          pathOptions={{
            color: "#183b32",
            fillColor: "#d4ef76",
            fillOpacity: 1,
          }}
        >
          <Tooltip permanent>Selected report location</Tooltip>
        </CircleMarker>
      )}
      {clusters.map((group) => {
        const lat =
          group.reduce((n, row) => n + row.latitude, 0) / group.length;
        const lon =
          group.reduce((n, row) => n + row.longitude, 0) / group.length;
        const issue = group[0];
        return (
          <Fragment key={issue.id}>
            {hotspots && group.length > 1 && (
              <Circle
                interactive={false}
                center={[lat, lon]}
                radius={Math.min(650, group.length * 70)}
                pathOptions={{ color: "#b46032", fillOpacity: 0.16, weight: 1 }}
              />
            )}
            <CircleMarker
              bubblingMouseEvents={false}
              center={[lat, lon]}
              radius={group.length > 1 ? 16 : 8}
              pathOptions={{
                color:
                  group.length > 1
                    ? "#183b32"
                    : issue.status === "resolved" || issue.status === "closed"
                      ? "#183b32"
                      : "#9c592b",
                fillOpacity: 0.85,
              }}
              eventHandlers={
                group.length > 1
                  ? {
                      click: () =>
                        map.setView([lat, lon], Math.min(19, zoom + 2)),
                    }
                  : undefined
              }
            >
              {group.length > 1 ? (
                <Tooltip permanent direction="center" className="cluster-count">
                  {group.length}
                </Tooltip>
              ) : (
                <Popup>
                  <strong>{issue.category.replaceAll("_", " ")}</strong>
                  <p>{issue.status.replaceAll("_", " ")}</p>
                  <p>Reported {issue.date}. Approximate area.</p>
                </Popup>
              )}
            </CircleMarker>
          </Fragment>
        );
      })}
    </>
  );
}
export default function CityMap({
  issues = [],
  center = [12.9716, 77.5946],
  onPick,
  selected,
  hotspots = false,
}: {
  issues?: MapIssue[];
  center?: [number, number];
  onPick?: (lat: number, lon: number) => void;
  selected?: [number, number];
  hotspots?: boolean;
}) {
  return (
    <MapContainer
      key={center.join(":")}
      center={center}
      zoom={13}
      className="city-map"
      scrollWheelZoom={false}
    >
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <Layers
        issues={issues}
        onPick={onPick}
        selected={selected}
        hotspots={hotspots}
      />
    </MapContainer>
  );
}
