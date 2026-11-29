import { useMemo } from 'react';
import { useSettings } from '../contexts/SettingsContext';
import { createPluralTranslator, createTranslator, resolveLocale } from './core';

export const useI18n = () => {
  const { settings } = useSettings();
  const language = settings.profile.language;
  const t = useMemo(() => createTranslator(language), [language]);
  const tn = useMemo(() => createPluralTranslator(language), [language]);
  const locale = resolveLocale(language);

  return { t, tn, language, locale };
};
