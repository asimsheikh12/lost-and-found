// shortcut: runs in the browser and saves nothing, replace with POST /found-items via @repo/api-client in milestone 2.
// Kept apart from fake-data.ts so the browser never downloads the fake server data.

let nextReference = 1046;

// Same arguments the real POST /found-items will take: multipart photos and note, plus an Idempotency-Key header.
export async function createFoundItem(photos: File[], note: string, idempotencyKey: string) {
  await new Promise((resolve) => setTimeout(resolve, 800));
  console.info("fake save", { photos: photos.length, note, idempotencyKey });
  return { reference_code: `F-${nextReference++}` };
}
