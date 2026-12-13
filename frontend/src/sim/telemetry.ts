const paired = new Set(['gt_export_mw', 'gt_loss_margin_mw', 'gt_loss_residual_mw'])

export function isStale(tag: string, row: Record<string, number | null>) {
  return paired.has(tag) && (row.gt_export_age_s ?? 0) > 0
}

export function seriesTags(tags: string[]) {
  return [...new Set(tags.some(tag => paired.has(tag)) ? [...tags, 'gt_export_age_s'] : tags)].join(',')
}
