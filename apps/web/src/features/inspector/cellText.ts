import type { TFunction } from 'i18next';

import type { CellValueDtoOutput } from '@/api/client';

/** Display text of a cell value. Values are shown exactly as stored: no rounding, no locale
 *  reformatting of numbers or dates (the source of truth is the workbook, ADR-036). */
export function cellText(cell: CellValueDtoOutput | null | undefined, t: TFunction): string {
  if (!cell) return '';
  switch (cell.t) {
    case 'z':
      return '';
    case 'b':
      return cell.raw === '1' ? t('inspector.cell.true') : t('inspector.cell.false');
    case 'f':
      return cell.cached ? cellText(cell.cached, t) : `=${cell.formula ?? ''}`;
    default:
      return cell.raw ?? '';
  }
}

/** Numbers, dates and formulas read left-to-right even in the Arabic UI. */
export function isLtrValue(cell: CellValueDtoOutput | null | undefined): boolean {
  return cell !== null && cell !== undefined && ['n', 'd', 'e', 'f', 'b'].includes(cell.t);
}

export function columnLetter(col: number): string {
  let n = col;
  let out = '';
  while (n > 0) {
    const rem = (n - 1) % 26;
    out = String.fromCharCode(65 + rem) + out;
    n = Math.floor((n - 1) / 26);
  }
  return out;
}
