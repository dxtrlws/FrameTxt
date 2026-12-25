import { existsSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const frontend = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "..");
export const backend = path.resolve(frontend, "..", "backend");

/** The Python with the backend's requirements: FRAMETXT_PYTHON, else backend/.venv, else python3/python. */
export function python() {
  if (process.env.FRAMETXT_PYTHON) return process.env.FRAMETXT_PYTHON;
  for (const p of [path.join(backend, ".venv", "Scripts", "python.exe"), path.join(backend, ".venv", "bin", "python")]) {
    if (existsSync(p)) return p;
  }
  return process.platform === "win32" ? "python" : "python3";
}
