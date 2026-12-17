import Link from "next/link";
import { getStrings } from "@/lib/language";

// Same words for an unknown code and an item that's no longer public, so codes can't be probed.
export default async function ItemNotFound() {
  const t = await getStrings();
  return (
    <div className="py-8">
      <h1 className="text-2xl font-semibold">{t.itemGone}</h1>
      <Link href="/" className="mt-4 inline-block underline">
        {t.searchAgain}
      </Link>
    </div>
  );
}
