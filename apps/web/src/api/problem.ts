/** RFC 9457 problem returned by the backend (API_CONTRACTS §2). Texts come from i18n via messageKey. */
export interface Problem {
  status: number;
  code: string;
  messageKey: string;
  params?: Record<string, unknown>;
  traceId?: string;
}

export function isProblem(value: unknown): value is Problem {
  return (
    typeof value === 'object' &&
    value !== null &&
    typeof (value as Problem).code === 'string' &&
    typeof (value as Problem).messageKey === 'string'
  );
}
