import React, { FormEvent, useEffect, useRef, useState } from 'react';
import { CheckCircle2, LockKeyhole, NotebookPen, Search, X } from 'lucide-react';
import {
  captureTextMemory,
  correctTextMemory,
  deleteTextMemory,
  getTextMemory,
  getTextMemoryRevisions,
  searchTextMemories,
} from '../services/textMemories';
import { TextMemory, TextMemoryCaptureRequest, TextMemoryContentForm, TextMemoryRevision } from '../types';

const fieldClass = 'w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100';
const buttonClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-primary-600 px-4 py-2 text-sm font-medium text-white hover:bg-primary-700 disabled:cursor-not-allowed disabled:opacity-50';
const secondaryClass = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800';

const errorMessage = (error: unknown): string => {
  const message = error instanceof Error ? error.message : 'The request failed. Please try again.';
  try {
    const payload = JSON.parse(message);
    return typeof payload.detail === 'string' ? payload.detail : message;
  } catch {
    return message;
  }
};

const readableDate = (value: string | null): string => value ? new Date(value).toLocaleString() : 'Event time unknown';

const sourceLabel = (memory: TextMemory): string => {
  const app = memory.provenance.source_app;
  const form = memory.provenance.content_form;
  return [typeof app === 'string' ? app : 'Text input', typeof form === 'string' ? form.replaceAll('_', ' ') : null]
    .filter(Boolean).join(' · ');
};

export const TextMemories: React.FC = () => {
  const [content, setContent] = useState('');
  const [sourceKind, setSourceKind] = useState<'user_text' | 'chat_excerpt'>('user_text');
  const [sourceApp, setSourceApp] = useState('');
  const [contentForm, setContentForm] = useState<TextMemoryContentForm>('user_quote');
  const [occurredAt, setOccurredAt] = useState('');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [saved, setSaved] = useState<TextMemory | null>(null);
  const retryRef = useRef<{ fingerprint: string; key: string } | null>(null);
  const [query, setQuery] = useState('');
  const [memories, setMemories] = useState<TextMemory[]>([]);
  const [nextCursor, setNextCursor] = useState<string | null>(null);
  const [searchedQuery, setSearchedQuery] = useState('');
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState<string | null>(null);
  const searchSequence = useRef(0);
  const [selected, setSelected] = useState<TextMemory | null>(null);
  const [editContent, setEditContent] = useState('');
  const [editReason, setEditReason] = useState('');
  const [detailError, setDetailError] = useState<string | null>(null);
  const [detailBusy, setDetailBusy] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [revisions, setRevisions] = useState<TextMemoryRevision[] | null>(null);
  const [nextRevision, setNextRevision] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const detailSequence = useRef(0);

  const runSearch = async (searchQuery: string, cursor?: string) => {
    const sequence = ++searchSequence.current;
    setSearching(true);
    setSearchError(null);
    try {
      const result = await searchTextMemories(searchQuery, cursor);
      if (sequence !== searchSequence.current) return;
      setMemories((previous) => cursor ? [...previous, ...result.memories] : result.memories);
      setNextCursor(result.next_cursor);
      setSearchedQuery(searchQuery);
    } catch (error) {
      if (sequence === searchSequence.current) setSearchError(errorMessage(error));
    } finally {
      if (sequence === searchSequence.current) setSearching(false);
    }
  };

  useEffect(() => {
    void runSearch('');
    return () => { searchSequence.current += 1; detailSequence.current += 1; };
  }, []);

  const openMemory = async (memoryId: string) => {
    const sequence = ++detailSequence.current;
    setDetailBusy(true);
    setDetailError(null);
    setConfirmDelete(false);
    setRevisions(null);
    setNextRevision(null);
    try {
      const memory = await getTextMemory(memoryId);
      if (sequence !== detailSequence.current) return;
      setSelected(memory);
      setEditContent(memory.content);
      setEditReason('');
    } catch (error) {
      if (sequence === detailSequence.current) setDetailError(errorMessage(error));
    } finally {
      if (sequence === detailSequence.current) setDetailBusy(false);
    }
  };

  const saveMemory = async (event: FormEvent) => {
    event.preventDefault();
    setSaveError(null);
    setSaved(null);
    const authorKind = contentForm === 'assistant_generated' ? 'assistant' : contentForm === 'tool_output' ? 'tool' : 'user';
    let timestamp: string | undefined;
    if (occurredAt) {
      const date = new Date(occurredAt);
      if (Number.isNaN(date.getTime())) {
        setSaveError('Choose a valid event date and time, or leave it unknown.');
        return;
      }
      timestamp = date.toISOString();
    }
    const payload: Omit<TextMemoryCaptureRequest, 'idempotency_key'> = {
      content,
      source_kind: sourceKind,
      content_form: contentForm,
      author_kind: authorKind,
      ...(sourceApp.trim() ? { source_app: sourceApp.trim() } : {}),
      ...(timestamp ? { occurred_at: timestamp, occurred_timezone: Intl.DateTimeFormat().resolvedOptions().timeZone } : {}),
      time_precision: timestamp ? 'minute' : 'unknown',
      visibility: 'private',
    };
    const fingerprint = JSON.stringify(payload);
    if (!retryRef.current || retryRef.current.fingerprint !== fingerprint) {
      retryRef.current = { fingerprint, key: crypto.randomUUID() };
    }
    setSaving(true);
    try {
      const result = await captureTextMemory({ ...payload, idempotency_key: retryRef.current.key });
      setSaved(result);
      setNotice(null);
      void runSearch(searchedQuery);
    } catch (error) {
      setSaveError(`${errorMessage(error)} The save was not confirmed. Retry with the same content to check it safely.`);
    } finally {
      setSaving(false);
    }
  };

  const saveCorrection = async (event: FormEvent) => {
    event.preventDefault();
    if (!selected) return;
    setDetailBusy(true);
    setDetailError(null);
    try {
      const result = await correctTextMemory(selected.memory_id, selected.revision, editContent, editReason);
      setSelected(result);
      setEditContent(result.content);
      setEditReason('');
      setRevisions(null);
      setNextRevision(null);
      setNotice('Correction saved. The original source is preserved.');
      void runSearch(searchedQuery);
    } catch (error) {
      setDetailError(`${errorMessage(error)} Reload this memory before retrying if it changed elsewhere.`);
    } finally {
      setDetailBusy(false);
    }
  };

  const deleteSelected = async () => {
    if (!selected) return;
    setDetailBusy(true);
    setDetailError(null);
    try {
      await deleteTextMemory(selected.memory_id, selected.revision);
      if (saved?.memory_id === selected.memory_id) setSaved(null);
      setSelected(null);
      setConfirmDelete(false);
      setRevisions(null);
      setNextRevision(null);
      setNotice('Memory deleted from this service. Copies in other apps are managed separately.');
      void runSearch(searchedQuery);
    } catch (error) {
      setDetailError(errorMessage(error));
    } finally {
      setDetailBusy(false);
    }
  };

  const loadRevisions = async (afterRevision?: number) => {
    if (!selected) return;
    setDetailBusy(true);
    setDetailError(null);
    try {
      const result = await getTextMemoryRevisions(selected.memory_id, afterRevision);
      setRevisions((previous) => afterRevision === undefined ? result.revisions : [...(previous || []), ...result.revisions]);
      setNextRevision(result.next_after_revision ?? null);
    } catch (error) {
      setDetailError(errorMessage(error));
    } finally {
      setDetailBusy(false);
    }
  };

  return (
    <div className="h-full overflow-y-auto p-4 sm:p-6 lg:p-8">
      <div className="mx-auto max-w-5xl space-y-6">
        <header>
          <div className="flex items-center gap-2 text-primary-600"><NotebookPen size={22} /><h1 className="text-2xl font-semibold text-slate-900 dark:text-slate-100">Text memories</h1></div>
          <p className="mt-2 max-w-2xl text-sm text-slate-600">Save a selected experience or chat excerpt, then find its source later. Finished journals and plans can stay in your chosen notes app.</p>
        </header>

        <section aria-labelledby="capture-title" className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 dark:border-slate-800 dark:bg-slate-950">
          <h2 id="capture-title" className="text-lg font-semibold">Save an experience</h2>
          <p className="mt-2 flex items-start gap-2 text-sm text-slate-600"><LockKeyhole size={16} className="mt-0.5 shrink-0" />Private to your account. Family sharing is not available for text memories yet.</p>
          <form onSubmit={saveMemory} onChange={() => { setSaved(null); setSaveError(null); }} className="mt-4 space-y-4">
            <div>
              <label htmlFor="memory-content" className="mb-1 block text-sm font-medium">Selected content</label>
              <textarea id="memory-content" required maxLength={20000} rows={5} value={content} disabled={saving} onChange={(event) => { setContent(event.target.value); setSaved(null); }} className={fieldClass} placeholder="What happened, or which part of a conversation do you want to keep?" />
              <p className="mt-1 text-xs text-slate-500">Only this content is submitted. Your full chat history is not imported.</p>
            </div>
            <div className="grid gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="memory-source-kind" className="mb-1 block text-sm font-medium">Source</label>
                <select id="memory-source-kind" value={sourceKind} disabled={saving} onChange={(event) => {
                  const next = event.target.value as typeof sourceKind;
                  setSourceKind(next);
                  if (next === 'user_text' && (contentForm === 'assistant_generated' || contentForm === 'tool_output')) setContentForm('user_quote');
                }} className={fieldClass}>
                  <option value="user_text">A text memory</option><option value="chat_excerpt">A selected chat excerpt</option>
                </select>
              </div>
              <div>
                <label htmlFor="memory-content-form" className="mb-1 block text-sm font-medium">Content attribution</label>
                <select id="memory-content-form" value={contentForm} disabled={saving} onChange={(event) => {
                  const next = event.target.value as TextMemoryContentForm;
                  setContentForm(next);
                  if (next === 'assistant_generated' || next === 'tool_output') setSourceKind('chat_excerpt');
                }} className={fieldClass}>
                  <option value="user_quote">My original words</option><option value="user_paraphrase">My paraphrase</option><option value="assistant_generated">AI-generated text</option><option value="tool_output">Output from a tool</option>
                </select>
              </div>
              <div>
                <label htmlFor="memory-source-app" className="mb-1 block text-sm font-medium">Source app <span className="font-normal text-slate-500">(optional)</span></label>
                <input id="memory-source-app" maxLength={100} value={sourceApp} disabled={saving} onChange={(event) => setSourceApp(event.target.value)} className={fieldClass} placeholder="For example, ChatGPT" />
              </div>
              <div>
                <label htmlFor="memory-occurred-at" className="mb-1 block text-sm font-medium">Event date and time <span className="font-normal text-slate-500">(optional)</span></label>
                <input id="memory-occurred-at" type="datetime-local" value={occurredAt} disabled={saving} onChange={(event) => setOccurredAt(event.target.value)} className={fieldClass} />
                <p className="mt-1 text-xs text-slate-500">Uses this device's time zone. Leave blank if unknown.</p>
              </div>
            </div>
            {saveError && <p role="alert" className="break-words rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950/40 dark:text-red-300">{saveError}</p>}
            {saved && (
              <div role="status" className="rounded-lg bg-emerald-50 p-3 text-sm text-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200">
                <p className="flex items-center gap-2 font-medium"><CheckCircle2 size={16} />Saved privately and searchable.</p>
                <p className="mt-1 break-all text-xs">Memory {saved.memory_id} · Revision {saved.revision}{saved.replayed ? ' · Existing save confirmed' : ''}</p>
                <button type="button" onClick={() => void openMemory(saved.memory_id)} className="mt-2 min-h-11 underline underline-offset-2">View saved memory</button>
              </div>
            )}
            <button type="submit" disabled={saving || !content.trim()} className={buttonClass}>{saving ? 'Saving…' : 'Save private memory'}</button>
          </form>
        </section>

        <section aria-labelledby="search-title" className="space-y-3">
          <h2 id="search-title" className="text-lg font-semibold">Find text memories</h2>
          <form onSubmit={(event) => { event.preventDefault(); void runSearch(query); }} className="flex flex-col gap-2 sm:flex-row">
            <label htmlFor="memory-search" className="sr-only">Search text memories</label>
            <input id="memory-search" type="search" maxLength={1000} value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Search your saved text, or leave blank for recent memories" className={fieldClass} />
            <button type="submit" disabled={searching} className={buttonClass}><Search size={16} />{searching ? 'Searching…' : 'Search'}</button>
          </form>
          {notice && <p role="status" className="rounded-lg bg-slate-100 p-3 text-sm text-slate-700 dark:bg-slate-800 dark:text-slate-200">{notice}</p>}
          {searchError && <p role="alert" className="break-words text-sm text-red-700 dark:text-red-300">{searchError}</p>}
          {!searching && !searchError && memories.length === 0 && <p className="py-4 text-sm text-slate-500">No text memories found. Save an experience above to get started.</p>}
          <ul aria-label="Saved text memories" className="space-y-2">
            {memories.map((memory) => (
              <li key={memory.memory_id}>
                <button type="button" onClick={() => void openMemory(memory.memory_id)} disabled={detailBusy} className="w-full rounded-xl border border-slate-200 bg-white p-4 text-left hover:border-primary-400 disabled:opacity-60 dark:border-slate-800 dark:bg-slate-950">
                  <p className="line-clamp-3 whitespace-pre-wrap break-words text-sm text-slate-800 dark:text-slate-100">{memory.content}</p>
                  <p className="mt-2 break-words text-xs text-slate-500">{readableDate(memory.occurred_at)} · {sourceLabel(memory)} · Revision {memory.revision}</p>
                </button>
              </li>
            ))}
          </ul>
          {nextCursor && <button type="button" disabled={searching} onClick={() => void runSearch(searchedQuery, nextCursor)} className={secondaryClass}>Load more memories</button>}
        </section>

        {detailError && <p role="alert" className="break-words rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950/40 dark:text-red-300">{detailError}</p>}
        {selected && (
          <section aria-labelledby="detail-title" className="rounded-xl border border-slate-200 bg-white p-4 sm:p-5 dark:border-slate-800 dark:bg-slate-950">
            <div className="flex items-center justify-between gap-2">
              <h2 id="detail-title" className="text-lg font-semibold">Memory detail</h2>
              <button type="button" aria-label="Close memory detail" onClick={() => { detailSequence.current += 1; setSelected(null); setDetailError(null); setRevisions(null); }} disabled={detailBusy} className={secondaryClass}><X size={16} /></button>
            </div>
            <p className="mt-2 break-all text-xs text-slate-500">{selected.memory_id} · Private · Revision {selected.revision}</p>
            <dl className="mt-3 space-y-1 text-sm text-slate-600">
              <div><dt className="inline font-medium">Event: </dt><dd className="inline">{readableDate(selected.occurred_at)}</dd></div>
              <div><dt className="inline font-medium">Saved: </dt><dd className="inline">{readableDate(selected.captured_at)}</dd></div>
              <div><dt className="inline font-medium">Source: </dt><dd className="inline">{sourceLabel(selected)}</dd></div>
            </dl>
            <details className="mt-4 rounded-lg border border-slate-200 p-3 dark:border-slate-800">
              <summary className="min-h-8 cursor-pointer text-sm font-medium">Original submitted content</summary>
              <p className="mt-2 whitespace-pre-wrap break-words text-sm">{selected.original_content}</p>
            </details>
            <form onSubmit={saveCorrection} className="mt-4 space-y-3">
              <div><label htmlFor="memory-correction" className="mb-1 block text-sm font-medium">Current content</label><textarea id="memory-correction" required maxLength={20000} rows={4} value={editContent} onChange={(event) => setEditContent(event.target.value)} disabled={detailBusy} className={fieldClass} /></div>
              <div><label htmlFor="memory-correction-reason" className="mb-1 block text-sm font-medium">Reason for correction <span className="font-normal text-slate-500">(optional)</span></label><input id="memory-correction-reason" maxLength={500} value={editReason} onChange={(event) => setEditReason(event.target.value)} disabled={detailBusy} className={fieldClass} /></div>
              <div className="flex flex-wrap gap-2">
                <button type="submit" disabled={detailBusy || !editContent.trim() || editContent === selected.content} className={buttonClass}>Save correction</button>
                <button type="button" disabled={detailBusy} onClick={() => void openMemory(selected.memory_id)} className={secondaryClass}>Reload memory</button>
                <button type="button" disabled={detailBusy} onClick={() => void loadRevisions()} className={secondaryClass}>View revision history</button>
              </div>
            </form>
            {revisions && (
              <ol aria-label="Revision history" className="mt-4 space-y-2">
                {revisions.map((revision) => <li key={revision.revision} className="rounded-lg bg-slate-50 p-3 text-sm dark:bg-slate-900"><p className="font-medium">Revision {revision.revision} · {revision.kind}</p><p className="text-xs text-slate-500">{readableDate(revision.changed_at)}</p>{typeof revision.snapshot.content === 'string' && <p className="mt-2 whitespace-pre-wrap break-words">{revision.snapshot.content}</p>}</li>)}
              </ol>
            )}
            {nextRevision !== null && <button type="button" disabled={detailBusy} onClick={() => void loadRevisions(nextRevision)} className={`mt-2 ${secondaryClass}`}>Load more revisions</button>}
            <div className="mt-5 border-t border-slate-200 pt-4 dark:border-slate-800">
              {!confirmDelete ? <button type="button" disabled={detailBusy} onClick={() => setConfirmDelete(true)} className="min-h-11 text-sm font-medium text-red-700 dark:text-red-300">Delete memory</button> : (
                <div role="group" aria-label="Confirm memory deletion" className="space-y-2"><p className="text-sm">Delete this memory from OmniMemory? Copies saved in other apps are separate.</p><div className="flex flex-wrap gap-2"><button type="button" disabled={detailBusy} onClick={() => void deleteSelected()} className="min-h-11 rounded-lg bg-red-700 px-4 py-2 text-sm font-medium text-white disabled:opacity-50">Confirm delete</button><button type="button" disabled={detailBusy} onClick={() => setConfirmDelete(false)} className={secondaryClass}>Cancel</button></div></div>
              )}
            </div>
          </section>
        )}
      </div>
    </div>
  );
};
