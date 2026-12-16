export const STATUS_LABELS: Record<string, string> = {
  awaiting_description: "Being described",
  awaiting_review: "Draft",
  held: "On the shelf",
  unclaimed: "Unclaimed",
  in_transit: "On its way",
  returned_to_owner: "Returned",
  disposed: "Disposed of",
  voided: "Voided",
};

export const DISPOSAL_METHODS: Record<string, string> = {
  auction: "Auction",
  donation: "Donation",
  police: "Handed to police",
  other: "Other, such as lost from the shelf",
};
