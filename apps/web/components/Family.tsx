import React, { FormEvent, useCallback, useEffect, useState } from 'react';
import { KeyRound, LockKeyhole, Users } from 'lucide-react';
import {
  createHousehold, createInvitation, getHousehold, Grant, HouseholdView, joinHousehold, leaveOrRemove, listGrants,
  revokeGrant,
} from '../services/family';

const field = 'w-full min-w-0 rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-primary-500 focus:outline-none focus:ring-2 focus:ring-primary-500/20 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100';
const primary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg bg-primary-600 px-4 py-2 text-sm font-medium text-white hover:bg-primary-700 disabled:cursor-not-allowed disabled:opacity-50';
const secondary = 'inline-flex min-h-11 items-center justify-center gap-2 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800';
const card = 'rounded-xl border border-slate-200 bg-white p-4 dark:border-slate-800 dark:bg-slate-900';

const resourceLabel: Record<Grant['resource_type'], string> = {
  source_item: 'Photo or recording',
  processed_context: 'Description or episode',
  text_memory: 'Saved text',
};

const errorText = (error: unknown) => {
  const message = error instanceof Error ? error.message : 'The request failed. Please try again.';
  try {
    const parsed = JSON.parse(message);
    return typeof parsed.detail === 'string' ? parsed.detail : message;
  } catch {
    return message;
  }
};

export const Family: React.FC = () => {
  const [view, setView] = useState<HouseholdView | null>(null);
  const [grants, setGrants] = useState<Grant[]>([]);
  const [name, setName] = useState('');
  const [code, setCode] = useState('');
  const [invitation, setInvitation] = useState<{ code: string; expires_at: string } | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const refresh = useCallback(async () => {
    try {
      const [household, shared] = await Promise.all([getHousehold(), listGrants()]);
      setView(household);
      setGrants(shared);
    } catch (err) {
      setError(errorText(err));
    }
  }, []);

  useEffect(() => { void refresh(); }, [refresh]);

  const run = async (action: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await action();
      await refresh();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
    }
  };

  const onCreate = (event: FormEvent) => {
    event.preventDefault();
    if (name.trim()) void run(() => createHousehold(name.trim()));
  };
  const onJoin = (event: FormEvent) => {
    event.preventDefault();
    if (code.trim()) void run(() => joinHousehold(code.trim()));
  };

  const household = view?.household ?? null;
  return (
    <div className="mx-auto max-w-3xl space-y-4 p-4">
      <header className="flex items-center gap-2">
        <Users size={22} aria-hidden />
        <h1 className="text-xl font-semibold text-slate-900 dark:text-white">Family</h1>
      </header>
      <p className="flex items-start gap-2 text-sm text-slate-600 dark:text-slate-300">
        <LockKeyhole size={16} className="mt-0.5 shrink-0" aria-hidden />
        <span>Your library is private. Nothing is shared until you share it, and you can stop sharing at any time.</span>
      </p>
      {error && <p role="alert" className="rounded-lg bg-red-50 p-3 text-sm text-red-700 dark:bg-red-950 dark:text-red-200">{error}</p>}

      {view && !household && (
        <div className="grid gap-4 sm:grid-cols-2">
          <form onSubmit={onCreate} className={`${card} space-y-3`}>
            <h2 className="font-medium text-slate-900 dark:text-white">Start a household</h2>
            <label className="block space-y-1 text-sm">
              <span>Household name</span>
              <input className={field} value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
            </label>
            <button type="submit" className={primary} disabled={busy || !name.trim()}>Create household</button>
          </form>
          <form onSubmit={onJoin} className={`${card} space-y-3`}>
            <h2 className="font-medium text-slate-900 dark:text-white">Join with an invitation</h2>
            <label className="block space-y-1 text-sm">
              <span>Invitation code</span>
              <input className={field} value={code} onChange={(e) => setCode(e.target.value)} autoComplete="off" />
            </label>
            <button type="submit" className={secondary} disabled={busy || !code.trim()}>Join household</button>
          </form>
        </div>
      )}

      {household && (
        <section className={`${card} space-y-3`}>
          <h2 className="font-medium text-slate-900 dark:text-white">{household.name}</h2>
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {view!.members.map((member) => (
              <li key={member.user_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                <span>{member.display_name || 'Member'} <span className="text-slate-500">({member.role})</span></span>
              </li>
            ))}
          </ul>
          {household.role === 'admin' && (
            <div className="space-y-2">
              <button type="button" className={secondary} disabled={busy}
                onClick={() => void run(async () => setInvitation(await createInvitation()))}>
                <KeyRound size={16} aria-hidden /> Create invitation
              </button>
              {invitation && (
                <p className="break-all rounded-lg bg-slate-100 p-3 text-sm dark:bg-slate-800">
                  <code>{invitation.code}</code>
                  <span className="mt-1 block text-slate-600 dark:text-slate-300">
                    Share this code privately. It works once and expires {new Date(invitation.expires_at).toLocaleDateString()}.
                  </span>
                </p>
              )}
            </div>
          )}
        </section>
      )}

      {household && (
        <section className={`${card} space-y-3`}>
          <h2 className="font-medium text-slate-900 dark:text-white">What I share</h2>
          {grants.length === 0 ? (
            <p className="text-sm text-slate-600 dark:text-slate-300">
              You are not sharing anything. Share a photo, recording, or saved text from its detail view.
            </p>
          ) : (
            <ul className="divide-y divide-slate-100 dark:divide-slate-800">
              {grants.map((grant) => (
                <li key={grant.grant_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                  <span>{resourceLabel[grant.resource_type]} · shared {new Date(grant.created_at).toLocaleDateString()}</span>
                  <button type="button" className={secondary} disabled={busy}
                    onClick={() => void run(() => revokeGrant(grant.grant_id))}>Stop sharing</button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {household && view && (
        <button type="button" className={secondary} disabled={busy}
          onClick={() => {
            const self = view.members.find((m) => m.role === household.role);
            if (self && window.confirm('Leave this household? Records others shared with you will no longer be visible.')) {
              void run(() => leaveOrRemove(self.user_id));
            }
          }}>Leave household</button>
      )}
    </div>
  );
};
