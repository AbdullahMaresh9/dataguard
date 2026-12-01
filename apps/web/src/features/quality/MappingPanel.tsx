import { Plus, Save } from 'lucide-react';
import { useId, useState, type SyntheticEvent } from 'react';
import { useTranslation } from 'react-i18next';

import type { FieldCreate, FieldDto, MappingDto, WorksheetColumnDto } from '@/api/client';
import { Button } from '@/components/ui/button';
import { Input } from '@/components/ui/input';
import { NativeSelect } from '@/components/ui/native-select';
import { useFileList, useWorksheetDetail } from '@/features/files/useFiles';
import { ProblemMessage } from '@/features/workspaces/ProblemMessage';

import { SheetSelect } from './common';
import { useCreateField, useFields, useMappings, useSaveMappings } from './useQuality';

const SEMANTIC_TYPES: FieldCreate['semanticType'][] = [
  'identifier',
  'name',
  'phone',
  'email',
  'date',
  'number',
  'text',
  'category',
];

/** Maps the columns of one sheet to canonical fields (API §9), so rules can target "the name field". */
export function MappingPanel({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation();
  const base = useId();
  const files = useFileList(workspaceId);
  const fields = useFields(workspaceId);
  const [worksheetId, setWorksheetId] = useState<string | null>(null);
  const detail = useWorksheetDetail(worksheetId ?? '');
  const mappings = useMappings(workspaceId, worksheetId);
  const usable = (files.data ?? [])
    .filter((f) => f.status !== 'removed' && f.status !== 'failed')
    .map((f) => ({ id: f.id, name: f.displayName }));
  return (
    <section aria-labelledby={`${base}-title`} className="space-y-4">
      <h2 id={`${base}-title`} className="text-base font-semibold">
        {t('quality.mapping.title')}
      </h2>
      <p className="text-sm text-muted-foreground">{t('quality.mapping.description')}</p>
      <div className="max-w-md">
        <SheetSelect id={`${base}-sheet`} files={usable} value={worksheetId} onChange={setWorksheetId} />
      </div>
      <ProblemMessage error={fields.error ?? mappings.error ?? detail.error} />
      {worksheetId && detail.data && mappings.data && fields.data && (
        <MappingEditor
          key={worksheetId}
          workspaceId={workspaceId}
          worksheetId={worksheetId}
          columns={detail.data.columns}
          fields={fields.data}
          initial={mappings.data}
        />
      )}
      <NewFieldForm workspaceId={workspaceId} />
    </section>
  );
}

function MappingEditor({
  workspaceId,
  worksheetId,
  columns,
  fields,
  initial,
}: {
  workspaceId: string;
  worksheetId: string;
  columns: WorksheetColumnDto[];
  fields: FieldDto[];
  initial: MappingDto[];
}) {
  const { t } = useTranslation();
  const base = useId();
  const save = useSaveMappings(workspaceId);
  const [draft, setDraft] = useState<Map<number, string>>(
    () => new Map(initial.map((m) => [m.col, m.canonicalFieldId])),
  );
  const [saved, setSaved] = useState(false);
  const used = new Map([...draft].map(([col, f]) => [f, col]));
  return (
    <form
      className="space-y-3"
      onSubmit={(e) => {
        e.preventDefault();
        setSaved(false);
        save.mutate(
          {
            worksheetId,
            mappings: [...draft].map(([col, canonicalFieldId]) => ({
              col,
              canonicalFieldId,
              method: 'manual',
            })),
          },
          {
            onSuccess: () => {
              setSaved(true);
            },
          },
        );
      }}
    >
      <table className="w-full text-sm">
        <caption className="sr-only">{t('quality.mapping.title')}</caption>
        <thead>
          <tr className="border-b text-start">
            <th scope="col" className="py-2 text-start font-medium">
              {t('quality.mapping.column')}
            </th>
            <th scope="col" className="py-2 text-start font-medium">
              {t('quality.mapping.field')}
            </th>
          </tr>
        </thead>
        <tbody>
          {columns.map((c) => {
            const id = `${base}-${String(c.index)}`;
            const label = c.header ? `${c.letter} · ${c.header}` : c.letter;
            return (
              <tr key={c.index} className="border-b last:border-0">
                <th scope="row" className="py-1 text-start font-normal">
                  <label htmlFor={id}>
                    <bdi>{label}</bdi>
                  </label>
                </th>
                <td className="py-1">
                  <NativeSelect
                    id={id}
                    className="max-w-xs"
                    value={draft.get(c.index) ?? ''}
                    onChange={(e) => {
                      const next = new Map(draft);
                      if (e.target.value) next.set(c.index, e.target.value);
                      else next.delete(c.index);
                      setDraft(next);
                      setSaved(false);
                    }}
                  >
                    <option value="">{t('quality.mapping.none')}</option>
                    {fields.map((f) => {
                      const takenBy = used.get(f.id);
                      return (
                        <option
                          key={f.id}
                          value={f.id}
                          disabled={takenBy !== undefined && takenBy !== c.index}
                        >
                          {f.labelAr}
                        </option>
                      );
                    })}
                  </NativeSelect>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <ProblemMessage error={save.error} />
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={save.isPending}>
          <Save aria-hidden />
          {t('quality.mapping.save')}
        </Button>
        <p role="status" className="text-sm">
          {saved ? t('quality.mapping.saved') : ''}
        </p>
      </div>
    </form>
  );
}

function NewFieldForm({ workspaceId }: { workspaceId: string }) {
  const { t } = useTranslation();
  const base = useId();
  const create = useCreateField(workspaceId);
  const onSubmit = (e: SyntheticEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = e.currentTarget;
    const data = new FormData(form);
    const text = (k: string) => {
      const v = data.get(k);
      return typeof v === 'string' ? v.trim() : '';
    };
    create.mutate(
      {
        key: text('key'),
        labelAr: text('labelAr'),
        labelEn: text('labelEn') || null,
        semanticType: text('semanticType') as FieldCreate['semanticType'],
      },
      {
        onSuccess: () => {
          form.reset();
        },
      },
    );
  };
  return (
    <details className="rounded-md border p-3">
      <summary className="cursor-pointer text-sm font-medium">{t('quality.field.add')}</summary>
      <form className="mt-3 grid gap-3 sm:grid-cols-2" onSubmit={onSubmit}>
        <label className="grid gap-1 text-sm" htmlFor={`${base}-labelAr`}>
          <span>{t('quality.field.labelAr')}</span>
          <Input id={`${base}-labelAr`} name="labelAr" dir="auto" required maxLength={120} />
        </label>
        <label className="grid gap-1 text-sm" htmlFor={`${base}-key`}>
          <span>{t('quality.field.key')}</span>
          <Input
            id={`${base}-key`}
            name="key"
            dir="ltr"
            required
            maxLength={64}
            pattern="[a-z][a-z0-9_]*"
            title={t('quality.field.keyHint')}
          />
        </label>
        <label className="grid gap-1 text-sm" htmlFor={`${base}-labelEn`}>
          <span>{t('quality.field.labelEn')}</span>
          <Input id={`${base}-labelEn`} name="labelEn" dir="ltr" maxLength={120} />
        </label>
        <label className="grid gap-1 text-sm" htmlFor={`${base}-type`}>
          <span>{t('quality.field.type')}</span>
          <NativeSelect id={`${base}-type`} name="semanticType" defaultValue="text">
            {SEMANTIC_TYPES.map((s) => (
              <option key={s} value={s}>
                {t(`quality.semantic.${s}`)}
              </option>
            ))}
          </NativeSelect>
        </label>
        <div className="sm:col-span-2">
          <ProblemMessage error={create.error} />
          <Button type="submit" size="sm" disabled={create.isPending}>
            <Plus aria-hidden />
            {t('quality.field.create')}
          </Button>
        </div>
      </form>
    </details>
  );
}
