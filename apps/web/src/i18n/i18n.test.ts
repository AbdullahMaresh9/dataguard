import { describe, expect, it } from 'vitest';

import i18n, { directionOf } from '@/i18n';

import ar from './locales/ar.json';
import en from './locales/en.json';

function keys(obj: object, prefix = ''): string[] {
  return Object.entries(obj).flatMap(([k, v]) =>
    typeof v === 'object' && v !== null ? keys(v as object, `${prefix}${k}.`) : [`${prefix}${k}`],
  );
}

describe('i18n', () => {
  it('defaults to Arabic with RTL document direction', async () => {
    await i18n.changeLanguage('ar');
    expect(document.documentElement.lang).toBe('ar');
    expect(document.documentElement.dir).toBe('rtl');
  });

  it('switches the document to LTR for English', async () => {
    await i18n.changeLanguage('en');
    expect(document.documentElement.dir).toBe('ltr');
    expect(directionOf('ar')).toBe('rtl');
    await i18n.changeLanguage('ar');
  });

  it('Arabic and English catalogs have identical keys', () => {
    expect(keys(en).sort()).toEqual(keys(ar).sort());
  });
});
