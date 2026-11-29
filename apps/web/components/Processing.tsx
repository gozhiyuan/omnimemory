import React, { useCallback, useEffect, useState } from 'react';
import { Activity, RefreshCw } from 'lucide-react';
import { listJobs, ProcessingJob, reprocessItem } from '../services/family';
import { AiBudgetPausedNotice } from './AiBudgetCard';

const secondary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800';

const statusText: Record<ProcessingJob['status'], string> = {
  queued: 'Queued',
  dispatched: 'Waiting for a worker',
  running: 'Processing',
  succeeded: 'Done',
  failed: 'Needs attention',
  cancelled: 'Cancelled',
};

export const Processing: React.FC = () => {
  const [jobs, setJobs] = useState<ProcessingJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      setJobs((await listJobs()).jobs);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not load processing status.');
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const retry = async (itemId: string) => {
    setBusy(itemId);
    try {
      await reprocessItem(itemId);
      await refresh();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not request reprocessing.');
    } finally {
      setBusy(null);
    }
  };

  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4">
      <header className="flex items-center gap-2">
        <Activity size={22} aria-hidden />
        <h1 className="text-xl font-semibold text-slate-900 dark:text-white">Processing</h1>
      </header>
      <p className="text-sm text-slate-600 dark:text-slate-300">
        Uploads are saved before analysis. Analysis retries automatically; items that still fail are listed here.
      </p>
      <AiBudgetPausedNotice />
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700">{error}</p>}
      {jobs.length === 0 ? (
        <p className="text-sm text-slate-600 dark:text-slate-300">Nothing is being processed.</p>
      ) : (
        <ul className="space-y-2">
          {jobs.map((job) => (
            <li key={job.job_id} className="rounded-xl border border-slate-200 bg-white p-3 text-sm dark:border-slate-800 dark:bg-slate-900">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="font-medium">{statusText[job.status]}</span>
                <span className="text-slate-500">{job.attempts} of {job.max_attempts} attempts</span>
              </div>
              {job.last_error && <p className="mt-1 break-words text-red-700 dark:text-red-300">{job.last_error}</p>}
              {job.completed_steps.length > 0 && (
                <p className="mt-1 text-slate-500">Completed: {job.completed_steps.join(', ')}</p>
              )}
              {(job.status === 'failed' || job.status === 'cancelled') && (
                <button type="button" className={`${secondary} mt-2`} disabled={busy === job.source_item_id}
                  onClick={() => void retry(job.source_item_id)}>
                  <RefreshCw size={16} aria-hidden /> Try again
                </button>
              )}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
};
