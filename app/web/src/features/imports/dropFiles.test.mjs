import { test } from "node:test";
import assert from "node:assert/strict";

import {
  classifyUploadEntries,
  cleanRelativePath,
  isAccountFileName,
  readDroppedEntries,
} from "./dropFiles.ts";

function fakeFile(name, size = 10, webkitRelativePath = "") {
  return { name, size, webkitRelativePath };
}

test("isAccountFileName accepts .session and .json and rejects dotfiles or OS noise", () => {
  assert.equal(isAccountFileName("8801700000000.session"), true);
  assert.equal(isAccountFileName("8801700000000.JSON"), true);
  assert.equal(isAccountFileName(".hidden.session"), false);
  assert.equal(isAccountFileName("._8801700000000.session"), false);
  assert.equal(isAccountFileName("Thumbs.db"), false);
  assert.equal(isAccountFileName("notes.txt"), false);
});

test("classifyUploadEntries preserves subfolder paths for piece-by-piece folder uploads", () => {
  const entries = [
    { file: fakeFile("8801.json", 120), path: "/batch/US/8801.json" },
    { file: fakeFile("8801.session", 400), path: "\\batch\\BD\\8801.session" },
    { file: fakeFile("readme.txt", 50), path: "batch/readme.txt" },
  ];
  const classified = classifyUploadEntries(entries);
  assert.equal(classified.kind, "files");
  assert.equal(classified.ignored, 1);
  assert.equal(classified.totalBytes, 520);
  assert.deepEqual(
    classified.entries.map((e) => e.path),
    ["batch/BD/8801.session", "batch/US/8801.json"],
  );
});

test("classifyUploadEntries routes a single ZIP to chunked zip upload and reports empty drops", () => {
  const singleZip = classifyUploadEntries([
    { file: fakeFile("accounts.zip", 1024), path: "accounts.zip" },
    { file: fakeFile(".DS_Store", 12), path: ".DS_Store" },
  ]);
  assert.equal(singleZip.kind, "zip");
  assert.equal(singleZip.ignored, 1);
  assert.equal(singleZip.totalBytes, 1024);

  const empty = classifyUploadEntries([
    { file: fakeFile("readme.txt", 10), path: "readme.txt" },
  ]);
  assert.deepEqual(empty, { kind: "empty", ignored: 1 });
});

test("readDroppedEntries walks nested directory trees from webkitGetAsEntry", async () => {
  const sessionFile = fakeFile("8801.session", 256);
  const jsonFile = fakeFile("8801.json", 64);

  const folderEntry = {
    isFile: false,
    isDirectory: true,
    name: "BD",
    fullPath: "/deliveries/BD",
    createReader() {
      let called = false;
      return {
        readEntries(ok) {
          if (called) {
            ok([]);
            return;
          }
          called = true;
          ok([
            {
              isFile: true,
              isDirectory: false,
              name: "8801.session",
              fullPath: "/deliveries/BD/8801.session",
              file: (cb) => cb(sessionFile),
            },
            {
              isFile: true,
              isDirectory: false,
              name: "8801.json",
              fullPath: "/deliveries/BD/8801.json",
              file: (cb) => cb(jsonFile),
            },
          ]);
        },
      };
    },
  };

  const dt = {
    items: [{ webkitGetAsEntry: () => folderEntry }],
    files: [],
  };
  const out = await readDroppedEntries(dt);
  assert.deepEqual(
    out.map((e) => e.path),
    ["deliveries/BD/8801.session", "deliveries/BD/8801.json"],
  );
  assert.equal(cleanRelativePath("\\a\\b\\c.session", "c.session"), "a/b/c.session");
});
