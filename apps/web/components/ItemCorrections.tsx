import React, { useId, useState } from 'react';
import { Pencil } from 'lucide-react';
import { useI18n } from '../i18n/useI18n';
import { correctContext, correctItemTime, fromZonedInput, readableError, splitList, toZonedInput } from '../services/corrections';
import { TimelineContext } from '../types';

const errorText = readableError;

const EditedBadge: React.FC = () => {
  const { t } = useI18n();
  return (
    <span className="rounded-full bg-emerald-50 px-2 py-0.5 text-[10px] font-medium normal-case tracking-normal text-emerald-700">
      {t('Corrected by you')}
    </span>
  );
};

/** When it happened, with a way for the owner to fix it. Shared items are read-only. */
export const EventTimeEditor: React.FC<{
  itemId: string;
  capturedAt?: string;
  source?: string | null;
  canEdit: boolean;
  timeZone?: string;
  display: string;
  onSaved: () => void;
}> = ({ itemId, capturedAt, source, canEdit, timeZone, display, onSaved }) => {
  const { t } = useI18n();
  const inputId = useId();
  const [open, setOpen] = useState(false);
  const [value, setValue] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = () => {
    setValue(capturedAt ? toZonedInput(capturedAt, timeZone) : '');
    setError(null);
    setOpen(true);
  };

  const save = async () => {
    setSaving(true);
    try {
      await correctItemTime(itemId, fromZonedInput(value, timeZone, capturedAt));
      setOpen(false);
      onSaved();
    } catch (err) {
      setError(err instanceof RangeError ? t('This time does not exist in the selected time zone.') : errorText(err, t('Could not save the correction.')));
    } finally {
      setSaving(false);
    }
  };

  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <span>{display}</span>
      {source === 'manual' && <EditedBadge />}
      {canEdit && !open && (
        <button
          type="button"
          onClick={start}
          className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-2 py-0.5 text-[11px] text-slate-600 hover:bg-slate-50"
        >
          <Pencil className="h-3 w-3" />
          {t('Fix time')}
        </button>
      )}
      {open && (
        <span className="flex w-full flex-wrap items-center gap-2 rounded-xl border border-slate-200 bg-white p-2">
          <label htmlFor={inputId} className="text-slate-500">{t('When it happened')}</label>
          <input
            id={inputId}
            type="datetime-local"
            value={value}
            onChange={(event) => setValue(event.target.value)}
            className="h-8 rounded-lg border border-slate-200 px-2 text-xs text-slate-700"
          />
          {timeZone && <span className="text-[11px] text-slate-400">{timeZone}</span>}
          <button
            type="button"
            onClick={() => void save()}
            disabled={saving || !value}
            className="rounded-full bg-slate-900 px-3 py-1 text-[11px] font-semibold text-white disabled:opacity-60"
          >
            {saving ? t('Saving...') : t('Save time')}
          </button>
          <button type="button" onClick={() => setOpen(false)} className="text-[11px] text-slate-500 hover:underline">
            {t('Cancel')}
          </button>
          {error && <span role="alert" className="w-full text-red-600">{error}</span>}
        </span>
      )}
    </span>
  );
};

/** One machine description; the owner can correct it, and reprocessing keeps the correction. */
export const ContextCard: React.FC<{
  context: TimelineContext;
  label: string;
  chunkLabel?: string | null;
  onSaved: () => void;
}> = ({ context, label, chunkLabel, onSaved }) => {
  const { t } = useI18n();
  const [open, setOpen] = useState(false);
  const [title, setTitle] = useState(context.title);
  const [summary, setSummary] = useState(context.summary);
  const [keywords, setKeywords] = useState(context.keywords.join(', '));
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const canEdit = Boolean(context.editable && context.id);

  const start = () => {
    setTitle(context.title);
    setSummary(context.summary);
    setKeywords(context.keywords.join(', '));
    setError(null);
    setOpen(true);
  };

  const save = async () => {
    if (!context.id) return;
    setSaving(true);
    try {
      await correctContext(context.id, { title: title.trim(), summary, keywords: splitList(keywords) });
      setOpen(false);
      onSaved();
    } catch (err) {
      setError(errorText(err, t('Could not save the correction.')));
    } finally {
      setSaving(false);
    }
  };

  return (
    <div className="rounded-2xl border border-slate-100 bg-white p-4" data-testid="context-card">
      <div className="flex items-center justify-between gap-2 text-[10px] uppercase tracking-wide text-slate-400">
        <span>{label}</span>
        <span className="flex items-center gap-2">
          {chunkLabel ? <span>{chunkLabel}</span> : null}
          {context.edited && <EditedBadge />}
          {canEdit && !open && (
            <button
              type="button"
              onClick={start}
              aria-label={t('Correct “{title}”', { title: context.title })}
              className="rounded-full p-1 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
            >
              <Pencil className="h-3.5 w-3.5" />
            </button>
          )}
        </span>
      </div>
      {open ? (
        <div className="mt-2 space-y-2">
          <label className="block text-xs text-slate-500">
            {t('Title')}
            <input
              value={title}
              onChange={(event) => setTitle(event.target.value)}
              className="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-sm text-slate-700"
            />
          </label>
          <label className="block text-xs text-slate-500">
            {t('Description')}
            <textarea
              value={summary}
              onChange={(event) => setSummary(event.target.value)}
              rows={4}
              className="mt-1 w-full rounded-lg border border-slate-200 px-2 py-1.5 text-sm text-slate-700"
            />
          </label>
          <label className="block text-xs text-slate-500">
            {t('Keywords (comma separated)')}
            <input
              value={keywords}
              onChange={(event) => setKeywords(event.target.value)}
              className="mt-1 h-9 w-full rounded-lg border border-slate-200 px-2 text-sm text-slate-700"
            />
          </label>
          <p className="text-[11px] text-slate-400">{t('Reprocessing keeps your correction.')}</p>
          <div className="flex gap-2">
            <button
              type="button"
              onClick={() => void save()}
              disabled={saving || !title.trim()}
              className="rounded-full bg-slate-900 px-3 py-1.5 text-xs font-semibold text-white disabled:opacity-60"
            >
              {saving ? t('Saving...') : t('Save correction')}
            </button>
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="rounded-full border border-slate-200 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50"
            >
              {t('Cancel')}
            </button>
          </div>
          {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
        </div>
      ) : (
        <>
          <p className="mt-2 text-sm font-semibold text-slate-900">{context.title}</p>
          <p className="mt-1 text-xs text-slate-600">{context.summary}</p>
          {context.keywords.length > 0 && (
            <div className="mt-3 flex flex-wrap gap-1">
              {context.keywords.map((keyword) => (
                <span key={keyword} className="rounded-full bg-slate-100 px-2 py-0.5 text-[10px] text-slate-500">
                  {keyword}
                </span>
              ))}
            </div>
          )}
        </>
      )}
    </div>
  );
};
