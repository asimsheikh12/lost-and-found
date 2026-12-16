// shortcut: hard-coded data and word matching, replace with GET /search, GET /items/{reference_code} and GET /service-counters via @repo/api-client in milestone 2

export type SearchResult = {
  reference_code: string;
  summary: string;
  counter_name: string;
  open_status: string;
  handed_in_on: string;
  in_transit_to: string | null;
};

export type ItemDetail = SearchResult & { location_note: string; map_url: string };

const COUNTER_INFO: Record<string, { location_note: string; map_url: string }> = {
  "Rajiv Chowk": {
    location_note: "Gate 5, next to the customer care desk",
    map_url: "https://www.google.com/maps/search/?api=1&query=Rajiv+Chowk+Metro+Station",
  },
  "Kashmere Gate": {
    location_note: "Concourse level, near Gate 2",
    map_url: "https://www.google.com/maps/search/?api=1&query=Kashmere+Gate+Metro+Station",
  },
  "New Delhi Railway Station": {
    location_note: "Platform 1, beside the enquiry office",
    map_url: "https://www.google.com/maps/search/?api=1&query=New+Delhi+Railway+Station",
  },
};

export const COUNTERS = Object.keys(COUNTER_INFO);

const ITEMS: SearchResult[] = [
  {
    reference_code: "F-1042",
    summary: "Black leather wallet",
    counter_name: "Rajiv Chowk",
    open_status: "Open now",
    handed_in_on: "2026-12-14",
    in_transit_to: null,
  },
  {
    reference_code: "F-1043",
    summary: "Blue laptop bag",
    counter_name: "Kashmere Gate",
    open_status: "Opens at 6 am",
    handed_in_on: "2026-12-15",
    in_transit_to: null,
  },
  {
    reference_code: "F-1044",
    summary: "Red umbrella, folding",
    counter_name: "Rajiv Chowk",
    open_status: "Open now",
    handed_in_on: "2026-12-15",
    in_transit_to: "New Delhi Railway Station",
  },
  {
    reference_code: "F-1045",
    summary: "Black phone in a clear case",
    counter_name: "New Delhi Railway Station",
    open_status: "Open now",
    handed_in_on: "2026-12-16",
    in_transit_to: null,
  },
];

export function searchItems(q: string): SearchResult[] {
  const words = q.toLowerCase().split(/\s+/).filter(Boolean);
  return ITEMS.filter((item) => words.some((w) => item.summary.toLowerCase().includes(w)));
}

let nextReference = 1046;

// Same arguments the real POST /found-items will take: multipart photos and note, plus an Idempotency-Key header.
export async function createFoundItem(photos: File[], note: string, idempotencyKey: string) {
  await new Promise((resolve) => setTimeout(resolve, 800));
  console.info("fake save", { photos: photos.length, note, idempotencyKey });
  return { reference_code: `F-${nextReference++}` };
}

export function getStaffHome() {
  return {
    counter_name: "Rajiv Chowk",
    claims_awaiting_decision: 2,
    drafts_to_review: 3,
    oldest_draft_waiting_minutes: 95,
    suggested_matches: 1,
    transfers_due: 0,
    transfers_arriving: 1,
  };
}

export function getItem(referenceCode: string): ItemDetail | undefined {
  const item = ITEMS.find((i) => i.reference_code === referenceCode);
  // An item in transit is collected from the counter it's going to.
  const counter = item && COUNTER_INFO[item.in_transit_to ?? item.counter_name];
  return item && counter && { ...item, ...counter };
}
