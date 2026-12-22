"use client";

import { useEffect, useRef, useState } from "react";
import type { Schemas } from "@repo/api-client";

/** Under the hidden details: asks for another detail while there are fewer than the category needs
 * for "likely owner". Reads the form it sits in, so the form itself doesn't change. */
export function DetailsHint({ categories }: { categories: Schemas["CategoryOut"][] }) {
  const here = useRef<HTMLSpanElement>(null);
  const [need, setNeed] = useState(0); // details still missing

  useEffect(() => {
    const form = here.current?.closest("form");
    if (!form) return;
    const check = () => {
      const slug = (form.elements.namedItem("category_slug") as HTMLSelectElement | null)?.value;
      const text = (form.elements.namedItem("hidden_details") as HTMLTextAreaElement | null)?.value ?? "";
      const wanted = categories.find((c) => c.slug === slug)?.min_details_for_likely_owner ?? 0;
      setNeed(Math.max(0, wanted - text.split("\n").filter((line) => line.trim()).length));
    };
    check();
    form.addEventListener("input", check);
    return () => form.removeEventListener("input", check);
  }, [categories]);

  return (
    <span ref={here} role="status" className="block">
      {need > 0 && (
        <span className="mt-2 block rounded-lg bg-amber-50 p-3 text-sm text-amber-950">
          Add {need === 1 ? "another detail" : `${need} more details`} only the owner would know, such as the lock screen
          picture, a sticker or what&apos;s inside. Owners answer one question for each, and one common detail is easy
          to guess. You can still confirm: the owner will be asked for more proof at the counter.
        </span>
      )}
    </span>
  );
}
