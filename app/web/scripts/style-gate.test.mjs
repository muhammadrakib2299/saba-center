import assert from "node:assert/strict";
import { test } from "node:test";

import { scan } from "./style-gate.mjs";

test("flags a hex literal, a gradient, a palette name, an arbitrary size and radius, upper case, viewport units and a native title", () => {
  const hits = scan(`<div className="bg-[#00e5ff] bg-gradient-to-r text-emerald-400 text-[9px] rounded-[7px] uppercase h-screen" title="x">`, "tsx");
  assert.deepEqual(
    hits.map((h) => h.rule).sort(),
    ["arbitrary-radius", "arbitrary-size", "gradient", "hex", "palette", "title", "uppercase", "viewport"].sort(),
  );
});

test("does not flag token classes or the stamp class", () => {
  assert.deepEqual(scan(`<span className="stamp bg-good-soft text-good rounded-control">`, "tsx"), []);
});

test("token blocks in css are exempt, other css hex is not", () => {
  assert.deepEqual(scan(`:root {\n  --c-app: #F5F6F8;\n}`, "css"), []);
  assert.equal(scan(`.x { color: #123456; }`, "css")[0].rule, "hex");
});

test("a component's title prop is a tooltip, not a native title", () => {
  assert.deepEqual(scan(`<Button title="Refresh" onClick={go}>`, "tsx"), []);
  assert.deepEqual(scan(`<IconButton title="Copy" />`, "tsx"), []);
  assert.equal(scan(`<span className="x" title="Copy">`, "tsx")[0].rule, "title");
});

test("the word gradient in prose is not a gradient", () => {
  assert.deepEqual(scan(`// flat: no gradients anywhere`, "tsx"), []);
  assert.equal(scan(`background: linear-gradient(90deg, red, blue);`, "css")[0].rule, "gradient");
  assert.equal(scan(`<linearGradient id="g">`, "tsx")[0].rule, "gradient");
});

test("ad-hoc white, black and rgba colours are flagged in tsx", () => {
  assert.equal(scan(`<b className="text-white">`, "tsx")[0].rule, "palette");
  assert.equal(scan(`<b className="bg-black/40">`, "tsx")[0].rule, "palette");
  assert.equal(scan(`style={{ color: "rgba(0,0,0,.4)" }}`, "tsx")[0].rule, "rgba");
});

test("pulse and ping animations are flagged", () => {
  assert.equal(scan(`<i className="animate-pulse">`, "tsx")[0].rule, "pulse");
  assert.equal(scan(`<i className="animate-ping">`, "tsx")[0].rule, "pulse");
});

test("each hit carries its line number", () => {
  const hits = scan(`ok\n<i className="h-screen">`, "tsx");
  assert.equal(hits[0].line, 2);
});
