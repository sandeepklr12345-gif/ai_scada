const paired = new Set(['gt_export_mw', 'gt_loss_margin_mw', 'gt_loss_residual_mw'])

export function meterIssue(tag: string, row: Record<string, number | null>) {
  if (!paired.has(tag)) return null
  const age = row.gt_export_age_s
  if (age == null || !Number.isFinite(age) || age < 0) return 'Meter age unknown'
  return age === 0 ? null : 'Export meter stale'
}

export const isStale = (tag: string, row: Record<string, number | null>) => meterIssue(tag, row) !== null

export function seriesTags(tags: string[]) {
  return [...new Set(tags.some(tag => paired.has(tag)) ? [...tags, 'gt_export_age_s'] : tags)].join(',')
}
