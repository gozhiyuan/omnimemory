import React, { useState } from 'react';
import { Users } from 'lucide-react';
import { Grant, shareWithHousehold } from '../services/family';

/** Explicitly share one record with the household; nothing is shared implicitly. */
export const ShareButton: React.FC<{ resourceType: Grant['resource_type']; resourceId: string }> = ({ resourceType, resourceId }) => {
  const [state, setState] = useState<'idle' | 'saving' | 'shared' | 'error'>('idle');
  const [message, setMessage] = useState('');
  const share = async () => {
    setState('saving');
    try {
      await shareWithHousehold(resourceType, resourceId);
      setState('shared');
      setMessage('Shared with your household');
    } catch (error) {
      let detail = error instanceof Error ? error.message : 'Could not share';
      try { detail = JSON.parse(detail).detail ?? detail; } catch { /* plain message */ }
      setState('error');
      setMessage(detail);
    }
  };
  return (
    <span className="inline-flex flex-wrap items-center gap-2">
      <button type="button" onClick={() => void share()} disabled={state === 'saving' || state === 'shared'}
        className="inline-flex items-center gap-1 rounded-full border border-slate-200 px-3 py-1.5 text-xs text-slate-600 hover:bg-slate-50 disabled:opacity-60">
        <Users className="h-3.5 w-3.5" aria-hidden />
        {state === 'shared' ? 'Shared' : 'Share with household'}
      </button>
      {message && <span role="status" className={`text-xs ${state === 'error' ? 'text-red-600' : 'text-slate-500'}`}>{message}</span>}
    </span>
  );
};
