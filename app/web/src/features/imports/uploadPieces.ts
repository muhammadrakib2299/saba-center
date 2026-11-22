import { api, ApiError, type IncomingDeliveryUpload } from "../../api/client";

export type PieceUploadPayload =
  | { kind: "zip"; zip: File; note?: string }
  | { kind: "files"; entries: { file: File; path: string }[]; note?: string };

export type PieceUploadProgress = {
  sentBytes: number;
  totalBytes: number;
  doneFiles: number;
  totalFiles: number;
};

/**
 * Stage a folder or large ZIP in pieces (D198: `/imports/uploads`) so browser uploads on
 * `center.sabamobela.com/imports` preserve subfolder paths and scale past 1,000 files / 32 MB.
 */
export async function uploadImportDeliveryInPieces(
  payload: PieceUploadPayload,
  onProgress?: (progress: PieceUploadProgress) => void,
): Promise<IncomingDeliveryUpload> {
  const opened = await api.openImportUpload({
    kind: payload.kind,
    note: payload.note?.trim() || null,
    filename: payload.kind === "zip" ? payload.zip.name : null,
  });
  const uploadId = opened.upload_id;
  try {
    if (payload.kind === "zip") {
      const zip = payload.zip;
      const chunkBytes = 16 * 1024 * 1024;
      let offset = 0;
      onProgress?.({ sentBytes: 0, totalBytes: zip.size, doneFiles: 0, totalFiles: 1 });
      while (offset < zip.size) {
        const end = Math.min(zip.size, offset + chunkBytes);
        try {
          const res = await api.uploadImportZipChunk(uploadId, offset, zip.slice(offset, end));
          offset = typeof res.received === "number" ? res.received : end;
          onProgress?.({
            sentBytes: offset,
            totalBytes: zip.size,
            doneFiles: offset >= zip.size ? 1 : 0,
            totalFiles: 1,
          });
        } catch (err) {
          const told =
            err instanceof ApiError
              ? (err.problem.errors?.[0] as { received?: number } | undefined)?.received
              : undefined;
          if (err instanceof ApiError && err.problem.status === 409 && typeof told === "number") {
            offset = told;
            onProgress?.({ sentBytes: offset, totalBytes: zip.size, doneFiles: 0, totalFiles: 1 });
            continue;
          }
          throw err;
        }
      }
    } else {
      const maxBatchFiles = 400;
      const maxBatchBytes = 24 * 1024 * 1024;
      const entries = payload.entries;
      const totalBytes = entries.reduce((sum, item) => sum + item.file.size, 0);
      let sentBytes = 0;
      let doneFiles = 0;
      onProgress?.({ sentBytes: 0, totalBytes, doneFiles: 0, totalFiles: entries.length });

      let batch: { file: File; path: string }[] = [];
      let batchSize = 0;
      const flushBatch = async (items: { file: File; path: string }[], bytesInBatch: number) => {
        const form = new FormData();
        items.forEach((item) => form.append("files", item.file, item.path));
        await api.uploadImportFileBatch(uploadId, form);
        sentBytes += bytesInBatch;
        doneFiles += items.length;
        onProgress?.({ sentBytes, totalBytes, doneFiles, totalFiles: entries.length });
      };

      for (const entry of entries) {
        if (
          batch.length > 0 &&
          (batch.length >= maxBatchFiles || batchSize + entry.file.size > maxBatchBytes)
        ) {
          await flushBatch(batch, batchSize);
          batch = [];
          batchSize = 0;
        }
        batch.push(entry);
        batchSize += entry.file.size;
      }
      if (batch.length > 0) {
        await flushBatch(batch, batchSize);
      }
    }
    return await api.finishImportUpload(uploadId);
  } catch (err) {
    await api.cancelImportUpload(uploadId).catch(() => undefined);
    throw err;
  }
}
