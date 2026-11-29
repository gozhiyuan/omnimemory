import type { EnvConfig } from "./env.js";

const isTrue = (value: string | undefined) => String(value ?? "").trim().toLowerCase() === "true";

/** Mirrors the API default: authentication is on unless explicitly disabled. */
export function authEnabled(env: EnvConfig): boolean {
  const raw = env.AUTH_ENABLED;
  return raw === undefined || raw.trim() === "" ? true : isTrue(raw);
}

/** Auth disabled without the development opt-in makes every API request return 503. */
export function insecureAuthMisconfigured(env: EnvConfig): boolean {
  return !authEnabled(env) && !isTrue(env.ALLOW_INSECURE_DEV_AUTH);
}
