// Leaflet itself, loaded only when a map is on screen (its code and CSS stay out of the first page load).
// OpenStreetMap's own tiles (free, no key), darkened in CSS to match the site; a bronze dot as the pin (no images).
import 'leaflet/dist/leaflet.css'
import './map.css'

import L from 'leaflet'

export type LatLng = { lat: number; lng: number }
export type MapHandle = { setPin: (p: LatLng | null, fly?: boolean) => void; destroy: () => void }

const TILES = 'https://tile.openstreetmap.org/{z}/{x}/{y}.png'
const ATTRIBUTION = '&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
const EGYPT: L.LatLngTuple = [30.4, 31.2]

const dot = L.divIcon({
  className: 'daleel-pin',
  html: '<span style="display:block;width:18px;height:18px;border-radius:999px;background:#d4a26c;border:3px solid #14120f;box-shadow:0 0 0 7px rgba(212,162,108,.28)"></span>',
  iconSize: [18, 18],
  iconAnchor: [9, 9],
})

/** A map in `el`. `onPick`: the team may click or drag to move the pin; without it the map only shows it. */
export function mountMap(el: HTMLElement, pin: LatLng | null, zoom: number, onPick?: (p: LatLng) => void): MapHandle {
  const map = L.map(el, { zoomControl: true, attributionControl: true, scrollWheelZoom: Boolean(onPick) })
  L.tileLayer(TILES, { attribution: ATTRIBUTION, maxZoom: 19, className: 'daleel-tiles' }).addTo(map)
  map.setView(pin ? [pin.lat, pin.lng] : EGYPT, pin ? zoom : 6)
  let marker: L.Marker | null = null
  const place = (p: LatLng | null, fly = false) => {
    if (!p) {
      marker?.remove()
      marker = null
      return
    }
    if (!marker) {
      marker = L.marker([p.lat, p.lng], { icon: dot, draggable: Boolean(onPick), keyboard: false })
      if (onPick) marker.on('dragend', () => marker && onPick(marker.getLatLng()))
      marker.addTo(map)
    } else marker.setLatLng([p.lat, p.lng])
    if (fly) map.setView([p.lat, p.lng], Math.max(map.getZoom(), zoom))
  }
  place(pin)
  if (onPick) map.on('click', (e: L.LeafletMouseEvent) => onPick(e.latlng))
  // the map may be laid out after it mounts (a modal opening): measure again once the page settles
  const settle = window.setTimeout(() => map.invalidateSize(), 120)
  return {
    setPin: place,
    destroy: () => {
      window.clearTimeout(settle)
      map.remove()
    },
  }
}
