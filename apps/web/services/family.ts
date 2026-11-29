import { apiDelete, apiGet, apiPost } from './api';

export type HouseholdRole = 'admin' | 'member';

export interface HouseholdMember {
  user_id: string;
  display_name: string | null;
  role: HouseholdRole;
  joined_at: string;
}

export interface HouseholdView {
  household: { id: string; name: string; role: HouseholdRole } | null;
  members: HouseholdMember[];
}

export interface Grant {
  grant_id: string;
  resource_type: 'source_item' | 'processed_context' | 'text_memory';
  resource_id: string;
  household_id: string;
  created_at: string;
  revoked_at: string | null;
}

export interface ProcessingJob {
  job_id: string;
  source_item_id: string;
  status: 'queued' | 'dispatched' | 'running' | 'succeeded' | 'failed' | 'cancelled';
  attempts: number;
  max_attempts: number;
  completed_steps: string[];
  last_error: string | null;
  next_attempt_at: string;
  created_at: string;
  finished_at: string | null;
}

export const getHousehold = () => apiGet<HouseholdView>('/households/me');
export const createHousehold = (name: string) => apiPost<HouseholdView>('/households', { name });
export const createInvitation = () => apiPost<{ code: string; expires_at: string }>('/households/invitations');
export const joinHousehold = (code: string) => apiPost<HouseholdView>('/households/join', { code });
export const leaveOrRemove = (userId: string) =>
  apiDelete<HouseholdView>(`/households/members/${encodeURIComponent(userId)}`);

export const listGrants = () => apiGet<Grant[]>('/memory/grants');
export const shareWithHousehold = (resourceType: Grant['resource_type'], resourceId: string) =>
  apiPost<Grant>('/memory/grants', { resource_type: resourceType, resource_id: resourceId });
export const revokeGrant = (grantId: string) => apiDelete<Grant>(`/memory/grants/${encodeURIComponent(grantId)}`);

export const listJobs = (status?: ProcessingJob['status']) =>
  apiGet<{ jobs: ProcessingJob[] }>(`/memory/jobs${status ? `?status=${status}` : ''}`);
export const reprocessItem = (itemId: string) =>
  apiPost<ProcessingJob>(`/timeline/items/${encodeURIComponent(itemId)}/reprocess`);
