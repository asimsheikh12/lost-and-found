import { Banner } from "@/components/banner";
import Link from "next/link";

// Same words for an unknown code and an item that's no longer public, so codes can't be probed.
export default function ItemNotFound() {
  return (
    <Banner>
      <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">This item is no longer available</h1>
      <Link href="/search" className="mt-4 inline-block underline">
        Search again
      </Link>
    </Banner>
  );
}
