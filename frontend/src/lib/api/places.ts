// Pins on the map (batch T1): a project's, a unit's own, and a pasted Google Maps link → its pin. Shapes mirror
// backend services/places.py. Coordinates go up as strings with 6 decimals (the API keeps them exactly).
import type { ApiClient } from './client'

/** A pin as the API returns it. */
export type Pin = { lat: number; lng: number }
/** A pin as the API takes it (exact decimals). */
export type PinIn = { lat: string; lng: string }

/** Output: where a unit is on the team's form. `pin`: where it shows (its own or its project's). */
export type UnitPlace = { same_as_project: boolean; pin: Pin | null; project_pin: Pin | null }
/** Input: a unit's place — its project's (`same_as_project`), or its own pin. */
export type UnitPlaceIn = { same_as_project: boolean; pin?: PinIn | null }
/** Output: where a unit is, on the site. `own`: the unit's own pin rather than its project's. */
export type PlaceOut = { lat: number; lng: number; maps_url: string; own: boolean }

export const pinIn = (p: Pin): PinIn => ({ lat: p.lat.toFixed(6), lng: p.lng.toFixed(6) })
export const mapsUrl = (p: Pin) => `https://www.google.com/maps/search/?api=1&query=${p.lat.toFixed(6)},${p.lng.toFixed(6)}`

export function placesApi(api: ApiClient) {
  return {
    resolve: (link: string) => api.post<Pin>('/staff/places/resolve', { link }, { auth: true }),
    setProject: (code: string, pin: Pin) => api.request<Pin>('PUT', `/staff/projects/${encodeURIComponent(code)}/place`, { body: pinIn(pin), auth: true }),
    setUnit: (code: string, body: UnitPlaceIn) => api.request<UnitPlace>('PUT', `/staff/units/${encodeURIComponent(code)}/place`, { body, auth: true }),
  }
}

export type PlacesApi = ReturnType<typeof placesApi>
