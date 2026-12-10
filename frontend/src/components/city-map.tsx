"use client";
import { CircleMarker, MapContainer, Popup, TileLayer, useMapEvents } from "react-leaflet";
import "leaflet/dist/leaflet.css";
import type { MapIssue } from "@/lib/community";

function Pick({onPick}:{onPick?:(lat:number,lon:number)=>void}) {
  useMapEvents({click(event){onPick?.(event.latlng.lat,event.latlng.lng);}});
  return null;
}
export default function CityMap({issues=[],center=[12.9716,77.5946],onPick}:{issues?:MapIssue[];center?:[number,number];onPick?:(lat:number,lon:number)=>void}) {
  return <MapContainer key={center.join(":")} center={center} zoom={13} className="city-map" scrollWheelZoom={false}>
    <TileLayer attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors' url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
    <Pick onPick={onPick} />
    {issues.map(issue=><CircleMarker key={issue.id} center={[issue.latitude,issue.longitude]} radius={8} pathOptions={{color:issue.status==="resolved"||issue.status==="closed"?"#183b32":"#9c592b",fillOpacity:.8}}>
      <Popup><strong>{issue.category.replaceAll("_"," ")}</strong><p>{issue.status.replaceAll("_"," ")}</p><p>Reported {issue.date}. Approximate area.</p></Popup>
    </CircleMarker>)}
  </MapContainer>;
}
