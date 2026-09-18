#!/usr/bin/env node
// Builds the sync-only package that design-sync converts for Claude Design.
//
//   dist/types/**     declarations for index.ts and every component file it reaches, from
//                     the app's own TypeScript and the app's own compiler options
//   dist/ledger.css   the app's own src/styles.css, compiled by the app's own Tailwind
//
// Nothing here is a second copy of the design. The stylesheet is compiled from the file the
// app ships, by the compiler the app ships with, against every class the app's source and
// the previews use, plus the safelist below, so a design built from these components can lay
// itself out in the same vocabulary. The @font-face rules are taken out: design-sync ships the
// same IBM Plex files itself (cfg.extraFonts), and a face pointing into node_modules would
// resolve nowhere once uploaded.
//
// Run from anywhere: `node app/web/.design-sync/package/build.mjs`.

import { execFileSync } from "node:child_process";
import { mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";

import { compile, optimize } from "@tailwindcss/node";
import { Scanner } from "@tailwindcss/oxide";

const HERE = dirname(fileURLToPath(import.meta.url));
const WEB = resolve(HERE, "..", "..");
const DIST = join(HERE, "dist");
const PREVIEWS = resolve(HERE, "..", "previews");

rmSync(DIST, { recursive: true, force: true });
mkdirSync(DIST, { recursive: true });
mkdirSync(PREVIEWS, { recursive: true });

/* ------------------------------------------------------------------- types */

execFileSync(
  process.execPath,
  [join(WEB, "node_modules", "typescript", "bin", "tsc"), "-p", join(HERE, "tsconfig.json")],
  { stdio: "inherit" },
);
console.error("  types: dist/types/");

/* -------------------------------------------------------------- stylesheet */

/** Utilities a design may need for its own layout glue that the app's source happens not to
 *  use yet. Token colours in every role, the spacing scale, flex and grid, the app's own type
 *  and radius steps. Kept to families; nothing here invents a value the app does not have. */
function safelist() {
  const out = [];
  const colours = [
    "app", "surface", "raised", "sunken", "line", "line-strong",
    "ink", "muted", "faint", "inverse",
    "accent", "accent-hover", "accent-soft", "accent-line", "accent-ink",
    "good", "good-soft", "good-ink", "warn", "warn-soft", "warn-ink",
    "bad", "bad-soft", "bad-ink", "info", "info-soft", "neutral", "neutral-soft",
    "rail", "rail-raised", "rail-line", "rail-ink", "rail-muted", "rail-accent",
  ];
  for (const c of colours) {
    for (const p of ["bg", "text", "border", "border-t", "border-b", "border-l", "border-r", "ring", "divide", "fill", "stroke", "outline"]) {
      out.push(`${p}-${c}`);
    }
    for (const p of ["bg", "text", "border"]) out.push(`hover:${p}-${c}`, `group-hover:${p}-${c}`);
  }

  const space = ["0", "px", "0.5", "1", "1.5", "2", "2.5", "3", "3.5", "4", "5", "6", "7", "8", "9", "10", "12", "14", "16", "20", "24"];
  const spaced = ["p", "px", "py", "pt", "pr", "pb", "pl", "m", "mx", "my", "mt", "mr", "mb", "ml", "gap", "gap-x", "gap-y", "space-x", "space-y", "w", "h", "size", "inset", "inset-x", "inset-y", "top", "right", "bottom", "left", "min-w", "min-h", "max-w", "max-h"];
  for (const s of space) for (const p of spaced) out.push(`${p}-${s}`);
  for (const s of ["px", "0.5", "1", "1.5", "2", "3", "4"]) for (const p of ["-mx", "-my", "-mt", "-mr", "-mb", "-ml"]) out.push(`${p}-${s}`);
  for (const p of ["w", "h", "min-w", "min-h", "max-w", "max-h"]) {
    out.push(`${p}-full`, `${p}-auto`, `${p}-fit`, `${p}-min`, `${p}-max`, `${p}-screen`);
  }
  for (const f of ["1/2", "1/3", "2/3", "1/4", "3/4", "1/5", "2/5", "3/5", "4/5"]) out.push(`w-${f}`, `basis-${f}`);
  for (const s of ["xs", "sm", "md", "lg", "xl", "2xl", "3xl", "4xl", "5xl", "6xl", "7xl", "prose", "none"]) out.push(`max-w-${s}`);

  out.push(
    "block", "inline-block", "inline", "flex", "inline-flex", "grid", "inline-grid", "contents", "hidden",
    "flex-row", "flex-row-reverse", "flex-col", "flex-col-reverse", "flex-wrap", "flex-nowrap",
    "flex-1", "flex-auto", "flex-initial", "flex-none", "grow", "grow-0", "shrink", "shrink-0", "basis-0", "basis-full",
    "items-start", "items-center", "items-end", "items-baseline", "items-stretch",
    "justify-start", "justify-center", "justify-end", "justify-between", "justify-around", "justify-evenly",
    "self-start", "self-center", "self-end", "self-stretch", "self-baseline",
    "content-start", "content-center", "content-between", "place-items-center", "place-content-center",
    "order-first", "order-last",
    "static", "relative", "absolute", "fixed", "sticky", "isolate",
    "z-0", "z-10", "z-20", "z-30", "z-40", "z-50",
    "overflow-hidden", "overflow-auto", "overflow-visible", "overflow-scroll",
    "overflow-x-auto", "overflow-y-auto", "overflow-x-hidden", "overflow-y-hidden",
    "truncate", "text-ellipsis", "text-clip", "whitespace-nowrap", "whitespace-normal", "whitespace-pre", "whitespace-pre-wrap", "whitespace-pre-line",
    "break-words", "break-all", "break-normal",
    "line-clamp-1", "line-clamp-2", "line-clamp-3", "line-clamp-4",
    "font-sans", "font-mono", "font-normal", "font-medium", "font-semibold", "font-bold",
    "italic", "not-italic", "uppercase", "lowercase", "capitalize", "normal-case",
    "underline", "no-underline", "line-through", "tabular-nums", "proportional-nums",
    "text-left", "text-center", "text-right", "text-justify",
    "align-top", "align-middle", "align-bottom", "align-baseline",
    "leading-none", "leading-tight", "leading-snug", "leading-normal", "leading-relaxed", "leading-loose",
    "tracking-tighter", "tracking-tight", "tracking-normal", "tracking-wide", "tracking-wider", "tracking-widest",
    "tracking-[-0.01em]", "tracking-[0.04em]", "tracking-[0.06em]", "tracking-[0.08em]",
    "list-none", "list-disc", "list-decimal", "list-inside",
    "border", "border-0", "border-2", "border-t", "border-b", "border-l", "border-r", "border-x", "border-y",
    "border-solid", "border-dashed", "border-dotted", "border-transparent",
    "divide-x", "divide-y", "ring-0", "ring-1", "ring-2", "ring-inset",
    "rounded-none", "rounded-xs", "rounded-sm", "rounded", "rounded-md", "rounded-lg", "rounded-xl", "rounded-2xl", "rounded-full",
    "rounded-t", "rounded-b", "rounded-l", "rounded-r", "rounded-control", "rounded-panel",
    "shadow-none", "shadow-xs", "shadow-sm", "shadow", "shadow-md", "shadow-lg", "shadow-xl", "shadow-2xl",
    "opacity-0", "opacity-25", "opacity-40", "opacity-45", "opacity-50", "opacity-60", "opacity-70", "opacity-80", "opacity-100",
    "group-hover:opacity-100", "hover:opacity-100", "hover:opacity-90", "hover:underline",
    "transition", "transition-colors", "transition-opacity", "transition-transform", "transition-all",
    "duration-100", "duration-150", "duration-200", "duration-300", "ease-out", "ease-in-out",
    "cursor-pointer", "cursor-default", "cursor-not-allowed", "cursor-text",
    "select-none", "select-text", "select-all", "pointer-events-none", "pointer-events-auto",
    "sr-only", "not-sr-only", "visible", "invisible", "outline-none",
    "object-cover", "object-contain", "aspect-square", "aspect-video",
    "animate-spin", "animate-pulse",
    "disabled:opacity-45", "disabled:cursor-not-allowed", "focus-visible:outline-none",
    "h-screen", "w-screen", "min-h-screen", "h-dvh",
  );

  // The app's named type scale (styles.css, §250): every size a component is set in.
  for (const step of ["2xs", "xs", "sm", "base", "md", "lg", "xl", "2xl", "3xl", "4xl", "5xl"]) {
    out.push(`text-${step}`);
  }
  for (const px of ["3", "4", "5", "6", "7", "8", "9", "10", "12"]) out.push(`rounded-[${px}px]`);

  for (const bp of ["sm", "md", "lg", "xl", "2xl"]) {
    for (let n = 1; n <= 12; n++) out.push(`${bp}:grid-cols-${n}`, `${bp}:col-span-${n}`);
    out.push(`${bp}:flex`, `${bp}:grid`, `${bp}:block`, `${bp}:hidden`, `${bp}:flex-row`, `${bp}:flex-col`, `${bp}:items-center`, `${bp}:justify-between`);
    out.push(`max-${bp}:hidden`, `max-${bp}:grid-cols-1`, `max-${bp}:flex-col`);
  }
  for (let n = 1; n <= 12; n++) out.push(`grid-cols-${n}`, `col-span-${n}`, `grid-rows-${n}`, `row-span-${n}`);
  out.push("col-span-full", "row-span-full", "grid-flow-row", "grid-flow-col", "auto-rows-min", "auto-cols-fr");
  return out;
}

const stylesPath = join(WEB, "src", "styles.css");
const compiler = await compile(readFileSync(stylesPath, "utf8"), {
  base: dirname(stylesPath),
  from: stylesPath,
  onDependency: () => {},
});
const scanner = new Scanner({
  sources: [
    { base: join(WEB, "src"), pattern: "**/*", negated: false },
    { base: PREVIEWS, pattern: "**/*", negated: false },
  ],
});
const scanned = scanner.scan();
const candidates = [...new Set([...scanned, ...safelist()])];
let css = compiler.build(candidates);
css = optimize(css, { file: "ledger.css", minify: false }).code;
const faces = (css.match(/@font-face\s*\{[^}]*\}/g) ?? []).length;
css = css.replace(/@font-face\s*\{[^}]*\}\s*/g, "");

writeFileSync(
  join(DIST, "ledger.css"),
  "/* The TG Sell ledger: app/web/src/styles.css compiled by the app's own Tailwind for\n" +
    "   design-sync (app/web/.design-sync/package/build.mjs). IBM Plex ships separately\n" +
    "   in fonts/. Do not edit - rebuild. */\n" +
    css,
);
console.error(
  `  css: dist/ledger.css (${Math.round(css.length / 1024)} KB; ${scanned.length} classes scanned from src/ and previews/, ` +
    `${candidates.length - scanned.length} more from the safelist; ${faces} @font-face rule(s) left to fonts/)`,
);
