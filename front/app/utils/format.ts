/** One way to print a position everywhere in the UI: `48.651°N 123.402°W`. */
export function fmtCoord(lat: number, lng: number, digits = 3): string {
  return `${Math.abs(lat).toFixed(digits)}°${lat >= 0 ? 'N' : 'S'} ${Math.abs(lng).toFixed(digits)}°${lng >= 0 ? 'E' : 'W'}`
}

/** One way to print a depth in metres: one decimal under 10 m, always a space before the unit. */
export function fmtDepth(d: number): string {
  return `${d.toFixed(d < 10 ? 1 : 0)} m`
}
