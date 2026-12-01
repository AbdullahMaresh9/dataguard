import type { TFunction } from 'i18next';

import type { CellValueDtoInput, CellValueDtoOutput, ViewRowDto } from '@/api/client';
import { cellText, columnLetter } from '@/features/inspector/cellText';

export type FileFormat = 'xlsx' | 'xlsm' | 'xls' | 'csv';

const NUMBER = /^[+-]?(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?$/;
const ISO_DATE = /^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$/;

/** Text the user typed → the typed value sent to the server.
 *
 *  Conservative on purpose (data must not change type behind the user's back):
 *  - CSV cells are always text (the format has no types).
 *  - An existing text cell stays text, so IDs and phone numbers keep their leading zeros.
 *  - Numbers with a leading zero ("0771…") stay text.
 *  - `=` starts a formula; a date is recognised only in ISO form (2025-06-30) and only where the
 *    cell already holds a date or is empty, so 2025-06-30 typed into a text cell stays text.
 *  - TRUE/FALSE become booleans only where the cell is already boolean. */
export function inferValue(
  text: string,
  current: CellValueDtoOutput | undefined,
  format: FileFormat,
): CellValueDtoInput {
  if (text === '') return { t: 'z' };
  if (format === 'csv') return { t: 's', raw: text };
  const was = current?.t === 'f' ? (current.cached?.t ?? 'z') : (current?.t ?? 'z');
  if (text.startsWith('=') && text.length > 1) return { t: 'f', formula: text.slice(1) };
  if (was === 's') return { t: 's', raw: text };
  if (was === 'b') {
    const up = text.trim().toUpperCase();
    if (up === 'TRUE' || up === '1') return { t: 'b', raw: '1' };
    if (up === 'FALSE' || up === '0') return { t: 'b', raw: '0' };
  }
  if ((was === 'd' || was === 'z') && ISO_DATE.test(text.trim())) return { t: 'd', raw: text.trim() };
  const trimmed = text.trim();
  if (NUMBER.test(trimmed) && !/^[+-]?0\d/.test(trimmed)) return { t: 'n', raw: trimmed };
  return { t: 's', raw: text };
}

export interface EditorRow {
  key: string;
  rowNo: number;
  data: ViewRowDto;
}

export interface DisplayMode {
  formulas: boolean;
  original: boolean;
}

export function valueAt(row: EditorRow, col: number, mode: DisplayMode): CellValueDtoOutput | undefined {
  if (mode.original && row.data.edited?.includes(col)) {
    const orig = row.data.originals?.find((o) => o.col === col);
    if (orig) return orig.value;
  }
  return row.data.cells[col - 1];
}

export function displayText(cell: CellValueDtoOutput | undefined, mode: DisplayMode, t: TFunction): string {
  if (!cell) return '';
  if (cell.t === 'f' && mode.formulas) return `=${cell.formula ?? ''}`;
  return cellText(cell, t);
}

/** Text placed in the editor when editing starts (formulas are edited as formulas). */
export function editText(cell: CellValueDtoOutput | undefined, t: TFunction): string {
  if (!cell) return '';
  if (cell.t === 'f') return `=${cell.formula ?? ''}`;
  return cellText(cell, t);
}

export function cellRef(rowNo: number, col: number): string {
  return `${columnLetter(col)}${String(rowNo)}`;
}

/** Accepts A1-style references ("b12", "$C$7"); null when invalid. */
export function parseRef(text: string): { row: number; col: number } | null {
  const m = /^\$?([A-Za-z]{1,3})\$?(\d{1,7})$/.exec(text.trim());
  if (!m?.[1] || !m[2]) return null;
  let col = 0;
  for (const ch of m[1].toUpperCase()) col = col * 26 + (ch.charCodeAt(0) - 64);
  const row = Number(m[2]);
  if (col < 1 || col > 16384 || row < 1 || row > 1048576) return null;
  return { row, col };
}
