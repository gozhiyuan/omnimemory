import React from 'react';

export interface MemoryItem {
  id: string;
  type: 'image' | 'video' | 'text' | 'audio';
  src: string;
  thumbnail?: string;
  caption: string;
  date: string;
  location: string;
  processed: boolean;
}

export interface ChatMessage {
  id: string;
  role: 'user' | 'assistant' | 'system';
  content: string;
  timestamp: Date;
  sources?: ChatSource[];
  attachments?: ChatAttachment[];
  telemetry?: Record<string, unknown> | null;
}

export interface ChatSource {
  context_id: string;
  source_item_id?: string;
  context_type?: string | null;
  is_episode?: boolean | null;
  episode_id?: string | null;
  thumbnail_url?: string | null;
  timestamp?: string | null;
  snippet?: string | null;
  score?: number | null;
  title?: string | null;
  source_index?: number | null;
}

export interface ChatAttachment {
  id: string;
  url: string;
  content_type?: string | null;
  created_at?: string | null;
}

export interface ChatResponse {
  message: string;
  session_id: string;
  sources: ChatSource[];
  query_plan?: Record<string, unknown> | null;
  debug?: Record<string, unknown> | null;
}

export interface AgentChatResponse {
  message: string;
  session_id: string;
  sources?: ChatSource[];
  debug?: Record<string, unknown> | null;
}

export interface AgentImageResponse {
  message: string;
  session_id: string;
  attachments: ChatAttachment[];
  prompt?: string | null;
  caption?: string | null;
  sources?: ChatSource[];
}

export interface AgentTextResponse {
  message: string;
  session_id: string;
  sources?: ChatSource[];
}

export interface ChatSessionSummary {
  session_id: string;
  title?: string | null;
  created_at: string;
  last_message_at: string;
  message_count: number;
}

export interface ChatSessionDetail {
  session_id: string;
  title?: string | null;
  messages: Array<{
    id: string;
    role: 'user' | 'assistant' | 'system';
    content: string;
    sources?: ChatSource[];
    attachments?: ChatAttachment[];
    created_at: string;
    telemetry?: Record<string, unknown> | null;
  }>;
  has_more?: boolean;
  next_before_id?: string | null;
}

export interface UserStats {
  totalMemories: number;
  storageUsedGB: number;
  thisWeekUploads: number;
  connectedSources: number;
}

export interface TimelineItem {
  id: string;
  item_type: 'photo' | 'video' | 'audio' | 'document';
  captured_at?: string;
  processed: boolean;
  processing_status?: string;
  storage_key: string;
  content_type?: string | null;
  original_filename?: string | null;
  caption?: string | null;
  download_url?: string | null;
  poster_url?: string | null;
}

export interface TimelineDay {
  date: string;
  item_count: number;
  items: TimelineItem[];
  episodes?: TimelineEpisode[];
  daily_summary?: TimelineDailySummary | null;
  highlight?: TimelineHighlight | null;
}

export interface TimelineEpisode {
  episode_id: string;
  title: string;
  summary: string;
  context_type: string;
  start_time_utc?: string | null;
  end_time_utc?: string | null;
  item_count: number;
  source_item_ids: string[];
  context_ids: string[];
  preview_url?: string | null;
}

export interface TimelineDailySummary {
  context_id: string;
  summary_date: string;
  title: string;
  summary: string;
  keywords: string[];
}

export interface TimelineHighlight {
  item_id: string;
  item_type: TimelineItem['item_type'];
  thumbnail_url?: string | null;
}

export interface TimelineContext {
  id?: string | null;
  context_type: string;
  title: string;
  summary: string;
  keywords: string[];
  entities: Array<Record<string, unknown>>;
  location: Record<string, unknown>;
  processor_versions: Record<string, unknown>;
  /** The owner corrected this description. */
  edited?: boolean;
  /** The viewer may correct it (owners only). */
  editable?: boolean;
}

export interface TranscriptSegment {
  start_ms: number;
  end_ms: number;
  text: string;
  status?: string | null;
  error?: string | null;
}

export interface TimelineItemDetail extends TimelineItem {
  contexts: TimelineContext[];
  transcript_text?: string | null;
  transcript_segments?: TranscriptSegment[];
  /** The viewer owns the item; shared items are read-only. */
  can_edit?: boolean;
  /** "manual" once the owner corrected the time. */
  event_time_source?: string | null;
}

export type TimelineViewMode = 'day' | 'week' | 'month' | 'year' | 'all';

export interface TimelineFocus {
  viewMode?: TimelineViewMode;
  anchorDate?: string;
  itemId?: string;
  episodeContextId?: string;
  episodeId?: string;
}

export interface TimelineEpisodeDetail {
  episode_id: string;
  title: string;
  summary: string;
  context_type: string;
  start_time_utc?: string | null;
  end_time_utc?: string | null;
  source_item_ids: string[];
  contexts: TimelineContext[];
  items: TimelineItem[];
}

export interface DashboardActivityPoint {
  date: string;
  count: number;
}

export interface DashboardRecentItem {
  id: string;
  item_type: TimelineItem['item_type'];
  captured_at?: string;
  processed: boolean;
  storage_key: string;
  content_type?: string | null;
  original_filename?: string | null;
  caption?: string | null;
  download_url?: string | null;
  poster_url?: string | null;
}

export interface DashboardStatsResponse {
  total_items: number;
  processed_items: number;
  failed_items: number;
  active_connections: number;
  uploads_last_7_days: number;
  storage_used_bytes: number;
  recent_items: DashboardRecentItem[];
  activity: DashboardActivityPoint[];
  usage_this_week: UsageTotals;
  usage_all_time: UsageTotals;
  usage_daily: UsageDailyPoint[];
}

export interface UsageTotals {
  prompt_tokens: number;
  output_tokens: number;
  total_tokens: number;
  cost_usd: number;
}

export interface UsageDailyPoint {
  date: string;
  total_tokens: number;
  cost_usd: number;
}

export interface TimelineItemsResponse {
  items: TimelineItem[];
  total: number;
  limit: number;
  offset: number;
}

export interface SearchResult {
  context_id: string;
  score?: number | null;
  context_type?: string | null;
  title?: string | null;
  summary?: string | null;
  event_time_utc?: string | null;
  source_item_ids: string[];
  payload?: Record<string, unknown> | null;
}

export interface SearchResponse {
  query: string;
  results: SearchResult[];
}

export interface UploadUrlResponse {
  key: string;
  url: string;
  headers?: Record<string, string>;
}

export interface ApiKeyInfo {
  id: string;
  name: string;
  key_prefix: string;
  scopes: string[];
  created_at: string;
  last_used_at?: string | null;
  expires_at?: string | null;
}

export interface ApiKeyListResponse {
  keys: ApiKeyInfo[];
}

export interface ApiKeyCreateResponse {
  id: string;
  name: string;
  key: string;
  key_prefix: string;
  scopes: string[];
  created_at: string;
  expires_at?: string | null;
}

export interface IngestResponse {
  item_id: string;
  task_id: string;
  status: string;
}

export interface GooglePhotosStatus {
  connected: boolean;
  connected_at?: string | null;
  expires_at?: string | null;
}

export interface GooglePhotosAuthUrlResponse {
  auth_url: string;
  state: string;
}

export interface GooglePhotosPickerSessionResponse {
  session_id: string;
  picker_uri: string;
}

export interface GooglePhotosPickerItem {
  id: string;
  base_url?: string | null;
  filename?: string | null;
  mime_type?: string | null;
  creation_time?: string | null;
}

export interface GooglePhotosPickerItemsResponse {
  items: GooglePhotosPickerItem[];
  status?: 'ready' | 'pending';
  message?: string | null;
}

export interface GooglePhotosSyncRequest {
  session_id?: string | null;
}

export interface GooglePhotosSyncResponse {
  task_id: string;
  status: string;
}

export type View = 'dashboard' | 'timeline' | 'chat' | 'upload' | 'memories' | 'family' | 'processing' | 'settings';

export interface NavItem {
  id: View;
  label: string;
  icon: React.ReactNode;
}

export type TextMemoryContentForm = 'user_quote' | 'user_paraphrase' | 'assistant_generated' | 'tool_output';

export interface TextMemoryCaptureRequest {
  idempotency_key: string;
  content: string;
  source_kind: 'user_text' | 'chat_excerpt';
  content_form: TextMemoryContentForm;
  author_kind: 'user' | 'assistant' | 'tool';
  source_app?: string;
  occurred_at?: string;
  occurred_timezone?: string;
  time_precision: 'unknown' | 'minute';
  visibility: 'private';
}

export interface TextMemory {
  memory_id: string;
  original_content: string;
  content: string;
  provenance: Record<string, unknown>;
  occurred_at: string | null;
  captured_at: string;
  updated_at: string;
  visibility: 'private';
  revision: number;
  status: 'ready';
  replayed: boolean;
}

export interface TextMemorySearchResponse {
  memories: TextMemory[];
  next_cursor: string | null;
}

export interface TextMemoryRevision {
  revision: number;
  kind: 'created' | 'corrected' | 'deleted';
  changed_at: string;
  snapshot: Record<string, unknown>;
}

export interface TextMemoryRevisionsResponse {
  memory_id: string;
  revisions: TextMemoryRevision[];
  next_after_revision: number | null;
}
