import { QueryClientProvider } from '@tanstack/react-query';
import { useState } from 'react';

import { AppShell } from '@/components/layout/AppShell';
import { SystemStatusPage } from '@/features/system/SystemStatusPage';

import { createQueryClient } from './queryClient';

export function App() {
  const [queryClient] = useState(createQueryClient);
  return (
    <QueryClientProvider client={queryClient}>
      <AppShell>
        <SystemStatusPage />
      </AppShell>
    </QueryClientProvider>
  );
}
