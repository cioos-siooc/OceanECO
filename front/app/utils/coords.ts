/**
 * Typed coordinates, one point per line. Accepts decimal degrees
 * ("48.6512, -123.4021", tab-separated spreadsheet columns, plain spaces),
 * hemisphere letters in either order ("48.65N 123.40W", "123.40W 48.65N"),
 * and degrees-minutes(-seconds) ("48°39.07'N 123°24.13'W", "48 39 4 N, 123 24 8 W").
 */
export type LatLng = { lat: number, lng: number }

/** Degrees from [d, m?, s?]; the sign comes from the degrees. */
function dms(parts: string[]): number | null {
  const n = parts.map(Number)
  if (!n.length || n.length > 3 || n.some(x => !Number.isFinite(x))) return null
  const [d, m = 0, s = 0] = n as [number, number?, number?]
  if (m < 0 || m >= 60 || s < 0 || s >= 60) return null
  const v = Math.abs(d) + m / 60 + s / 3600
  return parts[0]!.startsWith('-') ? -v : v
}

const words = (s: string) => s.replace(/,/g, ' ').trim().split(/\s+/).filter(Boolean)

export function parseLatLng(line: string): LatLng | null {
  const s = line.trim().toUpperCase().replace(/[°º'′"″]/g, ' ')
  let lat: number | null = null
  let lng: number | null = null

  if (/[NSEW]/.test(s)) {
    const hits = [...s.matchAll(/([^NSEW]*?)([NSEW])/g)]
    // Nothing may trail the last hemisphere letter.
    if (hits.length !== 2 || s.slice(hits.map(h => h[0]).join('').length).trim()) return null
    for (const [, num, hemi] of hits) {
      const v = dms(words(num!.replace(/^[\s,;]+/, '')))
      if (v == null || v < 0) return null
      if (hemi === 'N' || hemi === 'S') { if (lat != null) return null; lat = hemi === 'S' ? -v : v }
      else { if (lng != null) return null; lng = hemi === 'W' ? -v : v }
    }
  } else {
    const sep = /[,;\t]/.test(s)
    const halves = sep ? s.split(/[,;\t]/).map(p => p.trim()).filter(Boolean) : words(s)
    if (halves.length !== 2) return null
    lat = dms(sep ? words(halves[0]!) : [halves[0]!])
    lng = dms(sep ? words(halves[1]!) : [halves[1]!])
  }

  if (lat == null || lng == null || Math.abs(lat) > 90 || Math.abs(lng) > 180) return null
  return { lat, lng }
}

/** Every non-blank line as a point, or the first line that didn't parse (1-based). */
export function parseLatLngLines(text: string): { points: LatLng[] } | { badLine: number, text: string } {
  const points: LatLng[] = []
  const lines = text.split(/\r?\n/)
  for (let i = 0; i < lines.length; i++) {
    if (!lines[i]!.trim()) continue
    const p = parseLatLng(lines[i]!)
    if (!p) return { badLine: i + 1, text: lines[i]!.trim() }
    points.push(p)
  }
  return { points }
}
