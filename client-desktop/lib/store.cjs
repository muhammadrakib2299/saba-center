"use strict";
/**
 * What this app keeps between starts: its installation key and its sign-in, in one file in its
 * own folder, encrypted with the protection Windows gives this user's own data (Electron's
 * `safeStorage`, DPAPI). Another Windows user of the PC, or someone with only the file, cannot
 * read it.
 *
 * Where that protection is not available, nothing is written: the key and the sign-in live
 * while the app runs, and the person signs in again next time.
 */

const fs = require("node:fs/promises");
const path = require("node:path");

const FILE = "state.bin";

class Store {
  /** `protect(text) -> Buffer` and `unprotect(Buffer) -> text`, or none (memory only). */
  constructor({ folder, protect = null, unprotect = null }) {
    this.folder = folder;
    this.protect = protect;
    this.unprotect = unprotect;
    this.memory = {};
  }

  get kept() {
    return Boolean(this.protect && this.unprotect);
  }

  async load() {
    if (!this.kept) return { ...this.memory };
    try {
      const sealed = await fs.readFile(path.join(this.folder, FILE));
      const value = JSON.parse(this.unprotect(sealed));
      this.memory = value && typeof value === "object" ? value : {};
    } catch {
      this.memory = {}; // none yet, or written by another Windows user: start afresh
    }
    return { ...this.memory };
  }

  async save(changes) {
    this.memory = { ...this.memory, ...changes };
    for (const [name, value] of Object.entries(this.memory)) if (value === null || value === undefined) delete this.memory[name];
    if (!this.kept) return;
    await fs.mkdir(this.folder, { recursive: true });
    const target = path.join(this.folder, FILE);
    const temp = `${target}.tmp`;
    await fs.writeFile(temp, this.protect(JSON.stringify(this.memory)));
    await fs.rename(temp, target);
  }
}

module.exports = { Store };
