export function stateLabel(code: string) {
  return code.charAt(0).toUpperCase() + code.slice(1).replaceAll('_', ' ').toLowerCase()
}
