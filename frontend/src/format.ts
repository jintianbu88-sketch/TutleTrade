const number = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 2, minimumFractionDigits: 2 })
const integer = new Intl.NumberFormat('zh-CN', { maximumFractionDigits: 0 })
const chinaTime = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', dateStyle: 'medium', timeStyle: 'short',
})

export function fixed(value: string | number | null | undefined) {
  return value == null || value === '' ? '—' : number.format(Number(value))
}
export function money(value: string | number | null | undefined) {
  return value == null || value === '' ? '—' : '¥' + fixed(value)
}
export function shares(value: number | null | undefined) {
  return value == null ? '—' : integer.format(value)
}
export function pct(value: string | number | null | undefined, signed = false) {
  if (value == null || value === '') return '—'
  const n = Number(value) * 100
  return (signed && n > 0 ? '+' : '') + number.format(n) + '%'
}
export function time(value?: string | null) {
  return value ? chinaTime.format(new Date(value)) : '—'
}
export function marketTone(value?: string | null) {
  return Number(value) > 0 ? 'rise' : Number(value) < 0 ? 'fall' : 'neutral'
}
