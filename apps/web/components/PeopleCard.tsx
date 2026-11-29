import React, { useCallback, useEffect, useId, useState } from 'react';
import { Users } from 'lucide-react';
import { useI18n } from '../i18n/useI18n';
import { createPerson, deletePerson, listPeople, Person, readableError, splitList, updatePerson } from '../services/corrections';

const errorText = readableError;

interface Draft {
  label: string;
  aliases: string;
  note: string;
}

const emptyDraft: Draft = { label: '', aliases: '', note: '' };

const PersonForm: React.FC<{
  initial: Draft;
  submitLabel: string;
  onSubmit: (draft: Draft) => Promise<void>;
  onCancel?: () => void;
}> = ({ initial, submitLabel, onSubmit, onCancel }) => {
  const { t } = useI18n();
  const ids = { label: useId(), aliases: useId(), note: useId() };
  const [draft, setDraft] = useState(initial);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const submit = async (event: React.FormEvent) => {
    event.preventDefault();
    setSaving(true);
    setError(null);
    try {
      await onSubmit(draft);
      setDraft(initial);
    } catch (err) {
      setError(errorText(err, t('Could not save this person.')));
    } finally {
      setSaving(false);
    }
  };

  const field = 'mt-1 w-full rounded-lg border border-slate-200 bg-white px-3 py-2 text-sm dark:border-slate-700 dark:bg-slate-950';
  return (
    <form onSubmit={(event) => void submit(event)} className="space-y-2">
      <div className="grid gap-2 sm:grid-cols-2">
        <div>
          <label htmlFor={ids.label} className="block text-xs font-medium text-slate-600 dark:text-slate-300">{t('Name')}</label>
          <input id={ids.label} value={draft.label} onChange={(e) => setDraft({ ...draft, label: e.target.value })} className={field} />
        </div>
        <div>
          <label htmlFor={ids.aliases} className="block text-xs font-medium text-slate-600 dark:text-slate-300">
            {t('Other names (comma separated)')}
          </label>
          <input id={ids.aliases} value={draft.aliases} onChange={(e) => setDraft({ ...draft, aliases: e.target.value })} className={field} />
        </div>
      </div>
      <div>
        <label htmlFor={ids.note} className="block text-xs font-medium text-slate-600 dark:text-slate-300">{t('Note')}</label>
        <input id={ids.note} value={draft.note} onChange={(e) => setDraft({ ...draft, note: e.target.value })} className={field} />
      </div>
      {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving || !draft.label.trim()}
          className="rounded-lg bg-primary-600 px-3 py-2 text-sm font-medium text-white disabled:opacity-50"
        >
          {saving ? t('Saving...') : submitLabel}
        </button>
        {onCancel && (
          <button type="button" onClick={onCancel} className="rounded-lg border border-slate-200 px-3 py-2 text-sm text-slate-700 dark:border-slate-700 dark:text-slate-200">
            {t('Cancel')}
          </button>
        )}
      </div>
    </form>
  );
};

const toInput = (draft: Draft) => ({ label: draft.label.trim(), aliases: splitList(draft.aliases), note: draft.note.trim() || null });

/** The people the owner names in memories, with the other names they go by. Private to the owner. */
export const PeopleCard: React.FC = () => {
  const { t } = useI18n();
  const headingId = useId();
  const [people, setPeople] = useState<Person[] | null>(null);
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setPeople(await listPeople());
      setError(null);
    } catch (err) {
      setError(errorText(err, t('Unable to load people.')));
    }
  }, [t]);

  useEffect(() => {
    void load();
  }, [load]);

  const remove = async (person: Person) => {
    if (!window.confirm(t('Remove {name}? Memories are kept; only this name list changes.', { name: person.label }))) return;
    try {
      setPeople(await deletePerson(person.person_id));
    } catch (err) {
      setError(errorText(err, t('Could not remove this person.')));
    }
  };

  return (
    <section
      aria-labelledby={headingId}
      className="rounded-2xl border border-white/70 bg-white/80 p-6 shadow-sm backdrop-blur dark:border-slate-800 dark:bg-slate-900/60"
    >
      <div className="flex items-start gap-3">
        <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-primary-50 text-primary-600 dark:bg-slate-800 dark:text-primary-300">
          <Users size={18} />
        </div>
        <div className="min-w-0">
          <h3 id={headingId} className="text-lg font-semibold text-slate-900 dark:text-slate-100">{t('People')}</h3>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {t('Names you use for family and friends, so search and assistants know “Mom” and “妈妈” are the same person. Only you see this list.')}
          </p>
        </div>
      </div>

      <div className="mt-4 space-y-4">
        {error && <p className="text-sm text-red-600">{error}</p>}
        {people && people.length === 0 && <p className="text-xs text-slate-500">{t('No people added yet.')}</p>}
        {people && people.length > 0 && (
          <ul className="divide-y divide-slate-100 dark:divide-slate-800">
            {people.map((person) => (
              <li key={person.person_id} className="py-2" aria-label={person.label}>
                {editing === person.person_id ? (
                  <PersonForm
                    initial={{ label: person.label, aliases: person.aliases.join(', '), note: person.note ?? '' }}
                    submitLabel={t('Save')}
                    onCancel={() => setEditing(null)}
                    onSubmit={async (draft) => {
                      const saved = await updatePerson(person.person_id, toInput(draft));
                      setPeople((list) => (list ?? []).map((p) => (p.person_id === saved.person_id ? saved : p)));
                      setEditing(null);
                    }}
                  />
                ) : (
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-slate-800 dark:text-slate-100">{person.label}</p>
                      {person.aliases.length > 0 && (
                        <p className="text-xs text-slate-500">{t('Also: {names}', { names: person.aliases.join(', ') })}</p>
                      )}
                      {person.note && <p className="text-xs text-slate-400">{person.note}</p>}
                    </div>
                    <div className="flex gap-2 text-xs">
                      <button type="button" onClick={() => setEditing(person.person_id)} className="text-primary-600 hover:underline">
                        {t('Edit')}
                      </button>
                      <button type="button" onClick={() => void remove(person)} className="text-slate-500 hover:text-red-600 hover:underline">
                        {t('Remove')}
                      </button>
                    </div>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
        {people && (
          <div className="rounded-xl border border-dashed border-slate-200 p-3 dark:border-slate-700">
            <p className="mb-2 text-xs font-medium text-slate-600 dark:text-slate-300">{t('Add a person')}</p>
            <PersonForm
              initial={emptyDraft}
              submitLabel={t('Add person')}
              onSubmit={async (draft) => {
                const saved = await createPerson(toInput(draft));
                setPeople((list) => [...(list ?? []), saved].sort((a, b) => a.label.localeCompare(b.label)));
              }}
            />
          </div>
        )}
      </div>
    </section>
  );
};
