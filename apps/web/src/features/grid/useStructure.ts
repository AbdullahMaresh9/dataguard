import { useMutation, useQuery } from '@tanstack/react-query';

import {
  applyStructureDelete,
  getLastStructureEdit,
  previewStructureDelete,
  undoStructureDelete,
  type StructureRequestDto,
} from '@/api/client';
import { ifMatch } from '@/features/files/useFiles';

export const structureKey = (fileId: string) => ['structure-last', fileId] as const;

/** What deleting whole rows/columns would do (blockers, warnings, removed values); changes nothing. */
export function useStructurePreview(fileId: string, request: StructureRequestDto | null) {
  return useQuery({
    queryKey: ['structure-preview', fileId, request],
    enabled: request !== null,
    queryFn: async ({ signal }) =>
      (
        await previewStructureDelete({
          path: { file_id: fileId },
          body: request ?? { worksheetId: '', axis: 'row', indexes: [] },
          signal,
          throwOnError: true,
        })
      ).data,
    retry: false,
    gcTime: 0,
  });
}

export function useApplyStructure(workspaceId: string, fileId: string) {
  return useMutation({
    mutationFn: async (request: StructureRequestDto) =>
      (
        await applyStructureDelete({
          path: { file_id: fileId },
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { ...request, confirm: true },
          throwOnError: true,
        })
      ).data,
  });
}

/** The latest row/column deletion of this file (undoable while nothing was saved after it). */
export function useLastStructure(fileId: string) {
  return useQuery({
    queryKey: structureKey(fileId),
    queryFn: async ({ signal }) =>
      (await getLastStructureEdit({ path: { file_id: fileId }, signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useUndoStructure(workspaceId: string, fileId: string) {
  return useMutation({
    mutationFn: async (editId: string) =>
      (
        await undoStructureDelete({
          path: { file_id: fileId },
          headers: { 'if-match': await ifMatch(workspaceId) },
          body: { editId },
          throwOnError: true,
        })
      ).data,
  });
}
