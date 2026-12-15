#!/usr/bin/env node
"use strict";

const { spawnSync } = require("child_process");

const args = process.argv.slice(2);

function hasCommand(cmd, probeArgs = ["--version"]) {
  const res = spawnSync(cmd, probeArgs, { stdio: "ignore", shell: false });
  return !res.error && res.status === 0;
}

function run(cmd, cmdArgs) {
  const res = spawnSync(cmd, cmdArgs, { stdio: "inherit", shell: false });
  if (res.error) {
    return null;
  }
  return typeof res.status === "number" ? res.status : 1;
}

function main() {
  if (hasCommand("sth", ["--help"])) {
    process.exit(run("sth", args));
  }
  if (hasCommand("token-harness", ["--help"])) {
    process.exit(run("token-harness", args));
  }
  if (hasCommand("uvx", ["--version"])) {
    process.exit(run("uvx", ["--from", "save-token-harness", "sth", ...args]));
  }
  for (const py of ["python3", "python"]) {
    if (hasCommand(py, ["-c", "import token_harness"])) {
      process.exit(run(py, ["-m", "token_harness", ...args]));
    }
  }

  console.error(
    "save-token-harness requires Python 3.10+ with either:\n" +
      "  1) pipx install save-token-harness  (or pip install save-token-harness)\n" +
      "  2) uv / uvx installed for zero-setup execution."
  );
  process.exit(1);
}

main();
