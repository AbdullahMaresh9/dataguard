import { useMemo } from 'react';
import { useTranslation } from 'react-i18next';

/** AG Grid built-in texts (filter menu, overlays) translated through i18n. */
const KEYS = [
  'loadingOoo',
  'noRowsToShow',
  'filterOoo',
  'contains',
  'notContains',
  'equals',
  'notEqual',
  'startsWith',
  'endsWith',
  'blank',
  'notBlank',
  'gt',
  'gte',
  'lt',
  'lte',
  'applyFilter',
  'resetFilter',
  'clearFilter',
  'cancelFilter',
  'ariaFilterInput',
  'ariaFilteringOperator',
  'ariaFilterValue',
  'ariaFilterList',
  'ariaColumn',
  'ariaRowSelect',
  'ariaSearch',
  'ariaSortableColumn',
  'ariaMenuColumn',
  'ariaFilterColumn',
  'ariaColumnFiltered',
  'ariaFilterMenuOpen',
  'columnFilter',
  'sortAscending',
  'sortDescending',
  'sortUnSort',
  'ariaLabelColumnMenu',
  'ariaLabelColumnFilter',
] as const;

export function useGridLabels(): Record<string, string> {
  const { t, i18n } = useTranslation();
  return useMemo(
    () => Object.fromEntries(KEYS.map((k) => [k, t(`editor.ag.${k}`)])),
    // Recompute when the language changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [t, i18n.language],
  );
}
