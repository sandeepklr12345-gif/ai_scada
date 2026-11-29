/* Number and time formatting. Replay times are shown as stored: the replay clock has no time zone, so nothing here
   converts to the viewer's zone. */

export const fmt = (value: number | null | undefined, digits = 1): string | null =>
  value === null || value === undefined || !Number.isFinite(value) ? null : value.toFixed(digits)

export const signed = (value: number | null | undefined, digits = 1): string | null => {
  const text = fmt(value, digits)
  return text === null ? null : value! > 0 ? `+${text}` : text
}

export const percent = (fraction: number | null | undefined, digits = 1): string | null => {
  const text = fmt(fraction === null || fraction === undefined ? null : fraction * 100, digits)
  return text === null ? null : `${text}%`
}

/** '2026-03-02T14:30:00.123' to '2026-03-02 14:30:00'. Any zone suffix is dropped: the replay clock has none. */
export function replayTime(iso: string | null | undefined): string | null {
  if (!iso) return null
  return iso.replace('T', ' ').replace(/\.\d+/, '').replace(/(Z|[+-]\d\d:\d\d)$/, '').slice(0, 19)
}

/** A stamp that is in UTC by its own record (a report's created time). */
export function utcStamp(iso: string | null | undefined): string | null {
  return iso ? `${iso.replace('T', ' ').slice(0, 19)} UTC` : null
}

export const hhmm = (iso: string): string => iso.slice(11, 16)

/** Milliseconds of a replay time, read as if it were UTC so that differences are exact. */
export const replayMs = (iso: string): number => Date.parse(/(Z|[+-]\d\d:\d\d)$/.test(iso) ? iso : `${iso}Z`)

/** Whole minutes from the first replay time to the second (positive when the second is later); null when either is missing. */
export function minutesBetween(from: string | null | undefined, to: string | null | undefined): number | null {
  return from && to ? Math.round((replayMs(to) - replayMs(from)) / 60_000) : null
}

export function addMinutes(iso: string, minutes: number): string {
  return new Date(replayMs(iso) + minutes * 60_000).toISOString().slice(0, 19)
}

export const shortHash = (hash: string | null | undefined, length = 12): string | null => (hash ? hash.slice(0, length) : null)

/** A hash as short text: the start of one hash, or a count when a run read several files. */
export function hashText(value: string | Record<string, string> | null | undefined, length = 12): string | null {
  if (!value) return null
  if (typeof value === 'string') return value.slice(0, length)
  const n = Object.keys(value).length
  return `${n} file${n === 1 ? '' : 's'}`
}

export const localClock = (date: Date): string => date.toLocaleTimeString([], { hour12: false })
