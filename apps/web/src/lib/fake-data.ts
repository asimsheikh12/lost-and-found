// shortcut: hard-coded staff drafts and home counts, replace with GET /staff/home and the /found-items routes via @repo/api-client in milestone 2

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

// Like POST /found-items/{reference_code}/confirm, without the search side.
export function confirmDraft(referenceCode: string, fields: DraftFields) {
  console.info("fake confirm", referenceCode, fields);
  if (!drafts.some((d) => d.reference_code === referenceCode)) return;
  drafts = drafts.filter((d) => d.reference_code !== referenceCode);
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
