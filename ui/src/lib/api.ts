// Requests to JARVIS. The token of this paired browser goes into a header, never into an address.

const KEY = 'jarvis.token';
let token = localStorage.getItem(KEY) ?? '';
let onLost: () => void = () => undefined;

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message);
  }
}

export const session = {
  get token() {
    return token;
  },
  set(value: string) {
    token = value;
    if (value) localStorage.setItem(KEY, value);
    else localStorage.removeItem(KEY);
  },
  whenLost(call: () => void) {
    onLost = call;
  },
};

type Options = { method?: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE'; body?: unknown; signal?: AbortSignal };

async function send(path: string, { method, body, signal }: Options = {}): Promise<Response> {
  const form = body instanceof FormData;
  let answer: Response;
  try {
    answer = await fetch(`/api${path}`, {
      method: method ?? (body === undefined ? 'GET' : 'POST'),
      headers: { ...(token ? { Authorization: `Bearer ${token}` } : {}), ...(body !== undefined && !form ? { 'Content-Type': 'application/json' } : {}) },
      body: body === undefined ? undefined : form ? body : JSON.stringify(body),
      signal,
    });
  } catch (problem) {
    if (problem instanceof DOMException && problem.name === 'AbortError') throw problem;
    throw new ApiError('JARVIS does not answer. Is it still running?', 0);
  }
  if (!answer.ok) {
    const text = await answer.json().then((d) => String(d.error ?? ''), () => '');
    if (answer.status === 401 && token) {
      session.set('');
      onLost();
    }
    throw new ApiError(text || `JARVIS answered with status ${answer.status}.`, answer.status);
  }
  return answer;
}

export async function api<T = Record<string, unknown>>(path: string, options?: Options): Promise<T> {
  return (await send(path, options)).json() as Promise<T>;
}

export type ToolAnswer = { call_id: string; done: boolean; ok: boolean; summary: string; content: string; data: Record<string, any>; images: string[] };

/** Press a control: the same tool, permission check and record as when JARVIS does it. */
export const tool = (id: string, args: Record<string, unknown> = {}, wait_s = 20) => api<ToolAnswer>(`/tools/${id}`, { body: { args, wait_s } });

/** The same for a control that has no place of its own for a failure: it becomes an error, which the button shows. */
export async function must(id: string, args: Record<string, unknown> = {}, wait_s = 20): Promise<ToolAnswer> {
  const answer = await tool(id, args, wait_s);
  if (answer.done && !answer.ok) throw new ApiError(answer.summary, 200);
  return answer;
}

export async function download(path: string, fallback: string): Promise<void> {
  const answer = await send(path);
  const name = /filename="([^"]+)"/.exec(answer.headers.get('content-disposition') ?? '')?.[1] ?? fallback;
  const url = URL.createObjectURL(await answer.blob());
  const link = document.createElement('a');
  link.href = url;
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

export async function picture(path: string): Promise<string> {
  return URL.createObjectURL(await (await send(path)).blob());
}
