export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message)
  }
}
export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch('/api' + path, {
    ...options,
    headers: { 'Content-Type': 'application/json', 'X-Pivot': 'app', ...options.headers },
  })
  const body = await res.json().catch(() => ({ detail: 'Service unavailable' }))
  if (!res.ok) {
    if (res.status === 401 && !path.startsWith('/auth')) window.dispatchEvent(new Event('signed-out'))
    throw new ApiError(
      typeof body.detail === 'string' ? body.detail : 'Please check your inputs',
      res.status,
    )
  }
  return body
}
export function post<T>(path: string, body: unknown = {}) {
  return api<T>(path, { method: 'POST', body: JSON.stringify(body) })
}
