import { AlertTriangle, CheckCircle2, Info, LoaderCircle, X } from 'lucide-react';
import { useEffect, useId, useRef, useState, type ButtonHTMLAttributes, type ReactNode } from 'react';
import { failed, toast } from '../lib/live';

type Tone = 'good' | 'warn' | 'bad' | 'live' | '';

export function Button({ tone = '', small, icon, className = '', children, ...rest }: { tone?: 'main' | 'stop' | 'bare' | ''; small?: boolean; icon?: boolean } & ButtonHTMLAttributes<HTMLButtonElement>) {
  return <button type="button" {...rest} className={`btn ${tone} ${small ? 'little' : ''} ${icon ? 'icon' : ''} ${className}`}>{children}</button>;
}

/** A button for work that takes a moment. It shows that, prevents a second press, and reports what went wrong. */
export function Act({ run, done, children, ...rest }: { run: () => Promise<unknown>; done?: string } & Parameters<typeof Button>[0]) {
  const [busy, setBusy] = useState(false);
  const alive = useRef(true);
  useEffect(() => () => void (alive.current = false), []);
  const press = async () => {
    setBusy(true);
    try {
      await run();
      if (done) toast(done, 'good');
    } catch (problem) {
      failed(problem);
    } finally {
      if (alive.current) setBusy(false);
    }
  };
  return <Button {...rest} disabled={busy || rest.disabled} aria-busy={busy} onClick={press}>{busy ? <LoaderCircle size={15} className="spin" aria-hidden /> : null}{children}</Button>;
}

export function Panel({ title, actions, children, className = '', flush, scroll }: { title?: ReactNode; actions?: ReactNode; children: ReactNode; className?: string; flush?: boolean; scroll?: boolean }) {
  return (
    <section className={`panel ${scroll ? 'scroll' : ''} ${className}`}>
      {title !== undefined && <header><h2 className="cut">{title}</h2>{actions}</header>}
      <div className={`body ${flush ? 'flush' : ''}`}>{children}</div>
    </section>
  );
}

export const Head = ({ title, text, children }: { title: string; text?: ReactNode; children?: ReactNode }) => (
  <div className="head"><div className="grow"><h1>{title}</h1>{text && <p>{text}</p>}</div>{children && <div className="row wrap">{children}</div>}</div>
);

export const Tag = ({ tone = '', children, title }: { tone?: Tone; children: ReactNode; title?: string }) => <span className={`tag ${tone}`} title={title}>{children}</span>;
export const Dot = ({ tone = '' }: { tone?: Tone }) => <i className={`dot ${tone}`} aria-hidden />;

const LEVELS = ['', 'Read only', 'Normal', 'Elevated', 'Critical'];
export const Level = ({ level }: { level: number }) => (level ? <span className={`level l${level}`} role="img" aria-label={`Level ${level}, ${LEVELS[level]}`} title={`Level ${level}: ${LEVELS[level]}`}><i /><i /><i /><i /></span> : null);

export const Empty = ({ children, action }: { children: ReactNode; action?: ReactNode }) => <div className="empty"><p>{children}</p>{action}</div>;
export function Note({ tone = '', children }: { tone?: Tone; children: ReactNode }) {
  const Icon = tone === 'good' ? CheckCircle2 : tone === 'warn' || tone === 'bad' ? AlertTriangle : Info;
  return <div className={`note ${tone}`} role={tone === 'bad' ? 'alert' : undefined}><Icon size={16} aria-hidden /><div className="grow break">{children}</div></div>;
}
export const Meter = ({ value, tone = '' }: { value: number; tone?: Tone }) => <div className={`meter ${tone}`}><i style={{ width: `${Math.max(0, Math.min(100, value))}%` }} /></div>;

export function Field({ label, hint, children }: { label: ReactNode; hint?: ReactNode; children: ReactNode }) {
  return <label className="field"><span>{label}</span>{children}{hint && <small>{hint}</small>}</label>;
}
export const Check = ({ checked, onChange, children, hint, disabled }: { checked: boolean; onChange: (on: boolean) => void; children: ReactNode; hint?: ReactNode; disabled?: boolean }) => (
  <label className="check"><input type="checkbox" checked={checked} disabled={disabled} onChange={(e) => onChange(e.target.checked)} /><span>{children}{hint && <small>{hint}</small>}</span></label>
);
export function Choice<T extends string>({ value, options, onChange, label }: { value: T; options: readonly (readonly [T, string])[]; onChange: (v: T) => void; label: string }) {
  return <div className="pick" role="group" aria-label={label}>{options.map(([id, name]) => <button key={id} type="button" aria-pressed={value === id} onClick={() => onChange(id)}>{name}</button>)}</div>;
}
export function Tabs<T extends string>({ value, options, onChange }: { value: T; options: readonly (readonly [T, ReactNode])[]; onChange: (v: T) => void }) {
  return <div className="tabs" role="tablist">{options.map(([id, name]) => <button key={id} type="button" role="tab" aria-selected={value === id} onClick={() => onChange(id)}>{name}</button>)}</div>;
}

/** A number or text that is saved when the field is left, not on every key. */
export function Edited({ value, onSave, type = 'text', ...rest }: { value: string | number | null | undefined; onSave: (v: string) => void; type?: string; placeholder?: string; min?: number; max?: number; step?: number; 'aria-label'?: string; disabled?: boolean }) {
  const [text, setText] = useState(String(value ?? ''));
  useEffect(() => setText(String(value ?? '')), [value]);
  const save = () => text !== String(value ?? '') && onSave(text);
  return <input {...rest} type={type} value={text} onChange={(e) => setText(e.target.value)} onBlur={save} onKeyDown={(e) => e.key === 'Enter' && e.currentTarget.blur()} />;
}

export function Modal({ title, onClose, children, footer, broad }: { title: string; onClose: () => void; children: ReactNode; footer?: ReactNode; broad?: boolean }) {
  const ref = useRef<HTMLDialogElement>(null);
  const id = useId();
  useEffect(() => {
    const node = ref.current;
    node?.showModal();
    // The first field, not the close button, is where the owner wants to be.
    node?.querySelector<HTMLElement>(':scope > div :is(input:not([type=file]), textarea, select)')?.focus();
    return () => node?.close();
  }, []);
  return (
    <dialog ref={ref} className={broad ? 'broad' : ''} aria-labelledby={id} onCancel={(e) => (e.preventDefault(), onClose())} onMouseDown={(e) => e.target === ref.current && onClose()}>
      <header><h2 id={id}>{title}</h2><Button tone="bare" icon aria-label="Close" onClick={onClose}><X size={18} /></Button></header>
      <div>{children}</div>
      {footer && <footer>{footer}</footer>}
    </dialog>
  );
}

/** For steps that cannot be taken back. The button names what will happen. */
export function Confirm({ title, text, action, onClose, run }: { title: string; text: ReactNode; action: string; onClose: () => void; run: () => Promise<unknown> }) {
  return <Modal title={title} onClose={onClose} footer={<><Button onClick={onClose}>Keep it</Button><Act tone="stop" run={async () => { await run(); onClose(); }}>{action}</Act></>}><p className="soft">{text}</p></Modal>;
}

export function Spark({ values, max = 100, height = 36, tone = 'var(--live)' }: { values: number[]; max?: number; height?: number; tone?: string }) {
  if (values.length < 2) return <svg width="100%" height={height} aria-hidden />;
  const top = Math.max(max, ...values, 1);
  const points = values.map((v, i) => `${((i / (values.length - 1)) * 100).toFixed(2)},${(height - 2 - (v / top) * (height - 4)).toFixed(1)}`).join(' ');
  return <svg width="100%" height={height} viewBox={`0 0 100 ${height}`} preserveAspectRatio="none" aria-hidden><polygon points={`0,${height} ${points} 100,${height}`} fill={tone} opacity=".12" /><polyline points={points} fill="none" stroke={tone} strokeWidth="1.5" vectorEffect="non-scaling-stroke" /></svg>;
}

export const Loading = ({ error, retry }: { error?: string; retry?: () => void }) => (error ? <Empty action={retry && <Button onClick={retry}>Try again</Button>}>{error}</Empty> : <Empty>Loading…</Empty>);
export const severityTone = (s: string): Tone => (s === 'critical' || s === 'high' ? 'bad' : s === 'medium' ? 'warn' : '');
export const statusTone = (s: string): Tone => (['ok', 'done', 'passed', 'applied', 'approved'].includes(s) ? 'good' : ['failed', 'timeout', 'error', 'denied', 'blocked', 'expired'].includes(s) ? 'bad' : ['running', 'queued'].includes(s) ? 'live' : ['waiting', 'approval', 'pending', 'missed', 'warning', 'partial', 'missing', 'proposed'].includes(s) ? 'warn' : '');
