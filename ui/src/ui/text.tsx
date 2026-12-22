// Text from models, files and websites. It is always built from plain text, never inserted as HTML.
import { Fragment, useMemo, type ReactNode } from 'react';
import type { Source } from '../lib/live';

const INLINE = /(`[^`\n]+`)|(\*\*[^*\n]+\*\*)|(\*[^*\s][^*\n]*\*)|\[([^\]\n]+)\]\((https?:\/\/[^\s)]+)\)|(https?:\/\/[^\s<>()]+[^\s<>().,;:!?'"])|\[(\d{1,2})\]/g;

function inline(text: string, sources: Source[]): ReactNode[] {
  const out: ReactNode[] = [];
  let at = 0;
  for (const m of text.matchAll(INLINE)) {
    if (m.index > at) out.push(text.slice(at, m.index));
    const key = m.index;
    if (m[1]) out.push(<code key={key}>{m[1].slice(1, -1)}</code>);
    else if (m[2]) out.push(<strong key={key}>{inline(m[2].slice(2, -2), sources)}</strong>);
    else if (m[3]) out.push(<em key={key}>{m[3].slice(1, -1)}</em>);
    else if (m[4]) out.push(<Out key={key} href={m[5]}>{m[4]}</Out>);
    else if (m[6]) out.push(<Out key={key} href={m[6]}>{m[6].replace(/^https?:\/\/(www\.)?/, '')}</Out>);
    else {
      const source = sources.find((s) => s.n === Number(m[7]));
      out.push(source ? <a key={key} className="cite" href={source.url} target="_blank" rel="noreferrer noopener" title={source.title}>[{m[7]}]</a> : `[${m[7]}]`);
    }
    at = m.index + m[0].length;
  }
  if (at < text.length) out.push(text.slice(at));
  return out;
}

export const Out = ({ href, children }: { href: string; children: ReactNode }) => (/^https?:\/\//.test(href) ? <a href={href} target="_blank" rel="noreferrer noopener">{children}</a> : <>{children}</>);

const cells = (line: string) => line.trim().replace(/^\||\|$/g, '').split('|').map((c) => c.trim());

function blocks(text: string, sources: Source[]): ReactNode[] {
  const lines = text.replace(/\r/g, '').split('\n');
  const out: ReactNode[] = [];
  let i = 0;
  const put = (node: ReactNode) => out.push(<Fragment key={out.length}>{node}</Fragment>);
  while (i < lines.length) {
    const line = lines[i];
    if (/^\s*```/.test(line)) {
      const body: string[] = [];
      for (i++; i < lines.length && !/^\s*```/.test(lines[i]); i++) body.push(lines[i]);
      i++;
      put(<pre><code>{body.join('\n')}</code></pre>);
    } else if (/^#{1,6}\s/.test(line)) {
      put(<h3>{inline(line.replace(/^#+\s*/, ''), sources)}</h3>);
      i++;
    } else if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:|-]+\|?\s*$/.test(lines[i + 1] ?? '')) {
      const head = cells(line), rows: string[][] = [];
      for (i += 2; i < lines.length && /^\s*\|/.test(lines[i]); i++) rows.push(cells(lines[i]));
      put(<div className="scrollx"><table><thead><tr>{head.map((c, n) => <th key={n}>{inline(c, sources)}</th>)}</tr></thead><tbody>{rows.map((r, n) => <tr key={n}>{r.map((c, k) => <td key={k}>{inline(c, sources)}</td>)}</tr>)}</tbody></table></div>);
    } else if (/^\s*(?:[-*•]|\d+[.)])\s+/.test(line)) {
      const ordered = /^\s*\d/.test(line), items: string[] = [];
      for (; i < lines.length && (/^\s*(?:[-*•]|\d+[.)])\s+/.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && items.length)); i++) {
        if (/^\s*(?:[-*•]|\d+[.)])\s+/.test(lines[i])) items.push(lines[i].replace(/^\s*(?:[-*•]|\d+[.)])\s+/, ''));
        else items[items.length - 1] += ` ${lines[i].trim()}`;
      }
      const list = items.map((item, n) => <li key={n}>{inline(item, sources)}</li>);
      put(ordered ? <ol>{list}</ol> : <ul>{list}</ul>);
    } else if (/^\s*>/.test(line)) {
      const body: string[] = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) body.push(lines[i].replace(/^\s*>\s?/, ''));
      put(<blockquote>{inline(body.join(' '), sources)}</blockquote>);
    } else if (/^\s*(?:-{3,}|\*{3,})\s*$/.test(line)) {
      put(<hr />);
      i++;
    } else if (!line.trim()) i++;
    else {
      const body: string[] = [];
      for (; i < lines.length && lines[i].trim() && !/^\s*(?:```|#{1,6}\s|>|[-*•]\s|\d+[.)]\s|\|.*\|\s*$)/.test(lines[i]); i++) body.push(lines[i]);
      if (!body.length) body.push(lines[i++]);
      put(<p>{body.map((b, n) => <Fragment key={n}>{n > 0 && <br />}{inline(b, sources)}</Fragment>)}</p>);
    }
  }
  return out;
}

export function Markdown({ text, sources = [] }: { text: string; sources?: Source[] }) {
  return <div className="md">{useMemo(() => blocks(text, sources), [text, sources])}</div>;
}

/** A unified diff with line numbers of the new file. */
export function Diff({ text, height = 460 }: { text: string; height?: number }) {
  const rows = useMemo(() => {
    let line = 0;
    return text.split('\n').filter((l) => !/^(?:diff --git|index |new file mode|deleted file mode|similarity |rename )/.test(l)).slice(0, 4000).map((raw, key) => {
      if (raw.startsWith('+++')) return { key, kind: 'file', n: '', raw: raw.replace(/^\+\+\+ (?:b\/)?/, '') };
      if (raw.startsWith('---')) return null;
      const hunk = /^@@ -\d+(?:,\d+)? \+(\d+)/.exec(raw);
      if (hunk) {
        line = Number(hunk[1]);
        return { key, kind: 'hunk', n: '', raw };
      }
      if (raw.startsWith('-')) return { key, kind: 'del', n: '', raw };
      return { key, kind: raw.startsWith('+') ? 'add' : '', n: String(line++), raw };
    }).filter((r) => r !== null);
  }, [text]);
  if (!text.trim()) return <p className="soft">No differences.</p>;
  return <div className="code" style={{ maxHeight: height }}><table><tbody>{rows.map((r) => <tr key={r.key} className={r.kind}><td>{r.n}</td><td>{r.raw || ' '}</td></tr>)}</tbody></table></div>;
}

export function Code({ text, mark, height = 560 }: { text: string; mark?: number; height?: number }) {
  const lines = useMemo(() => text.split('\n').slice(0, 6000), [text]);
  return <div className="code" style={{ maxHeight: height }}><table><tbody>{lines.map((line, i) => <tr key={i} className={mark === i + 1 ? 'mark' : ''} ref={mark === i + 1 ? (node) => node?.scrollIntoView({ block: 'center' }) : undefined}><td>{i + 1}</td><td>{line || ' '}</td></tr>)}</tbody></table></div>;
}
