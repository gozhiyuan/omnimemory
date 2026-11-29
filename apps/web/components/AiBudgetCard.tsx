import React, { useCallback, useEffect, useId, useState } from 'react';
import { AlertTriangle, PauseCircle, Wallet } from 'lucide-react';
import { useI18n } from '../i18n/useI18n';
import { AiBudget, APPROACHING_PERCENT, budgetPercent, getAiBudget, setAiBudget } from '../services/budget';

const usd = (value: number) =>
  new Intl.NumberFormat('en-US', { style: 'currency', currency: 'USD', minimumFractionDigits: 2 }).format(value);

const STEP_LABELS: Record<string, string> = {
  vlm: 'Photo understanding',
  video_understanding: 'Video understanding',
  audio_understanding: 'Audio understanding',
  transcription: 'Transcription',
  embedding: 'Search indexing',
  ocr: 'Text in images',
  chat: 'Assistant chat',
};

const stepLabel = (step: string) =>
  STEP_LABELS[step] ?? step.replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase());

/** This month's AI spend against the person's limit, with a way to change the limit. */
export const AiBudgetCard: React.FC = () => {
  const { t } = useI18n();
  const headingId = useId();
  const inputId = useId();
  const [budget, setBudget] = useState<AiBudget | null>(null);
  const [draft, setDraft] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await getAiBudget();
      setBudget(next);
      setDraft(next.budget_usd === null ? '' : String(next.budget_usd));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t('Unable to load the AI budget.'));
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const save = async (value: number | null) => {
    setSaving(true);
    try {
      const next = await setAiBudget(value);
      setBudget(next);
      setDraft(next.budget_usd === null ? '' : String(next.budget_usd));
      setError(null);
    } catch (err) {
      setError(err instanceof Error ? err.message : t('Unable to save the AI budget.'));
    } finally {
      setSaving(false);
    }
  };

  const parsed = Number(draft);
  const draftValid = draft.trim() !== '' && Number.isFinite(parsed) && parsed >= 0;
  const percent = budget ? budgetPercent(budget) : null;
  const approaching = budget && !budget.paused && percent !== null && percent >= APPROACHING_PERCENT;

  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl border border-white/70 bg-white/80 p-6 shadow-sm backdrop-blur dark:border-slate-800 dark:bg-slate-900/60"
    >
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-600 dark:bg-slate-800 dark:text-primary-300">
          <Wallet size={18} />
        </div>
        <div className="min-w-0">
          <h3 id={headingId} className="text-lg font-semibold text-slate-900 dark:text-slate-100">{t('AI budget')}</h3>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {t('Paid analysis (descriptions, transcripts, search indexing) counts toward a monthly limit. Uploads are always kept.')}
          </p>
        </div>
      </div>

      <div className="mt-4 space-y-4">
        {error && <p className="text-sm text-red-600">{error}</p>}
        {budget && (
          <>
            <div>
              <p className="text-sm font-medium text-slate-800 dark:text-slate-100">
                {budget.budget_usd === null
                  ? t('{spent} spent this month', { spent: usd(budget.spent_usd) })
                  : t('{spent} of {limit} this month', { spent: usd(budget.spent_usd), limit: usd(budget.budget_usd) })}
              </p>
              {budget.budget_usd === null ? (
                <p className="mt-1 text-xs text-slate-500">{t('No monthly limit')}</p>
              ) : (
                <div
                  role="progressbar"
                  aria-label={t('Share of the monthly AI limit used')}
                  aria-valuemin={0}
                  aria-valuemax={100}
                  aria-valuenow={percent ?? 0}
                  className="mt-2 h-2 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800"
                >
                  <div
                    className={`h-full ${budget.paused ? 'bg-red-500' : approaching ? 'bg-amber-400' : 'bg-primary-500'}`}
                    style={{ width: `${percent ?? 0}%` }}
                  />
                </div>
              )}
            </div>

            {budget.paused && (
              <div className="flex gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
                <PauseCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <div>
                  <p className="font-medium">{t('AI analysis is paused')}</p>
                  <p className="mt-0.5 text-xs">
                    {t('{count} items are waiting. Their originals are safe; analysis resumes automatically when you raise the limit or a new month starts.', {
                      count: budget.paused_items,
                    })}
                  </p>
                </div>
              </div>
            )}
            {approaching && (
              <div className="flex gap-2 rounded-xl border border-amber-200 bg-amber-50 p-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <p>{t('Approaching your limit. New analysis pauses when the limit is reached.')}</p>
              </div>
            )}

            {budget.by_step.length === 0 ? (
              <p className="text-xs text-slate-500">{t('No AI usage recorded this month.')}</p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="text-slate-500">
                    <tr>
                      <th className="py-1 pr-2 font-medium">{t('Step')}</th>
                      <th className="py-1 pr-2 font-medium">{t('Runs')}</th>
                      <th className="py-1 text-right font-medium">{t('Cost')}</th>
                    </tr>
                  </thead>
                  <tbody className="text-slate-700 dark:text-slate-200">
                    {budget.by_step.map((row) => (
                      <tr key={`${row.step}-${row.model}`} className="border-t border-slate-100 dark:border-slate-800">
                        <td className="py-1.5 pr-2">
                          <div>{t(stepLabel(row.step))}</div>
                          <div className="break-all text-[11px] text-slate-400">{row.model}</div>
                        </td>
                        <td className="py-1.5 pr-2">{row.events}</td>
                        <td className="py-1.5 text-right">{usd(row.cost_usd)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="flex flex-wrap items-end gap-2">
              <div className="min-w-[9rem] flex-1">
                <label htmlFor={inputId} className="block text-xs font-medium text-slate-600 dark:text-slate-300">
                  {t('Monthly limit (USD)')}
                </label>
                <input
                  id={inputId}
                  type="number"
                  inputMode="decimal"
                  min={0}
                  step="0.01"
                  value={draft}
                  onChange={(event) => setDraft(event.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950"
                />
              </div>
              <button
                type="button"
                disabled={saving || !draftValid}
                onClick={() => void save(parsed)}
                className="rounded-lg bg-primary-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
              >
                {t('Save limit')}
              </button>
              {budget.budget_usd !== null && (
                <button
                  type="button"
                  disabled={saving}
                  onClick={() => void save(null)}
                  className="rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200"
                >
                  {t('Remove limit')}
                </button>
              )}
            </div>
          </>
        )}
      </div>
    </section>
  );
};

/** A one-line notice for pages that show processing, when analysis is paused. */
export const AiBudgetPausedNotice: React.FC = () => {
  const { t } = useI18n();
  const [budget, setBudget] = useState<AiBudget | null>(null);
  useEffect(() => {
    getAiBudget().then(setBudget).catch(() => setBudget(null));
  }, []);
  if (!budget?.paused) return null;
  return (
    <div role="status" className="flex gap-2 rounded-xl border border-red-200 bg-red-50 p-3 text-sm text-red-800 dark:border-red-900 dark:bg-red-950/40 dark:text-red-200">
      <PauseCircle className="mt-0.5 h-4 w-4 shrink-0" />
      <div>
        <p className="font-medium">{t('AI analysis is paused')}</p>
        <p className="mt-0.5 text-xs">
          {t('This month\'s AI limit is reached. {count} items will be analyzed when you raise the limit in Settings or a new month starts.', {
            count: budget.paused_items,
          })}
        </p>
      </div>
    </div>
  );
};
