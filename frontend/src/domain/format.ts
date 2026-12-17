const SYMBOL: Record<string, { symbol: string; digits: number }> = {
  EUR: { symbol: '€', digits: 2 },
  USD: { symbol: '$', digits: 2 },
  GBP: { symbol: '£', digits: 2 },
  JPY: { symbol: '¥', digits: 0 },
};
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function money(minor: number, currency: string): string {
  const known = SYMBOL[currency];
  const digits = known?.digits ?? 2;
  const value = (minor / 10 ** digits).toLocaleString('en-US', {
    minimumFractionDigits: digits,
    maximumFractionDigits: digits,
  });
  return known ? `${known.symbol}${value}` : `${value} ${currency}`;
}

/** Amounts are added within one currency only. */
export function totalsByCurrency(items: { currency: string; minor: number }[]): { currency: string; minor: number }[] {
  const totals = new Map<string, number>();
  for (const item of items) totals.set(item.currency, (totals.get(item.currency) ?? 0) + item.minor);
  return [...totals].map(([currency, minor]) => ({ currency, minor })).sort((a, b) => b.minor - a.minor);
}

const pad = (n: number) => String(n).padStart(2, '0');
export function day(iso: string, year = false): string {
  const t = new Date(iso);
  return `${t.getUTCDate()} ${MONTHS[t.getUTCMonth()]}${year ? ` ${t.getUTCFullYear()}` : ''}`;
}
export const clock = (iso: string): string => {
  const t = new Date(iso);
  return `${pad(t.getUTCHours())}:${pad(t.getUTCMinutes())}`;
};
export const stamp = (iso: string, year = false): string => `${day(iso, year)}, ${clock(iso)}`;

/** Seconds from the case snapshot to the deadline; null if the case has no deadline. */
export function secondsLeft(snapshot: string, due: string | null): number | null {
  return due === null ? null : (Date.parse(due) - Date.parse(snapshot)) / 1000;
}
export function timeLeft(snapshot: string, due: string | null): string {
  const seconds = secondsLeft(snapshot, due);
  if (seconds === null) return 'Unknown';
  if (seconds <= 0) return 'Expired';
  return `${Math.floor(seconds / 86400)} d ${Math.floor((seconds % 86400) / 3600)} h`;
}
export const duration = (ms: number): string => (ms < 1000 ? `${ms} ms` : `${(ms / 1000).toFixed(1)} s`);
export const count = (n: number): string => n.toLocaleString('en-US');
export const plural = (n: number, one: string, many = `${one}s`): string => `${n} ${n === 1 ? one : many}`;
