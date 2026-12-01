import { describe, expect, it } from 'vitest';

import { toQuery } from './adapter';
import { inferValue, parseRef } from './values';

describe('inferValue', () => {
  it('keeps text cells as text (leading zeros, IDs, dates typed into text)', () => {
    expect(inferValue('000777', { t: 's', raw: 'x' }, 'xlsx')).toEqual({ t: 's', raw: '000777' });
    expect(inferValue('123', { t: 's', raw: '1' }, 'xlsx')).toEqual({ t: 's', raw: '123' });
    expect(inferValue('2025-06-30', { t: 's', raw: 'x' }, 'xlsx')).toEqual({ t: 's', raw: '2025-06-30' });
  });

  it('types numbers, dates, booleans, formulas and clears', () => {
    expect(inferValue('1250.5', { t: 'n', raw: '1' }, 'xlsx')).toEqual({ t: 'n', raw: '1250.5' });
    expect(inferValue(' 42 ', undefined, 'xlsx')).toEqual({ t: 'n', raw: '42' });
    expect(inferValue('0771234567', undefined, 'xlsx')).toEqual({ t: 's', raw: '0771234567' });
    expect(inferValue('2025-06-30', { t: 'd', raw: '2024-01-01' }, 'xlsx')).toEqual({
      t: 'd',
      raw: '2025-06-30',
    });
    expect(inferValue('2025-06-30', { t: 'n', raw: '5' }, 'xlsx')).toEqual({ t: 's', raw: '2025-06-30' });
    expect(inferValue('false', { t: 'b', raw: '1' }, 'xlsx')).toEqual({ t: 'b', raw: '0' });
    expect(inferValue('=B2*2', { t: 'n', raw: '5' }, 'xlsx')).toEqual({ t: 'f', formula: 'B2*2' });
    expect(inferValue('', { t: 's', raw: 'x' }, 'xlsx')).toEqual({ t: 'z' });
  });

  it('a formula cell is typed by its cached result', () => {
    const cell = { t: 'f' as const, formula: 'A1', cached: { t: 'n' as const, raw: '3' } };
    expect(inferValue('7', cell, 'xlsx')).toEqual({ t: 'n', raw: '7' });
  });

  it('CSV values are always text', () => {
    expect(inferValue('42', { t: 's', raw: '1' }, 'csv')).toEqual({ t: 's', raw: '42' });
    expect(inferValue('=1+1', undefined, 'csv')).toEqual({ t: 's', raw: '=1+1' });
  });
});

describe('parseRef', () => {
  it('accepts A1 references in any case and with $', () => {
    expect(parseRef('b12')).toEqual({ row: 12, col: 2 });
    expect(parseRef('$AA$3')).toEqual({ row: 3, col: 27 });
    expect(parseRef('XFD1048576')).toEqual({ row: 1048576, col: 16384 });
  });
  it('rejects invalid references', () => {
    for (const bad of ['', 'A0', '12', 'XFE1', 'A1048577', 'A1:B2', 'أ1']) expect(parseRef(bad)).toBeNull();
  });
});

describe('toQuery (grid state → server view spec)', () => {
  it('maps sort and single-condition text filters; ignores unknown types and columns', () => {
    const q = toQuery({
      sortModel: [
        { colId: 'c5', sort: 'desc' },
        { colId: '__row', sort: 'asc' },
      ],
      filterModel: {
        c4: { filterType: 'text', type: 'equals', filter: 'الحاسوب' },
        c2: { filterType: 'text', type: 'blank' },
        c3: { filterType: 'text', type: 'inRange', filter: 'x' },
        c1: { filterType: 'text', type: 'gte', filter: '10' },
      },
    });
    expect(q).toEqual({
      sort: [{ col: 5, desc: true }],
      filters: [
        { col: 1, op: 'gte', value: '10' },
        { col: 2, op: 'blank', value: '' },
        { col: 4, op: 'equals', value: 'الحاسوب' },
      ],
    });
  });
});
