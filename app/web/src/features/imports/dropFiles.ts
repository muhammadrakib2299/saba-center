/**
 * Helper for reading dropped or picked files/folders on the Imports page.
 *
 * Preserves relative paths inside dropped or picked folders (`webkitRelativePath` or
 * `FileSystemEntry.fullPath`) so two subfolders holding the same phone stem never collide,
 * and classifies the selection into the right upload path (`zip`, `files`, or `bundle`).
 */

export type UploadEntry = {
  file: File;
  path: string;
};

export type ClassifiedUpload =
  | { kind: "empty"; ignored: number }
  | { kind: "zip"; zip: File; totalBytes: number; ignored: number }
  | { kind: "files"; entries: UploadEntry[]; totalBytes: number; ignored: number }
  | { kind: "bundle"; files: File[]; totalBytes: number; ignored: number };

const NOISE = new Set([".ds_store", "thumbs.db", "desktop.ini"]);

export function isAccountFileName(name: string): boolean {
  const base = name.split(/[\\/]/).pop() ?? name;
  const lower = base.toLowerCase();
  if (!lower || lower.startsWith(".") || NOISE.has(lower)) return false;
  return lower.endsWith(".session") || lower.endsWith(".json");
}

export function isZipFileName(name: string): boolean {
  const base = name.split(/[\\/]/).pop() ?? name;
  const lower = base.toLowerCase();
  return Boolean(lower) && !lower.startsWith(".") && lower.endsWith(".zip");
}

export function cleanRelativePath(rawPath: string | undefined, fallbackName: string): string {
  const chosen = (rawPath && rawPath.trim()) || fallbackName;
  return chosen.replace(/\\/g, "/").replace(/^\/+/, "");
}

export function entriesFromFileList(files: ArrayLike<File> | Iterable<File>): UploadEntry[] {
  const list = Array.from(files);
  return list.map((file) => {
    const rel = (file as File & { webkitRelativePath?: string }).webkitRelativePath;
    return {
      file,
      path: cleanRelativePath(rel, file.name),
    };
  });
}

export function classifyUploadEntries(entries: UploadEntry[]): ClassifiedUpload {
  const zips: File[] = [];
  const accountEntries: UploadEntry[] = [];
  let ignored = 0;

  for (const entry of entries) {
    const name = entry.file.name;
    if (isZipFileName(name)) {
      zips.push(entry.file);
    } else if (isAccountFileName(name)) {
      accountEntries.push({
        file: entry.file,
        path: cleanRelativePath(entry.path, entry.file.name),
      });
    } else {
      ignored += 1;
    }
  }

  if (zips.length === 0 && accountEntries.length === 0) {
    return { kind: "empty", ignored };
  }

  if (zips.length === 1 && accountEntries.length === 0) {
    return {
      kind: "zip",
      zip: zips[0],
      totalBytes: zips[0].size,
      ignored,
    };
  }

  if (zips.length === 0) {
    const sorted = [...accountEntries].sort((a, b) => (a.path < b.path ? -1 : a.path > b.path ? 1 : 0));
    const totalBytes = sorted.reduce((sum, item) => sum + item.file.size, 0);
    return {
      kind: "files",
      entries: sorted,
      totalBytes,
      ignored,
    };
  }

  // Multiple ZIPs, or ZIPs mixed with loose account files: send through `/imports/upload`
  // which bundles multiple ZIP archives under distinct folders.
  const combined = [...zips, ...accountEntries.map((e) => e.file)];
  const totalBytes = combined.reduce((sum, f) => sum + f.size, 0);
  return {
    kind: "bundle",
    files: combined,
    totalBytes,
    ignored,
  };
}

type WebkitEntry = {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  fullPath: string;
  file?: (ok: (file: File) => void, err?: () => void) => void;
  createReader?: () => {
    readEntries: (ok: (entries: WebkitEntry[]) => void, err?: () => void) => void;
  };
};

function walkEntry(entry: WebkitEntry, out: UploadEntry[]): Promise<void> {
  return new Promise((resolve) => {
    if (entry.isFile && entry.file) {
      entry.file(
        (file) => {
          out.push({
            file,
            path: cleanRelativePath(entry.fullPath, file.name),
          });
          resolve();
        },
        () => resolve(),
      );
      return;
    }
    if (entry.isDirectory && entry.createReader) {
      const reader = entry.createReader();
      const readBatch = () => {
        reader.readEntries(
          (batch) => {
            if (!batch.length) {
              resolve();
              return;
            }
            void Promise.all(batch.map((child) => walkEntry(child, out))).then(readBatch);
          },
          () => resolve(),
        );
      };
      readBatch();
      return;
    }
    resolve();
  });
}

/**
 * Extract all files from a `DataTransfer`, walking any dropped directory trees recursively.
 */
export async function readDroppedEntries(dataTransfer: DataTransfer | null): Promise<UploadEntry[]> {
  if (!dataTransfer) return [];
  const items = dataTransfer.items;
  if (items && items.length > 0) {
    const webkitEntries: WebkitEntry[] = [];
    for (let i = 0; i < items.length; i += 1) {
      const item = items[i] as DataTransferItem & { webkitGetAsEntry?: () => WebkitEntry | null };
      if (typeof item.webkitGetAsEntry === "function") {
        const entry = item.webkitGetAsEntry();
        if (entry) webkitEntries.push(entry);
      }
    }
    if (webkitEntries.length > 0) {
      const out: UploadEntry[] = [];
      await Promise.all(webkitEntries.map((entry) => walkEntry(entry, out)));
      return out;
    }
  }
  return entriesFromFileList(dataTransfer.files ?? []);
}
