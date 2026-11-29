#!/usr/bin/env node

import { Command } from "commander";
import { setup } from "./commands/setup.js";
import { start } from "./commands/start.js";
import { stop } from "./commands/stop.js";
import { status } from "./commands/status.js";
import { homeBackup, homeDoctor, homeRestore, homeUpgrade, homeVerify } from "./commands/home.js";

const program = new Command();

program
  .name("omni")
  .description("OmniMemory CLI - Personal memory AI system")
  .version("0.1.0");

program
  .command("setup")
  .description("Interactive setup wizard for first-time configuration")
  .option("-f, --force", "Overwrite existing configuration")
  .option("--skip-infra", "Skip starting Docker infrastructure")
  .action(setup);

program
  .command("start")
  .description("Start all OmniMemory services")
  .option("--no-build", "Skip rebuilding Docker images")
  .option("--no-web", "Skip starting frontend dev server")
  .action(start);

program
  .command("stop")
  .description("Stop all OmniMemory services")
  .option("-v, --volumes", "Remove named volumes (destructive)")
  .action(stop);

program
  .command("status")
  .description("Show status of all services")
  .action(status);

const home = program
  .command("home")
  .description("Operate the standalone home deployment (compose.home.yml)")
  .option("--env-file <path>", "Home environment file", ".env.home");

const homeOpts = (command: Command) => command.optsWithGlobals();

home
  .command("doctor")
  .description("Check disk, services, gateway, auth, and backup freshness")
  .action((_opts, command) => homeDoctor(homeOpts(command)));

home
  .command("backup")
  .description("Write a verified backup to OMNI_BACKUP_DIRECTORY")
  .option("--allow-same-disk", "Permit a backup on the media disk (testing only)")
  .action((_opts, command) => homeBackup(homeOpts(command)));

home
  .command("verify <path>")
  .description("Verify a backup's checksums (path inside the backup service, e.g. /backups/omnimemory-...)")
  .action((path, _opts, command) => homeVerify(path, homeOpts(command)));

home
  .command("restore <path>")
  .description("Restore a backup into an EMPTY environment, then rebuild the vector index")
  .option("--reconcile-with <tombstones...>", "tombstones.jsonl files from newer backups")
  .action((path, _opts, command) => homeRestore(path, homeOpts(command)));

home
  .command("upgrade")
  .description("Preflight, back up, rebuild images, migrate, and restart")
  .option("--skip-backup", "Do not take a pre-upgrade backup (not recommended)")
  .action((_opts, command) => homeUpgrade(homeOpts(command)));

program.parse();
