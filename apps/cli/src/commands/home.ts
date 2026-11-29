import chalk from "chalk";
import { execa } from "execa";
import { resolve } from "path";
import { readEnvFile } from "../utils/env.js";
import { backupAgeHours, composeArgs, newestBackup } from "../utils/home.js";
import { getRepoRoot } from "../utils/paths.js";

interface HomeOptions {
  envFile?: string;
}

function context(options: HomeOptions) {
  const root = getRepoRoot();
  const envFile = resolve(options.envFile ?? ".env.home");
  return { root, envFile, env: readEnvFile(envFile), compose: composeArgs(root, envFile) };
}

async function run(args: string[], cwd: string): Promise<number> {
  const result = await execa("docker", args, { cwd, stdio: "inherit", reject: false });
  return result.exitCode ?? 1;
}

async function preflight(root: string, envFile: string): Promise<boolean> {
  const result = await execa("python3", ["-c",
    "import sys; sys.path.insert(0, 'scripts'); from home_preflight import check; check(__import__('pathlib').Path(sys.argv[1]))",
    envFile], { cwd: root, reject: false });
  if (result.exitCode !== 0) {
    console.log(chalk.red(`  Preflight failed: ${(result.stderr || result.stdout).trim().split("\n").pop()}`));
    return false;
  }
  console.log(chalk.green("  Preflight passed (disk identity, capacity, configuration)"));
  return true;
}

const writerServices = ["gateway", "api", "worker", "beat"];

async function runningWriters(root: string, compose: string[]): Promise<string[]> {
  const result = await execa("docker", [...compose, "ps", "--status", "running", "--services"], { cwd: root });
  const running = new Set(result.stdout.split(/\s+/));
  return writerServices.filter((service) => running.has(service));
}

async function offlineBackup(
  root: string, compose: string[], { allowSameDisk = false, resumeOnSuccess = true } = {},
): Promise<number> {
  // Build only the operator image first so the new backup command can read the old database.
  if (await run([...compose, "--profile", "ops", "build", "backup"], root) !== 0) return 1;
  const running = await runningWriters(root, compose);
  let backupCode = 1;
  let restartCode = 0;
  try {
    if (!running.length || await run([...compose, "stop", ...running], root) === 0) {
      const args = [...compose, "--profile", "ops", "run", "--rm", "backup", "create",
        "--offline", "--media-dir", "/media-check"];
      if (allowSameDisk) args.push("--allow-same-disk");
      backupCode = await run(args, root);
    }
  } finally {
    if (running.length && (backupCode !== 0 || resumeOnSuccess)) {
      restartCode = await run([...compose, "start", ...running], root);
    }
  }
  return backupCode || restartCode;
}

export async function homeBackup(options: HomeOptions & { allowSameDisk?: boolean }): Promise<void> {
  const { root, envFile, compose } = context(options);
  if (!(await preflight(root, envFile))) process.exit(1);
  process.exit(await offlineBackup(root, compose, { allowSameDisk: options.allowSameDisk }));
}

export async function homeVerify(path: string, options: HomeOptions): Promise<void> {
  const { root, compose } = context(options);
  process.exit(await run([...compose, "--profile", "ops", "run", "--rm", "backup", "verify", path], root));
}

export async function homeRestore(path: string, options: HomeOptions & { reconcileWith?: string[] }): Promise<void> {
  const { root, envFile, compose } = context(options);
  if (!(await preflight(root, envFile))) process.exit(1);
  if ((await runningWriters(root, compose)).length) {
    console.log(chalk.red("  Stop gateway, API, worker and beat before restoring into an empty project."));
    process.exit(1);
  }
  if (await run([...compose, "--profile", "ops", "build", "backup"], root) !== 0) process.exit(1);
  if (await run([...compose, "up", "-d", "postgres", "rustfs", "qdrant"], root) !== 0) process.exit(1);
  if (await run([...compose, "run", "--rm", "storage-init"], root) !== 0) process.exit(1);
  const args = [...compose, "--profile", "ops", "run", "--rm", "backup", "restore", path];
  for (const tombstones of options.reconcileWith ?? []) args.push("--reconcile-with", tombstones);
  const code = await run(args, root);
  if (code === 0) {
    console.log(chalk.yellow("  Rebuilding the vector index from the restored database..."));
    process.exit(await run([...compose, "run", "--no-deps", "--rm", "--entrypoint", "/app/.venv/bin/python", "api",
      "-m", "app.scripts.reindex_context_embeddings"], root));
  }
  process.exit(code);
}

export async function homeDoctor(options: HomeOptions): Promise<void> {
  const { root, envFile, env, compose } = context(options);
  console.log(chalk.blue.bold("\n  OmniMemory home doctor\n"));
  let healthy = await preflight(root, envFile);
  const ps = await execa("docker", [...compose, "ps", "--format", "json"], { cwd: root, reject: false });
  if (ps.exitCode !== 0) {
    console.log(chalk.red("  Docker Compose is not reachable"));
    healthy = false;
  } else {
    const rows = ps.stdout.trim().split("\n").filter(Boolean).map((line) => JSON.parse(line));
    for (const row of rows) {
      const ok = row.State === "running" && (!row.Health || row.Health === "healthy");
      healthy &&= ok || row.Service === "backup";
      console.log(`  ${ok ? chalk.green("●") : chalk.yellow("●")} ${String(row.Service).padEnd(14)} ${row.State}${row.Health ? ` (${row.Health})` : ""}`);
    }
  }
  const port = env.OMNI_HTTP_PORT || "8080";
  try {
    const response = await fetch(`http://127.0.0.1:${port}/api/health`);
    console.log(response.ok ? chalk.green(`  Gateway health OK on 127.0.0.1:${port}`) : chalk.yellow(`  Gateway health returned ${response.status}`));
    healthy &&= response.ok;
  } catch {
    console.log(chalk.yellow(`  Gateway not reachable on 127.0.0.1:${port}`));
    healthy = false;
  }
  const latest = newestBackup(env.OMNI_BACKUP_DIRECTORY ?? "");
  const age = backupAgeHours(latest);
  if (age === undefined) {
    console.log(chalk.red("  No backup found; run `omni home backup`"));
    healthy = false;
  } else if (!latest!.complete) {
    console.log(chalk.red(`  Latest backup is incomplete: ${latest!.path}`));
    healthy = false;
  } else {
    const fresh = age < 26;
    console.log((fresh ? chalk.green : chalk.yellow)(`  Latest backup ${age.toFixed(1)} h old: ${latest!.path}`));
    healthy &&= fresh;
  }
  if (env.AUTH_ENABLED === "false") {
    console.log(chalk.red("  AUTH_ENABLED=false is not allowed for a home deployment"));
    healthy = false;
  }
  console.log();
  process.exit(healthy ? 0 : 1);
}

export async function homeUpgrade(options: HomeOptions & { skipBackup?: boolean }): Promise<void> {
  const { root, envFile, compose } = context(options);
  if (!(await preflight(root, envFile))) process.exit(1);
  if ((await run([...compose, "build"], root)) !== 0) process.exit(1);
  if (!options.skipBackup) {
    console.log(chalk.blue("  Taking a backup before upgrading..."));
    if (await offlineBackup(root, compose, { resumeOnSuccess: false }) !== 0) {
      console.log(chalk.red("  Backup failed. Upgrade cancelled."));
      process.exit(1);
    }
  }
  // The migrate job runs before the API starts; a failed migration stops the upgrade.
  process.exit(await run([...compose, "up", "-d"], root));
}
