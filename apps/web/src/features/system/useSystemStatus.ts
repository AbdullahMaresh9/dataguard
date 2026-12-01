import { useQuery } from '@tanstack/react-query';

import { getHealth, getSystemInfo } from '@/api/client';

export function useHealth() {
  return useQuery({
    queryKey: ['system', 'health'],
    queryFn: async ({ signal }) => (await getHealth({ signal, throwOnError: true })).data,
    retry: false,
  });
}

export function useSystemInfo(enabled: boolean) {
  return useQuery({
    queryKey: ['system', 'info'],
    queryFn: async ({ signal }) => (await getSystemInfo({ signal, throwOnError: true })).data,
    enabled,
    retry: false,
  });
}
