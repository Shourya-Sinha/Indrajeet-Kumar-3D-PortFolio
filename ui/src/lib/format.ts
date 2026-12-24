export const clock = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
export const clockSeconds = (ts: number) => new Date(ts * 1000).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' });

export function when(ts: number | null | undefined): string {
  if (!ts) return 'never';
  const date = new Date(ts * 1000);
  const days = Math.round((new Date(date).setHours(0, 0, 0, 0) - new Date().setHours(0, 0, 0, 0)) / 86_400_000);
  if (days === 0) return clock(ts);
  if (days === 1) return `tomorrow ${clock(ts)}`;
  if (days === -1) return `yesterday ${clock(ts)}`;
  if (days > 1 && days < 7) return `${date.toLocaleDateString([], { weekday: 'long' })} ${clock(ts)}`;
  return date.toLocaleDateString([], { day: 'numeric', month: 'short', ...(date.getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }) });
}

export function took(ms: number | null | undefined): string {
  if (ms === null || ms === undefined) return '';
  if (ms < 1000) return `${Math.round(ms)} ms`;
  if (ms < 60_000) return `${(ms / 1000).toFixed(ms < 10_000 ? 1 : 0)} s`;
  return `${Math.floor(ms / 60_000)} min ${Math.round((ms % 60_000) / 1000)} s`;
}

export function bytes(n: number | null | undefined): string {
  if (!n) return '0 B';
  const units = ['B', 'KB', 'MB', 'GB', 'TB'];
  const step = Math.min(units.length - 1, Math.floor(Math.log(n) / Math.log(1000)));
  const value = n / 1000 ** step;
  return `${value >= 100 || step === 0 ? Math.round(value) : value.toFixed(1)} ${units[step]}`;
}

/** Working memory, counted like Windows' Task Manager and the answers of JARVIS: 1 GB = 1024 MB. */
export const memory = (mb: number | null | undefined) => (!mb ? '0 MB' : mb < 1000 ? `${Math.round(mb)} MB` : `${(mb / 1024).toFixed(1)} GB`);

export const count = (n: number, one: string, many = `${one}s`) => `${n.toLocaleString()} ${n === 1 ? one : many}`;
export const cap = (text: string) => text.charAt(0).toUpperCase() + text.slice(1);
export const words = (id: string) => (id.charAt(0).toUpperCase() + id.slice(1)).replace(/[_-]/g, ' ');
export const clip = (text: string, length: number) => (text.length > length ? `${text.slice(0, length - 1)}…` : text);
