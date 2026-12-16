export const RECOMMENDATION: Record<string, string> = {
  likely_owner: "Likely the owner",
  needs_more_proof: "Needs more proof",
  unlikely_owner: "Unlikely the owner",
  manual_check: "Check by hand",
};

export const VERDICT: Record<string, string> = {
  correct: "Correct",
  partly_correct: "Partly correct",
  incorrect: "Incorrect",
};

export const ID_TYPES: [string, string][] = [
  ["aadhaar", "Aadhaar"],
  ["pan", "PAN card"],
  ["passport", "Passport"],
  ["driving_licence", "Driving licence"],
  ["voter_id", "Voter ID"],
  ["other", "Other photo ID"],
];

export const REJECTION_REASONS: [string, string][] = [
  ["proof_did_not_match", "The proof didn't match the item"],
  ["no_photo_id", "No photo ID"],
  ["could_not_confirm_owner", "Couldn't confirm they're the owner"],
];
