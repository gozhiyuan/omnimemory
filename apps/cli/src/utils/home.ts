import { existsSync, readdirSync, readFileSync, statSync } from "fs";
import { join } from "path";

export interface BackupSummary {
  path: string;
  createdAt: Date;
  complete: boolean;
}

/** docker compose arguments for the standalone home profile. */
export function composeArgs(repoRoot: string, envFile: string, projectName = "omnimemory-home"): string[] {
  return ["compose", "--env-file", envFile, "--project-name", projectName, "-f", join(repoRoot, "compose.home.yml")];
}

/** Newest backup under the backup directory, or undefined when none exist. */
export function newestBackup(backupRoot: string): BackupSummary | undefined {
  if (!existsSync(backupRoot)) return undefined;
  const entries = readdirSync(backupRoot)
    .filter((name) => name.startsWith("omnimemory-"))
    .map((name) => join(backupRoot, name))
    .filter((path) => statSync(path).isDirectory())
    .map((path) => {
      const manifest = join(path, "manifest.json");
      const complete = existsSync(manifest) && !existsSync(join(path, ".incomplete"));
      let createdAt = statSync(path).mtime;
      if (complete) {
        try {
          createdAt = new Date(JSON.parse(readFileSync(manifest, "utf-8")).created_at);
        } catch {
          // fall back to the directory time
        }
      }
      return { path, createdAt, complete };
    })
    .sort((a, b) => b.createdAt.getTime() - a.createdAt.getTime());
  return entries.find((entry) => entry.complete) ?? entries[0];
}

export function backupAgeHours(summary: BackupSummary | undefined, now = new Date()): number | undefined {
  return summary ? (now.getTime() - summary.createdAt.getTime()) / 3_600_000 : undefined;
}
