import { apiGet, apiPut } from './api';

export type AiBudgetStep = { step: string; model: string; events: number; cost_usd: number };

export type AiBudget = {
  month_start: string;
  budget_usd: number | null;
  spent_usd: number;
  paused: boolean;
  paused_items: number;
  by_step: AiBudgetStep[];
};

export const getAiBudget = () => apiGet<AiBudget>('/settings/ai-budget');

/** Set this person's monthly limit in USD; null removes it. */
export const setAiBudget = (budgetUsd: number | null) =>
  apiPut<AiBudget>('/settings/ai-budget', { budget_usd: budgetUsd });

/** Share of the limit used, 0-100; null when there is no limit. */
export const budgetPercent = (budget: AiBudget) =>
  budget.budget_usd ? Math.min(100, Math.round((100 * budget.spent_usd) / budget.budget_usd)) : null;

export const APPROACHING_PERCENT = 80;
