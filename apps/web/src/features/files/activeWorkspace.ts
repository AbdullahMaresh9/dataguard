import { create } from 'zustand';

/** The workspace the user opened (memory only: nothing is persisted in the browser, NFR-01). */
export interface ActiveWorkspace {
  id: string;
  name: string;
}

interface ActiveWorkspaceState {
  workspace: ActiveWorkspace | null;
  setWorkspace: (workspace: ActiveWorkspace | null) => void;
}

export const useActiveWorkspace = create<ActiveWorkspaceState>((set) => ({
  workspace: null,
  setWorkspace: (workspace) => {
    set({ workspace });
  },
}));
