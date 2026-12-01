import type { CleaningRuleWrite, ValidationRuleWrite } from '@/api/client';

export type ValidationRuleType = ValidationRuleWrite['ruleType'];
export type CleaningRuleType = CleaningRuleWrite['ruleType'];

/** One editable rule parameter. Labels are `quality.param.<key>`; select options `quality.option.<value>`. */
export type ParamSpec =
  | { key: string; kind: 'int' | 'number' | 'text' | 'date' | 'list'; defaultValue?: unknown }
  | { key: string; kind: 'bool'; defaultValue: boolean }
  | { key: string; kind: 'select'; options: readonly string[]; defaultValue: string };

const ORDER = ['DMY', 'MDY', 'YMD'] as const;
const CONDITIONS = [
  'equals',
  'notEqual',
  'contains',
  'notContains',
  'startsWith',
  'endsWith',
  'gt',
  'gte',
  'lt',
  'lte',
  'blank',
  'notBlank',
] as const;
const COMPARE = ['eq', 'ne', 'lt', 'lte', 'gt', 'gte', 'requiredIf', 'emptyIf'] as const;

// Mirrors backend/app/domain/rules/validation.py check_params (the server validates again).
export const VALIDATION_PARAMS: Record<ValidationRuleType, readonly ParamSpec[]> = {
  required: [],
  empty_cell: [],
  text_length: [
    { key: 'min', kind: 'int' },
    { key: 'max', kind: 'int' },
  ],
  word_count: [
    { key: 'min', kind: 'int' },
    { key: 'max', kind: 'int' },
  ],
  name_completeness: [
    { key: 'minParts', kind: 'int', defaultValue: 4 },
    { key: 'maxParts', kind: 'int' },
    { key: 'allowDigits', kind: 'bool', defaultValue: false },
  ],
  numeric_range: [
    { key: 'min', kind: 'number' },
    { key: 'max', kind: 'number' },
    { key: 'integer', kind: 'bool', defaultValue: false },
  ],
  date_valid: [
    { key: 'min', kind: 'date' },
    { key: 'max', kind: 'date' },
    { key: 'textOrder', kind: 'select', options: ORDER, defaultValue: 'DMY' },
  ],
  email: [],
  phone: [
    { key: 'minDigits', kind: 'int', defaultValue: 7 },
    { key: 'maxDigits', kind: 'int', defaultValue: 15 },
    { key: 'allowPlus', kind: 'bool', defaultValue: true },
  ],
  unique: [
    { key: 'caseSensitive', kind: 'bool', defaultValue: false },
    { key: 'normalizeArabic', kind: 'bool', defaultValue: true },
  ],
  allowed_values: [
    { key: 'values', kind: 'list' },
    { key: 'caseSensitive', kind: 'bool', defaultValue: false },
  ],
  regex: [
    { key: 'pattern', kind: 'text' },
    { key: 'mustMatch', kind: 'bool', defaultValue: true },
  ],
  custom_column: [
    { key: 'condition', kind: 'select', options: CONDITIONS, defaultValue: 'equals' },
    { key: 'value', kind: 'text' },
  ],
  cross_field: [
    { key: 'op', kind: 'select', options: COMPARE, defaultValue: 'eq' },
    { key: 'otherCol', kind: 'int' },
  ],
  numeric_precision: [],
  invisible_chars: [{ key: 'includeNbsp', kind: 'bool', defaultValue: true }],
};

export const VALIDATION_TYPES = Object.keys(VALIDATION_PARAMS) as ValidationRuleType[];

// Mirrors backend/app/domain/rules/cleaning.py check_params.
export const CLEANING_PARAMS: Record<CleaningRuleType, readonly ParamSpec[]> = {
  trim: [],
  collapse_spaces: [],
  nbsp: [],
  invisible_chars: [{ key: 'includeJoiners', kind: 'bool', defaultValue: false }],
  bidi_marks: [],
  tatweel: [],
  presentation_forms: [],
  alef_normalize: [],
  alef_maqsura: [],
  taa_marbuta: [],
  hamza_carriers: [],
  diacritics: [],
  arabic_digits: [],
  persian_letters: [],
  numeric_text: [
    { key: 'allowThousands', kind: 'bool', defaultValue: false },
    { key: 'skipIdentifierColumns', kind: 'bool', defaultValue: true },
  ],
  date_format: [
    { key: 'inputOrder', kind: 'select', options: ORDER, defaultValue: 'DMY' },
    { key: 'output', kind: 'select', options: ['iso_text', 'date'], defaultValue: 'iso_text' },
  ],
  custom_regex_replace: [
    { key: 'pattern', kind: 'text' },
    { key: 'replacement', kind: 'text' },
  ],
};

/** Safe space rules first, then the Arabic letter rules that change spelling (off by default, ADR-019). */
export const CLEANING_GROUPS: readonly { id: string; types: readonly CleaningRuleType[] }[] = [
  { id: 'spaces', types: ['trim', 'collapse_spaces', 'nbsp', 'invisible_chars', 'bidi_marks'] },
  { id: 'arabicSafe', types: ['tatweel', 'presentation_forms', 'diacritics'] },
  {
    id: 'arabicSpelling',
    types: ['alef_normalize', 'alef_maqsura', 'taa_marbuta', 'hamza_carriers', 'persian_letters'],
  },
  { id: 'numbers', types: ['arabic_digits', 'numeric_text', 'date_format'] },
  { id: 'custom', types: ['custom_regex_replace'] },
];

/** Rules that change how a word is spelled: the UI asks for an explicit confirmation to enable them. */
export const SPELLING_RULES: ReadonlySet<CleaningRuleType> = new Set([
  'alef_normalize',
  'alef_maqsura',
  'taa_marbuta',
  'hamza_carriers',
  'persian_letters',
]);

export function defaultsOf(specs: readonly ParamSpec[]): Record<string, unknown> {
  const out: Record<string, unknown> = {};
  for (const s of specs) if (s.defaultValue !== undefined) out[s.key] = s.defaultValue;
  return out;
}

/** Text from an input box to the JSON value the server expects ('' clears the parameter). */
export function parseParam(spec: ParamSpec, text: string): unknown {
  const v = text.trim();
  if (spec.kind === 'int' || spec.kind === 'number') {
    if (v === '') return undefined;
    const n = Number(v);
    return Number.isFinite(n) ? (spec.kind === 'int' ? Math.trunc(n) : n) : v;
  }
  if (spec.kind === 'list') {
    const items = text
      .split(/[\n,،]/)
      .map((s) => s.trim())
      .filter(Boolean);
    return items.length ? items : undefined;
  }
  return v === '' ? undefined : text;
}

export function paramText(value: unknown): string {
  if (value === undefined || value === null) return '';
  if (Array.isArray(value)) return value.join('، ');
  if (typeof value === 'string') return value;
  if (typeof value === 'number' || typeof value === 'boolean') return String(value);
  return JSON.stringify(value);
}

/** Drops undefined entries so the JSON body only carries parameters the user set. */
export function compact(params: Record<string, unknown>): Record<string, unknown> {
  return Object.fromEntries(Object.entries(params).filter(([, v]) => v !== undefined));
}
