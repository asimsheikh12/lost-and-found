import Link from "next/link";

// Same words for an unknown code and an item that's no longer public, so codes can't be probed.
export default function ItemNotFound() {
  return (
    <div className="py-8">
      <h1 className="text-2xl font-semibold">This item is no longer available</h1>
      <Link href="/search" className="mt-4 inline-block underline">
        Search again
      </Link>
    </div>
  );
}
