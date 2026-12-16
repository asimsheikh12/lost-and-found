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

export const CATEGORIES = ["bag", "wallet", "phone", "umbrella", "keys", "bottle", "other"];

export type Draft = {
  reference_code: string;
  logged_at: number;
  photo_count: number;
  category_slug: string | null;
  colour: string | null;
  brand: string | null;
  public_summary: string;
  found_location: string | null;
  shelf_location: string | null;
  hidden_details: string[];
  low_confidence: ("category" | "colour")[];
  has_redaction_warning: boolean;
  duplicate_of: string | null;
  describing_until: number | null;
};

export type DraftFields = Pick<
  Draft,
  "category_slug" | "colour" | "brand" | "public_summary" | "found_location" | "shelf_location" | "hidden_details"
>;

const minutesAgo = (m: number) => Date.now() - m * 60_000;

let drafts: Draft[] = [
  {
    reference_code: "F-1039",
    logged_at: minutesAgo(95),
    photo_count: 2,
    category_slug: "bag",
    colour: "navy",
    brand: null,
    public_summary: "Navy blue backpack",
    found_location: "Platform 2",
    shelf_location: null,
    hidden_details: ["Steel water bottle inside", "Keyring with a small bell"],
    low_confidence: ["colour"],
    has_redaction_warning: false,
    duplicate_of: null,
    describing_until: null,
  },
  {
    reference_code: "F-1040",
    logged_at: minutesAgo(40),
    photo_count: 1,
    category_slug: "wallet",
    colour: "brown",
    brand: "Woodland",
    public_summary: "Brown leather wallet",
    found_location: "Coach 4",
    shelf_location: "B2",
    hidden_details: ["Name on the ID card ends in Sharma", "Two bank cards"],
    low_confidence: [],
    has_redaction_warning: true,
    duplicate_of: null,
    describing_until: null,
  },
  {
    reference_code: "F-1041",
    logged_at: minutesAgo(10),
    photo_count: 3,
    category_slug: null,
    colour: "red",
    brand: null,
    public_summary: "Red folding umbrella",
    found_location: null,
    shelf_location: null,
    hidden_details: [],
    low_confidence: ["category"],
    has_redaction_warning: false,
    duplicate_of: "F-1044",
    describing_until: null,
  },
];

export type DraftView = Draft & { waiting_minutes: number; is_describing: boolean };

export function listDrafts(): DraftView[] {
  const now = Date.now();
  return [...drafts]
    .sort((a, b) => a.logged_at - b.logged_at)
    .map((d) => ({
      ...d,
      waiting_minutes: Math.round((now - d.logged_at) / 60_000),
      is_describing: d.describing_until !== null && now < d.describing_until,
    }));
}

export function voidDraft(referenceCode: string, reason: string) {
  console.info("fake void", { referenceCode, reason });
  drafts = drafts.filter((d) => d.reference_code !== referenceCode);
}

// shortcut: pretends the vision step takes 20 seconds and changes nothing, the real one queues describe_found_item
export function describeAgain(referenceCode: string) {
  drafts = drafts.map((d) => (d.reference_code === referenceCode ? { ...d, describing_until: Date.now() + 20_000 } : d));
}

// A confirmed draft becomes searchable, like POST /found-items/{reference_code}/confirm.
export function confirmDraft(referenceCode: string, fields: DraftFields) {
  if (!drafts.some((d) => d.reference_code === referenceCode)) return;
  drafts = drafts.filter((d) => d.reference_code !== referenceCode);
  ITEMS.push({
    reference_code: referenceCode,
    summary: fields.public_summary,
    counter_name: "Rajiv Chowk",
    open_status: "Open now",
    handed_in_on: new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" }), // YYYY-MM-DD in India, not UTC
    in_transit_to: null,
  });
}

export function getStaffHome() {
  const oldest = listDrafts()[0];
  return {
    claims_awaiting_decision: 2,
    drafts_to_review: drafts.length,
    oldest_draft_waiting_minutes: oldest?.waiting_minutes ?? 0,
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

export type Staff = { username: string; name: string; counter_name: string };

// shortcut: one plain-text demo account and sessions in server memory, replace with POST /auth/staff/login (argon2, Redis sessions) in milestone 2
const STAFF_ACCOUNTS = [{ username: "rajiv.staff", password: "demo-counter-1", name: "Priya", counter_name: "Rajiv Chowk" }];
const sessions = new Map<string, Staff>();

export function signIn(username: string, password: string): string | null {
  const account = STAFF_ACCOUNTS.find((a) => a.username === username && a.password === password);
  if (!account) return null;
  const sessionId = crypto.randomUUID();
  sessions.set(sessionId, { username: account.username, name: account.name, counter_name: account.counter_name });
  return sessionId;
}

export const getSession = (sessionId: string) => sessions.get(sessionId) ?? null;

export const signOut = (sessionId: string) => sessions.delete(sessionId);
