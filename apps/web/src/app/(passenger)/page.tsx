import { Clock, MapPin, ShieldCheck } from "lucide-react";
import { Chat } from "@/components/chat";
import { Counters, HowItWorks } from "@/components/passenger-info";
import { serverApi } from "@/lib/api";

export default async function Home() {
  const { data } = await (await serverApi()).GET("/service-counters");
  const counters = data ?? [];
  const openNow = counters.filter((c) => c.open_status === "Open now").length;

  return (
    <>
      {/* On phones, a chat that has started takes over this panel and the welcome text steps aside. */}
      <section data-wide className="group grid grid-cols-1 items-center gap-5 rounded-3xl bg-sky p-4 sm:gap-8 sm:p-8 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.25fr)] lg:gap-12 lg:p-8 lg:pl-12 max-lg:has-data-started:bg-transparent max-lg:has-data-started:p-0">
        <div className="max-lg:group-has-data-started:sr-only">
          <h1 className="text-3xl font-semibold tracking-tight text-balance sm:text-5xl xl:text-6xl">Lost something on the metro or a train?</h1>
          <p className="mt-4 hidden max-w-xl text-lg text-sky-ink sm:block">
            Tell our assistant about it. If it has been handed in, you can claim it. If not, send a report and we&apos;ll check every new item.
          </p>
          <ul className="mt-6 hidden flex-wrap gap-x-6 gap-y-2 text-sm font-medium text-sky-ink sm:flex">
            <li className="flex items-center gap-2">
              <ShieldCheck className="size-4" /> Free, always
            </li>
            {counters.length > 0 && (
              <>
                <li className="flex items-center gap-2">
                  <MapPin className="size-4" /> {counters.length} counters covered
                </li>
                <li className="flex items-center gap-2">
                  <Clock className="size-4" /> {openNow} open now
                </li>
              </>
            )}
          </ul>
        </div>
        <Chat />
      </section>

      <HowItWorks />
      <Counters counters={counters} />
    </>
  );
}
