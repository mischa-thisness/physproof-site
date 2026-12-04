#!/usr/bin/env node
// Cross-platform Python launcher for the npm scripts.
//
//   node scripts/py.mjs <script.py> [args...]
//
// The interpreter is called `python3` on stock macOS and most Linux
// distributions, `python` or `py -3` on Windows (where `python3` is often the
// Microsoft Store stub). This picks the first candidate that is a real
// Python 3.9+ and runs the script with it, forwarding arguments, stdio and the
// exit code. Set PYTHON to an interpreter path or command to override.
import { spawn, spawnSync } from "node:child_process";
import { constants } from "node:os";

const MIN_VERSION_CHECK = "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)";

function candidates() {
  const override = (process.env.PYTHON || "").trim();
  if (override) return [[override]];
  return process.platform === "win32"
    ? [["py", "-3"], ["python"], ["python3"]]
    : [["python3"], ["python"]];
}

function works([cmd, ...pre]) {
  const res = spawnSync(cmd, [...pre, "-c", MIN_VERSION_CHECK], { stdio: "ignore", windowsHide: true });
  return !res.error && res.status === 0;
}

const args = process.argv.slice(2);
if (args.length === 0) {
  console.error("usage: node scripts/py.mjs <script.py> [args...]");
  process.exit(2);
}

const found = candidates().find(works);
if (!found) {
  const tried = candidates().map((c) => c.join(" ")).join(", ");
  console.error(`py.mjs: no Python 3.9+ interpreter found (tried: ${tried}). Install Python 3 or set PYTHON=/path/to/python.`);
  process.exit(127);
}

const [cmd, ...pre] = found;
const child = spawn(cmd, [...pre, ...args], { stdio: "inherit", windowsHide: true });
// Ctrl-C reaches the whole console group; let the Python process decide how to exit.
for (const sig of ["SIGINT", "SIGTERM", "SIGHUP"]) {
  process.on(sig, () => {
    if (sig !== "SIGINT") child.kill(sig);
  });
}
child.on("error", (err) => {
  console.error(`py.mjs: could not start ${found.join(" ")}: ${err.message}`);
  process.exit(127);
});
child.on("exit", (code, signal) => {
  // A child killed by a signal exits with the shell convention 128 + signal number.
  process.exit(signal ? 128 + (constants.signals[signal] || 0) : (code ?? 1));
});
