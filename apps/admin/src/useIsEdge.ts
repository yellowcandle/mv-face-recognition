import { useQuery } from '@tanstack/react-query';

export interface SystemStatus {
  status?: string;
  mode?: string;
  chromadb_connected?: boolean;
  model_loaded?: boolean;
  services_running?: boolean;
  contestant_count?: number;
  video_count?: number;
  processing_jobs?: number;
}

export function isEdgeStatus(status: SystemStatus | undefined): boolean {
  if (!status) return false;
  return status.mode === 'edge' || (!status.mode && status.chromadb_connected !== undefined);
}

/** Shared status probe for the admin layout, SystemAdmin page, and `useIsEdge()`. */
export function useSystemStatus() {
  return useQuery<SystemStatus>({
    queryKey: ['system-status'],
    queryFn: async ({ signal }) => {
      const res = await fetch('/api/system/status', { signal });
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      return (await res.json()) as SystemStatus;
    },
    staleTime: 30_000,
    refetchInterval: 30_000,
    retry: false,
  });
}

export function edgeFromStatus(query: {
  isPending: boolean;
  isError: boolean;
  data: SystemStatus | undefined;
}): boolean | undefined {
  if (query.isPending) return undefined;
  if (query.isError) return false;
  return isEdgeStatus(query.data);
}

/**
 * Whether the Admin is served by the Worker ("edge") rather than the local API. `undefined`
 * until the probe answers; a failed probe counts as local, so nothing is hidden on a guess.
 */
export function useIsEdge(): boolean | undefined {
  return edgeFromStatus(useSystemStatus());
}
