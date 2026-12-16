"use client";

import Image from "next/image";
import { useEffect, useRef, useState } from "react";
import { browserApi } from "@/lib/browser-api";

const MAX_PHOTOS = 3;

// Not crypto.randomUUID(): it only exists on https and localhost, and staff test on phones over the LAN.
const newKey = () =>
  Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) => b.toString(16).padStart(2, "0")).join("");

type Photo = { file: File; url: string };
type Status = "editing" | "saving" | "failed" | "saved";

export function LogItemForm() {
  const [photos, setPhotos] = useState<Photo[]>([]);
  const [note, setNote] = useState("");
  const [status, setStatus] = useState<Status>("editing");
  const [referenceCode, setReferenceCode] = useState("");
  // One key per item, reused on every retry, so a save the server already got isn't stored twice.
  const [idempotencyKey, setIdempotencyKey] = useState(newKey);

  // Release the previews when staff leave the page without pressing "Log next item".
  const photosRef = useRef(photos);
  useEffect(() => {
    photosRef.current = photos;
  }, [photos]);
  useEffect(() => () => photosRef.current.forEach((p) => URL.revokeObjectURL(p.url)), []);

  function addPhotos(files: FileList | null) {
    const room = MAX_PHOTOS - photos.length;
    const added = Array.from(files ?? [])
      .slice(0, room)
      .map((file) => ({ file, url: URL.createObjectURL(file) }));
    setPhotos([...photos, ...added]);
  }

  function removePhoto(index: number) {
    URL.revokeObjectURL(photos[index]?.url ?? "");
    setPhotos(photos.filter((_, i) => i !== index));
  }

  async function save() {
    setStatus("saving");
    try {
      const files = photos.map((p) => p.file);
      const { data } = await browserApi.POST("/found-items", {
        params: { header: { "idempotency-key": idempotencyKey } },
        // The schema types files as strings, so the real files are added in bodySerializer.
        body: { photos: [], note },
        bodySerializer: (body) => {
          const form = new FormData();
          files.forEach((file) => form.append("photos", file));
          form.append("note", body.note);
          return form;
        },
      });
      if (!data) throw new Error("save failed");
      setReferenceCode(data.reference_code);
      setStatus("saved");
    } catch {
      setStatus("failed"); // the photos stay on screen and Try again reuses the same key
    }
  }

  function startNext() {
    photos.forEach((p) => URL.revokeObjectURL(p.url));
    setPhotos([]);
    setNote("");
    setReferenceCode("");
    setIdempotencyKey(newKey());
    setStatus("editing");
  }

  if (status === "saved") {
    return (
      <div className="mt-8 text-center">
        <p>Saved. Write this on the tag:</p>
        <p className="mt-2 text-5xl font-bold tracking-wider">{referenceCode}</p>
        <button type="button" onClick={startNext} className="mt-8 w-full rounded-lg bg-neutral-900 py-4 text-lg font-semibold text-white dark:bg-white dark:text-neutral-900">
          Log next item
        </button>
      </div>
    );
  }

  const busy = status === "saving";
  const saveLabel = { editing: "Save", saving: "Saving…", failed: "Try again" }[status];

  return (
    <div className="mt-6 space-y-6">
      <div className="grid grid-cols-3 gap-2">
        {photos.map((photo, i) => (
          <div key={photo.url} className="relative aspect-square overflow-hidden rounded-lg border border-neutral-300 dark:border-neutral-700">
            <Image src={photo.url} alt={`Photo ${i + 1}`} fill unoptimized className="object-cover" />
            <button
              type="button"
              onClick={() => removePhoto(i)}
              disabled={busy}
              aria-label={`Remove photo ${i + 1}`}
              className="absolute top-1 right-1 h-8 w-8 rounded-full bg-black/70 text-white"
            >
              ×
            </button>
          </div>
        ))}
      </div>

      {photos.length < MAX_PHOTOS && (
        <label className="block w-full cursor-pointer rounded-lg border-2 border-dashed border-neutral-500 py-6 text-center text-lg font-medium">
          {photos.length === 0 ? "Take a photo" : `Add another photo (${photos.length} of ${MAX_PHOTOS})`}
          <input
            type="file"
            accept="image/*"
            capture="environment"
            disabled={busy}
            onChange={(e) => {
              addPhotos(e.target.files);
              e.target.value = ""; // lets the same file be picked again after removing it
            }}
            className="sr-only"
          />
        </label>
      )}

      <div>
        <label htmlFor="note" className="block font-medium">
          Note (optional)
        </label>
        <textarea
          id="note"
          value={note}
          onChange={(e) => setNote(e.target.value)}
          disabled={busy}
          rows={3}
          placeholder="For example: found on platform 2, contains two bank cards"
          className="mt-1 w-full rounded-lg border border-neutral-500 px-3 py-2"
        />
      </div>

      {status === "failed" && (
        <p role="alert" className="text-red-700 dark:text-red-400">
          Couldn&apos;t save. Your photos are still here. Check the connection and try again.
        </p>
      )}

      <button
        type="button"
        onClick={save}
        disabled={photos.length === 0 || busy}
        className="w-full rounded-lg bg-neutral-900 py-4 text-lg font-semibold text-white disabled:opacity-60 dark:bg-white dark:text-neutral-900"
      >
        {saveLabel}
      </button>
    </div>
  );
}
