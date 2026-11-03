/**
 * The style gate: colours are tokens, radii are named, nothing pulses, upper case is the stamp's.
 *
 * Scans `src/**` for the things the design system forbids (hex literals, gradients, Tailwind
 * palette names, arbitrary sizes and radii, `animate-pulse`/`animate-ping`, the `uppercase`
 * utility, viewport units, native `title=` tooltips, ad-hoc `rgba(` colours). Files that still
 * fail are listed in `style-gate-allow.txt`; the list only shrinks. An allow-listed file that
 * is missing or already clean fails the gate too, so cleaning a file means removing its line.
 *
 * Run: `npm run gate` (exits 1 on any hit outside the allow-list, or on a stale entry).
 */

import { existsSync, readdirSync, readFileSync } from "node:fs";
import { dirname, extname, join, relative, resolve } from "node:path";
import { fileURLToPath } from "node:url";

const PALETTE_NAMES =
  "slate|gray|zinc|neutral|stone|red|orange|amber|yellow|lime|green|emerald|teal|cyan|sky|blue|indigo|violet|purple|fuchsia|pink|rose";
const UTILITY = "bg|text|border|ring|from|via|to|fill|stroke|shadow|outline|divide|accent|caret|decoration";

export const RULES = [
  { name: "hex", pattern: /#[0-9a-fA-F]{6}\b/, kinds: ["tsx", "ts", "css"] },
  {
    name: "gradient",
    // Usage, not the word: "no gradients anywhere" in a comment is prose.
    pattern: /bg-gradient-|(?:repeating-)?(?:linear|radial|conic)-gradient\(|<(?:linear|radial)Gradient\b/,
    kinds: ["tsx", "ts", "css"],
  },
  {
    name: "palette",
    pattern: new RegExp(
      `\\b(?:${UTILITY})-(?:${PALETTE_NAMES})-\\d{2,3}\\b|\\b(?:white|black)\\/\\d+|\\b(?:${UTILITY})-(?:white|black)\\b`,
    ),
    kinds: ["tsx", "ts"],
  },
  { name: "arbitrary-size", pattern: /\btext-\[\d/, kinds: ["tsx", "ts"] },
  { name: "arbitrary-radius", pattern: /\brounded-\[/, kinds: ["tsx", "ts"] },
  { name: "pulse", pattern: /animate-(?:pulse|ping)\b/, kinds: ["tsx", "ts"] },
  { name: "uppercase", pattern: /\buppercase\b/, kinds: ["tsx", "ts"] },
  { name: "viewport", pattern: /\b[hw]-screen\b/, kinds: ["tsx", "ts"] },
  {
    name: "title",
    // A native lowercase tag carrying `title=`; `Button`, `IconButton`, `MenuItem` and `Pill`
    // take a `title` prop that renders the app's Tooltip, and that is the right way to do it.
    pattern: /<[a-z][a-z0-9]*\b[^>]*\stitle=/,
    kinds: ["tsx"],
  },
  { name: "rgba", pattern: /\brgba?\(/, kinds: ["tsx", "ts"] },
];

/** Every forbidden thing in one file's text. One hit per rule per line. */
export function scan(text, kind) {
  const rules = RULES.filter((rule) => rule.kinds.includes(kind));
  const hits = [];
  let inTokens = false;
  text.split(/\r?\n/).forEach((line, index) => {
    if (kind === "css") {
      // The token blocks are where colour values live; that is their job.
      if (!inTokens && line.trim().startsWith(":root")) inTokens = true;
      if (inTokens) {
        if (line.trim() === "}") inTokens = false;
        return;
      }
    }
    for (const rule of rules) {
      const match = rule.pattern.exec(line);
      if (match) hits.push({ line: index + 1, rule: rule.name, excerpt: line.trim().slice(0, 120) });
    }
  });
  return hits;
}

const KINDS = { ".tsx": "tsx", ".ts": "ts", ".css": "css" };

function walk(dir) {
  return readdirSync(dir, { withFileTypes: true }).flatMap((entry) => {
    const path = join(dir, entry.name);
    if (entry.isDirectory()) return walk(path);
    return KINDS[extname(entry.name)] ? [path] : [];
  });
}

/** The allow-list, one path per line relative to `app/web`, `#` lines ignored. */
export function readAllowList(text) {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line && !line.startsWith("#"));
}

function main() {
  const root = resolve(dirname(fileURLToPath(import.meta.url)), "..");
  const allowPath = join(root, "scripts", "style-gate-allow.txt");
  const allowed = new Set(existsSync(allowPath) ? readAllowList(readFileSync(allowPath, "utf8")) : []);
  const seen = new Set();
  let failures = 0;

  for (const file of walk(join(root, "src"))) {
    const rel = relative(root, file).split("\\").join("/");
    const hits = scan(readFileSync(file, "utf8"), KINDS[extname(file)]);
    if (allowed.has(rel)) {
      seen.add(rel);
      if (hits.length === 0) {
        console.log(`${rel}: clean — remove it from style-gate-allow.txt`);
        failures += 1;
      }
      continue;
    }
    for (const hit of hits) {
      console.log(`${rel}:${hit.line} ${hit.rule} ${hit.excerpt}`);
      failures += 1;
    }
  }
  for (const rel of allowed) {
    if (!seen.has(rel)) {
      console.log(`${rel}: listed in style-gate-allow.txt but not found`);
      failures += 1;
    }
  }
  console.log(failures ? `style gate: ${failures} problem(s)` : `style gate: clean (${allowed.size} file(s) still allow-listed)`);
  process.exit(failures ? 1 : 0);
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
