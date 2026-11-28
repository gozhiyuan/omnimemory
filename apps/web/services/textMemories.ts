import { apiDelete, apiGet, apiPatch, apiPost } from './api';
import {
  TextMemory,
  TextMemoryCaptureRequest,
  TextMemoryRevisionsResponse,
  TextMemorySearchResponse,
} from '../types';

const itemPath = (memoryId: string): string => `/memory/items/${encodeURIComponent(memoryId)}`;

export const captureTextMemory = (request: TextMemoryCaptureRequest): Promise<TextMemory> =>
  apiPost<TextMemory>('/memory/ingest', request);

export const searchTextMemories = (query: string, cursor?: string): Promise<TextMemorySearchResponse> =>
  apiPost<TextMemorySearchResponse>('/memory/items/search', { query, limit: 20, ...(cursor ? { cursor } : {}) });

export const getTextMemory = (memoryId: string): Promise<TextMemory> =>
  apiGet<TextMemory>(itemPath(memoryId));

export const correctTextMemory = (
  memoryId: string,
  expectedRevision: number,
  content: string,
  reason?: string,
): Promise<TextMemory> => apiPatch<TextMemory>(itemPath(memoryId), {
  expected_revision: expectedRevision,
  content,
  ...(reason?.trim() ? { reason: reason.trim() } : {}),
});

export const deleteTextMemory = (memoryId: string, expectedRevision: number): Promise<{
  memory_id: string;
  revision: number;
  status: 'deleted';
}> => apiDelete(`${itemPath(memoryId)}?expected_revision=${expectedRevision}`);

export const getTextMemoryRevisions = (memoryId: string, afterRevision?: number): Promise<TextMemoryRevisionsResponse> =>
  apiGet<TextMemoryRevisionsResponse>(`${itemPath(memoryId)}/revisions${afterRevision === undefined ? '' : `?after_revision=${afterRevision}`}`);
