# User journeys

This file walks through the lost and found system from each person's side: what happens when things go well, and what they see and can do when they don't. It goes with [CAPSTONE_ARCHITECTURE.md](CAPSTONE_ARCHITECTURE.md). Section 6 there says what the system does, and section 15 lists the pages. This file says what each person experiences. Section numbers below refer to the architecture doc.

The examples use the two seeded operators. Delhi Metro has a central office at Kashmere Gate, and items move there after 24 hours, so the metro examples use the Rajiv Chowk counter. The railway zone has no central office, so its items stay at counters such as New Delhi Platform 1.

Four rules apply to every screen:

1. Nobody is left without a next step. Every error, limit and dead end says what the person can still do. Where the system can't help any further, it gives the operator's help contact.
2. Slow steps say how long they usually take.
3. Choices that can't be undone warn first. For passengers: sending a report, withdrawing a report or a claim. For staff: approving, rejecting, disposing of and voiding.
4. Nothing on a passenger screen helps someone who isn't the owner: no photos except one staff chose as safe, no hidden details, no verdicts, and no rejection reason that mentions the answers.

Contents:

- [The whole journey at a glance](#the-whole-journey-at-a-glance)

1. [Passenger looking for something](#1-passenger-looking-for-something)
2. [Passenger filing a lost report](#2-passenger-filing-a-lost-report)
3. [Passenger claiming an item](#3-passenger-claiming-an-item)
4. [Someone collecting for the owner](#4-someone-collecting-for-the-owner)
5. [Walk-in without a phone or email](#5-walk-in-without-a-phone-or-email)
6. [Counter staff: logging and reviewing items](#6-counter-staff-logging-and-reviewing-items)
7. [Counter staff: a claimant at the counter](#7-counter-staff-a-claimant-at-the-counter)
8. [Counter and central office staff: transfers](#8-counter-and-central-office-staff-transfers)
9. [Supervisor](#9-supervisor)
10. [Someone claiming what isn't theirs](#10-someone-claiming-what-isnt-theirs)
11. [Limits the design accepts](#11-limits-the-design-accepts)

## The whole journey at a glance

The two sides meet at the counter: staff put items into the system, and passengers find them by searching or through a report's alert. Every claim ends with staff checking photo ID and physical proof. Each journey below starts with its own chart.

```mermaid
flowchart TD
  subgraph ItemSide["Item side"]
    A["Someone hands in an item"] --> B["Staff log it with photos"]
    B --> C["Vision step writes a draft"]
    C --> D["Staff review and confirm"]
    D --> E["Item is searchable and its questions are ready"]
  end
  subgraph PassengerSide["Passenger side"]
    P["Passenger lost something"] --> S["Search the inventory"]
    S -->|Nothing matches| R["File a lost report"]
    R --> M{"A new item matches?"}
    M -->|Not yet| W["Report keeps looking until it expires"]
    W --> M
    P -->|No phone or email| WK["Walk-in: staff search, claim or report for them"]
  end
  E -.-> S
  E -.-> M
  S -->|Found it| CL["Claim the item"]
  M -->|Yes| AL["Match alert by email"]
  AL --> CL
  WK --> CL
  CL --> Q["Answer the questions"]
  Q --> J["System judges the answers and recommends"]
  J --> CT["Go to the counter"]
  CT --> V{"Staff check photo ID and physical proof"}
  V -->|Approve| H["Item handed over, linked report resolved"]
  V -->|More proof| CT
  V -->|Reject| X["Claim closed with a plain reason and the help contact"]
```

## 1. Passenger looking for something

### At a glance

```mermaid
flowchart TD
  A["Lands on the home page from a QR poster or the web, opens Search"] --> B["Describes the item, no sign-in"]
  B --> C{"Results?"}
  C -->|Too many| C1["Adds a chip or the date"]
  C1 --> B
  C -->|Nothing matches| N["Tell us about it: journey 2"]
  C -->|A likely match| D["Item page: counter, map link, open now"]
  D --> E{"Item state"}
  E -->|Held, or on its way| F["Presses This is mine: journey 3"]
  E -->|Delayed or being located| G["Viewer with a claim or alert waits for news"]
  E -->|Returned, disposed or voided| H["No longer available"]
  H --> N
```

### When it goes well

1. They lost a black backpack on the metro this morning. They scan a QR poster at the station, or search the web, and land on `/`. The assistant is there to help them file a report (journey 2), but they want a quick look first, so they open Search from the menu.
2. The page says which counters it covers and that the service is free. There's one box, "Describe what you lost", with category and colour chips under it that add words to the search. They type "black bag laptop inside" and tap Search. No sign-in.
3. Three result cards come back, each with category, colour, counter, "Open now" or the next opening time (with "Hours may differ on public holidays"), date handed in and reference code. A card shows a photo if staff chose one, or an icon for the category.
4. They tap the second card. The item page shows the summary, the counter that holds it (Rajiv Chowk), its location note ("Gate 3 concourse, next to the customer care desk") with a map link, and "Open now, closes 10 pm".
5. They press "This is mine", and journey 3 begins.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| Nothing matches | "Nothing like that has been handed in yet. Items often arrive later. Tell us about it and we'll email you if it turns up." | Open the report (journey 2). Their search text goes with them |
| Too many loose results | The results, with the category and colour chips | Tap a chip to add its word, or add the date they lost it |
| Too many searches from their network | "There are too many searches from your network right now. Try again in a few minutes." | Wait, or open the report |
| The item is at a counter that's closed now | "Closed now, opens at 9 am" on the card and the item page | Start the claim now and answer from home, then go when it opens |
| The item is being moved to the central office | "On its way to Kashmere Gate. You can start a claim now and collect it there once it arrives." | Start the claim and answer the questions. Once they've answered, they're told when it arrives |
| An old link opens an item that was returned, disposed of or voided | "This item is no longer available." Nothing else, the same as a code that never existed | Search again or file a report. A reporter who had an alert for it got `match_closed`, and their report stays open. If it was a duplicate record, the alert moves to the record that stays |
| An old link opens an item whose transfer is overdue | A signed-in viewer with a claim or an alert on it sees "Delayed on its way to Kashmere Gate", with no "This is mine". Anyone else sees "no longer available" | Wait for news on the claim, or search again |
| An old link opens an item staff can't find on its shelf | A signed-in viewer with a claim or an alert on it sees "Staff are locating this item", with no "This is mine". Anyone else sees "no longer available" | Wait. Claimants who have answered, and alerted reporters, get `item_ready` when it's found |
| The item never reached this system (the finder kept it, or took it to the police) | The "Nothing matches" screen. The coverage line says which counters are included | File a report. Journey 2 covers what happens if it never turns up |

## 2. Passenger filing a lost report

### At a glance

```mermaid
flowchart TD
  A["Report assistant on the home page, or the plain form"] --> B["Short questions, one at a time"]
  B --> C["Reviews the report, which can't be edited after sending"]
  C --> D["Confirms email with a one-time code"]
  D --> E{"Within the report limits?"}
  E -->|3 open reports| E1["Withdraws one they no longer need"]
  E1 --> C
  E -->|5 reports in 7 days| E2["Shown the date they can file again"]
  E -->|Yes| F["Report open, code R-4MX-9TP"]
  F --> G["Every new item is checked against it"]
  G --> H{"What happens?"}
  H -->|Possible match| I["Email alert links to the item"]
  I --> I2{"Is it theirs?"}
  I2 -->|Yes| CL["Claims it: journey 3"]
  I2 -->|No| I3["This isn't mine"]
  I3 --> G
  H -->|Matched item leaves first| K["match_closed, report stays open"]
  K --> G
  H -->|Weeks with no match| L["report_expiring, 3 days before"]
  L -->|Keep looking, once| G
  L -->|Already renewed, or ignored| M["report_expired with other things to try"]
```

### When it goes well

1. The home page opens with the assistant asking "What did you lose?" They type "black backpack, this morning" and send it.
2. The assistant asks which network, with a button for each one to tap. Then it asks one short question at a time: where, when, what's inside. After two answers it searches and says "We couldn't find a matching item. Would you like to report yours as missing?" They say yes.
3. When it has enough, it shows the report in the chat, with "A sent report can't be changed." They tell it the colour is wrong, and the report on screen changes.
4. They enter their email under the report. The code arrives and they enter it.
5. They press "Send my report". The confirmation shows the report code `R-4MX-9TP`, says "We're watching for it and will email you if it's handed in", and links to `/me`.
6. `/me` shows the report: "214 items handed in at 5 counters since 14 December. Every new item is checked against your report. Last check today at 6:10 pm. Open until 29 January." (flow 6.3)
7. Two days later an item matching the bag is logged. They get an email: "A possible match for your report has been handed in." The link opens the item page, and they go on to journey 3.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| The assistant can't answer | A message saying so, with "Try again". What they wrote is saved | Try again, or use the form, which has their words in it already |
| They already have 3 open reports (including any still being processed) | "You have 3 open reports, which is the most at once," with the reports listed | Withdraw one they no longer need |
| They've filed 5 reports in 7 days | "You can file another report from 19 December." | Wait until then. The limit stops people filing reports full of guesses |
| The sign-in email doesn't arrive | After 30 seconds, "Send a new code" and "Check your spam folder" | Press it. After 3 codes in an hour: "Try again after 4:15 pm" |
| They typed their email wrong | Their email on the code screen, with "Change" | Fix it and ask for a new code |
| Wrong code 5 times, or the code expired | "That code no longer works." with "Send a new code" | Ask for a new one. No code is sent without them asking |
| They lost it somewhere between the metro and the railway | The report asks for one network, since each operator runs its own counters | File one report for each network. Both count towards the limits |
| They want to change the report after sending it | The report page says it can't be edited, and why: changes made after an item arrives could be guesses | Withdraw and file a new one. Withdrawing warns first that the new report counts towards the limits |
| Background extraction fails 3 times | Nothing different. The report opens with their own words | Nothing needed. Keyword search still matches on their words |
| The alert points to an item that isn't theirs | The item page they reached from the alert has a "This isn't mine" button | Press it. They get no more alerts about that item, and the report keeps looking |
| The matched item goes to someone else before they claim it | `match_closed`: "The item we told you about is no longer available. Your report is still open and we'll keep looking." The link opens the report on `/me` | Nothing. The report stays open |
| The matched item is being moved | `item_moved` with the new counter | Open the item page, which always shows where it is now |
| Weeks pass with no match | `/me` keeps showing how many items have come in and when the last check ran | Wait. Or use "Other things you can do" on the report: block a phone on CEIR (Sanchar Saathi), file a police report, call the bank about cards |
| The report is about to expire | `report_expiring`, 3 days before: "Your report closes on 29 January", with a "Keep looking" button that renews it for the operator's usual period | Renew it once with one tap. It isn't a new report, so it doesn't count towards the limits. Matching keeps running for as long as the report is open |
| A renewed report is about to expire | `report_expiring` again: "This report has already been extended. File a new report if you're still looking." No button | File a new report if they still want to look |
| The report expires | `report_expired`: "We didn't find it", with the same "Other things you can do" | File a new report if they still want to look |

## 3. Passenger claiming an item

### At a glance

```mermaid
flowchart TD
  A["Presses This is mine"] --> B["Signs in with an email code on the same page"]
  B --> C{"Can the claim start?"}
  C -->|Already has one| C1["Link to the open claim"]
  C -->|Questions being prepared| C2["Page retries with a countdown"]
  C2 --> C
  C -->|Claims paused, or tries used up| C3["Go to the counter with physical proof"]
  C -->|Yes| D["Claim code C-K7Q-3MP and what to bring"]
  D --> E["Answers the questions, Not sure allowed"]
  E -->|No answers in 7 days| E1["Claim expires and counts as a try"]
  E --> F["Answers judged, usually under a minute"]
  F --> G{"Where is the item?"}
  G -->|At the counter| H["Go to the counter by the collect-by date"]
  G -->|In transit| G1["On its way, item_ready on arrival"]
  G1 --> H
  G -->|Missing from its shelf| G2["Staff are locating it, item_ready when found"]
  G2 --> H
  H -->|No show in 14 days| H1["Claim expires and counts as a try"]
  H --> I{"Staff check photo ID and proof"}
  I -->|Approve| J["Returned, linked report resolved"]
  I -->|More proof| K["Comes back with the listed proof"]
  K --> I
  I -->|Reject| L["Plain reason and the help contact"]
  D -.->|Item handed over elsewhere, disposed or voided| N["claim_update with the reason"]
```

### When it goes well

1. On the item page they press "This is mine". They aren't signed in, so the same page asks for their email and a code. They have an open report on Delhi Metro, so the page asks "Is this for report R-4MX-9TP?" They say yes, so the report will close when they get the bag back.
2. The claim page opens with its claim code `C-K7Q-3MP` in large type. "What to bring" lists photo ID and, for a bag, "describe the contents. If it holds a phone or laptop, be ready to unlock it." Above the questions: "Everyone who claims this item answers the same questions. This is how we make sure it goes back to the right person."
3. Three questions: "What's inside the bag?", "Describe any marks or stickers", "What name is written on it?". They answer and submit.
4. "Checking your answers. This usually takes under a minute, and you can head to the counter while we do."
5. The page changes to "Go to the counter": Rajiv Chowk, its location note and map link, "Open now", and "Collect by 30 December".
6. At the counter they show the code and their ID, describe the contents and log in to the laptop inside in front of staff. Staff approve. The page says "Returned", and report `R-4MX-9TP` closes as resolved.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| They already have an open claim on this item | "You already have a claim on this item," with a link to it | Open the existing claim |
| The questions are still being prepared | "Getting the questions ready, about a minute." The page retries by itself with a countdown, and after 5 tries says "Try again in a few minutes" | Wait on the page, or come back |
| Online claims on the item are paused | "Claims for this item are being taken at the counter. Bring your photo ID and proof, and staff will take your claim in person." | Go to the counter with proof |
| They've used both online attempts on this item | "You can't claim this item online again. If you have physical proof, such as the box, a bill or the phone itself to unlock, ask at the counter." | Go to the counter only if they have that proof |
| They don't know one answer | Each question has "Not sure", with "You can still claim. Staff will rely more on your proof." | Answer what they know and bring strong proof. On an item with one question, "Not sure" means staff decide from the proof alone |
| They leave before answering | The claim stays open. On day 5: "You haven't answered the questions for LF-2026-00412. The claim closes on 22 December." | Come back from `/me` and answer |
| They try to withdraw before answering | "Withdrawing counts as one of your 2 tries for this item, because you've seen the questions." | Withdraw anyway, or keep the claim |
| They no longer want the item after answering | The claim page explains that a claim can't be withdrawn after answering, and that if they don't come it closes after the collect-by date and counts as a try | Simply don't go |
| Judging is slow or fails | "Checking your answers" stays, with "you can head to the counter while we do". After 3 failures it changes to "Go to the counter" and staff decide without a recommendation | Go to the counter. Staff can also decide without waiting |
| The item is due to move to the central office soon | "This item moves to Kashmere Gate after 6 pm tomorrow." The item stays at Rajiv Chowk for up to 48 hours while their claim is ready for collection | Collect it before then, or collect it at Kashmere Gate |
| The item is moved while they wait | `item_moved`, and the page says "On its way to Kashmere Gate. We'll tell you when it arrives." | Wait for `item_ready`. Their collect-by date restarts on arrival |
| The transfer is overdue | "Delayed on its way to Kashmere Gate. Staff are tracing it, and your claim stays open." | Wait. The claim doesn't expire meanwhile. If it's never found, a supervisor closes the claim and they're told |
| Staff can't find the item on the shelf | If they've answered: "Staff are locating your item. We'll tell you when it's ready." If not: "Staff are locating this item. Answer the questions now, and we'll tell you when it's ready once you have" | Answer if they haven't. Then wait for `item_ready`. An answered claim doesn't expire meanwhile, but an unanswered one still closes after 7 days |
| They haven't come by day 10 of 14 | "Your item is waiting at Kashmere Gate. Collect it by 30 December." | Go to the counter |
| They don't come within 14 days | `claim_update`: the claim has closed | If they have a try left and the item is still there, start a new claim. Otherwise, go to the counter with physical proof |
| Staff believe them but a document is missing | "Come back with: the phone's box or the bill." The claim stays open and doesn't count as a try | Come back with it before the collect-by date |
| Staff reject the claim | A plain reason, such as "The proof didn't match the item" or "No photo ID", and the operator's help contact for a dispute | Contact the operator. A supervisor who agrees can take a new claim in person |
| The item is handed over through another claim | `claim_update`: "This item has been handed over at the counter. Your report, if you filed one, is still open." With the operator's help contact. The wording stays neutral, because the system can't always tell whether the collector was someone else | Contact the operator. Their report keeps looking |
| The item is disposed of (never arrived, never found, or the operator's process) | `claim_update`: "We couldn't return this item," in wording chosen by the disposal method, and the operator's help contact. Staff's own notes are never shown | Contact the operator. Their report, if any, stays open |
| The item turns out to be a duplicate record | `claim_update`: "This item was recorded twice. Here is the record that stays," with a link. The closed claim doesn't count as a try | Start a claim on the record that stays |
| They arrive at the wrong counter | Staff type the code, and the lookup says "This claim is for an item at Kashmere Gate" | Go there. The claim page and its map link already showed it |
| Their phone is dead at the counter | If they had answered, staff find the claim on the item page from their email and check ID and proof carefully. If they hadn't, staff take a new claim in person and can link their report by its code | Show ID and the proof. With a dead phone they can't read an email code, so the online claim isn't tied to them. When the new claim is approved it closes with the neutral "This item has been handed over at the counter". Their report closes only if staff linked it by its code. Otherwise they withdraw it from `/me` later |

## 4. Someone collecting for the owner

### At a glance

```mermaid
flowchart TD
  A["Owner answers the claim and types the collector's name"] --> B["Collector brings their own photo ID"]
  B --> C{"Name matches and checklist met?"}
  C -->|Yes| D["Approved, the claim records the collector"]
  C -->|Name missing or wrong| E["Nothing handed over, claim stays open"]
  E --> A
  C -->|Proof only the owner can give| F["Owner comes in person"]
```

### When it goes well

1. The owner starts and answers the claim. In "Someone else collecting?" they type the collector's full name. The page explains that the collector needs photo ID with that name and must meet the same proof checklist. The claim code alone is never enough.
2. At the counter, staff find the claim by its code, check that the collector's ID matches the nominated name, apply the checklist, and approve. The approved claim records the collector, who can differ from the claimant.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| The item is a phone, laptop or wallet, whose proof only the owner can give (unlocking it, or ID matching a card inside) | The claim page says the owner usually needs to come for these items. At the counter, staff ask for more proof | The owner comes, or sends the box or bill if the checklist accepts it |
| No collector was nominated, or the ID name doesn't match | Staff hand nothing over. The claim stays open, and no try is used | The owner sets or fixes the name on the claim page, and the collector comes back |
| Staff aren't satisfied with the proof | "Come back with more proof", or a rejection with a plain reason. For a bag that held a phone, the request reads "Proof for any valuables inside (unlocking, box or bill)", so the page never says what was inside | The owner comes in person |

## 5. Walk-in without a phone or email

### At a glance

```mermaid
flowchart TD
  A["Walk-in at the counter, no phone or email"] --> B["Staff search the inventory"]
  B -->|Match at this counter| C["Claim for a walk-in"]
  B -->|Match at another counter| D["Slip with that counter and its hours"]
  B -->|No match| E["Report for a walk-in"]
  C --> F["Staff read out the questions and type the answers"]
  F --> G{"Judging, then photo ID and physical proof"}
  G -->|Approve| H["Item handed over"]
  G -->|Something missing| I["Slip with the claim code and what to bring"]
  I --> G
  E --> J["Slip with report code, counter phone and closing date"]
  J --> K["Comes back to any counter of the operator"]
  K --> L{"Released match?"}
  L -->|Yes| C
  L -->|No| M["Staff renew it once, or withdraw it"]
  J -.->|Gets an email later| N["Staff add it with a code, alerts start"]
```

### When it goes well: claiming

1. An older passenger comes to the New Delhi Platform 1 counter without a smartphone and describes a brown wallet.
2. Staff search the inventory, find a match at their own counter and open "Claim for a walk-in". If the passenger has a report code from an earlier visit, staff link that report to the claim. Staff read out each question and type the answers. The screen shows only the questions until the answers are in.
3. Judging runs. Staff see the recommendation and checklist, check the photo ID against the name on a card inside, and approve with the handover details. If anything is missing, they give the passenger a slip with the claim code and what to bring back.

### When it goes well: reporting

1. Nothing matches. Staff open "Report for a walk-in" and fill in the form while the passenger talks.
2. Staff print or write out a slip with the report code, the counter's phone number, the date the report closes, and "Check back after 20 December."
3. When the passenger comes back to any counter of that operator, staff type the report code and see any matches released to the report, with each item's reference code and counter. Staff can renew the report once at any time while it's open, since the passenger gets no warning.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| The item is at a different counter | Staff find it through public search, which shows every counter, and write that counter and its hours on the slip | Go to that counter. Staff can only claim for items their own counter holds |
| A match turns up for their staff-filed report | No message, because there's nowhere to send one | Come back or phone the counter. The report lookup shows the match |
| They get an email address later | Staff send a code to that email, and the passenger types it on the staff screen. Nobody is signed in. If the account already has 3 open reports, staff see them | Alerts start from then, including for matches already found. At the limit, withdraw a report they no longer need, then add the email |
| They have an account but no working phone | Staff can type its email on the walk-in claim. The account is recorded only if they enter the code sent to it, for example on a relative's phone | Nothing is lost without it: the claim works the same, and only the supervisor's records use the account |
| Someone else will collect for them | Staff type the collector's name on the walk-in claim | The collector brings ID with that name and the same proof |
| They have no photo ID | Staff can't complete the checklist | Come back with ID. Staff choose "Come back with more proof", and the slip says what to bring |
| They can't answer the questions | Staff see the recommendation, but the decision is still theirs | Staff rely on the physical proof |
| They don't want to keep looking | Staff can withdraw the staff-filed report from the lookup | Ask at any counter of the operator |

## 6. Counter staff: logging and reviewing items

### At a glance

```mermaid
flowchart TD
  A["Log item: photos and a short note"] --> B{"Saved?"}
  B -->|Weak network| B1["Retrying, no second item created"]
  B1 --> B
  B -->|Yes| C["Reference code written on the tag"]
  C --> D["Vision step writes a draft"]
  D -->|Fails 3 times| D1["Empty draft, staff fill the fields"]
  D --> E["Staff review drafts, oldest first"]
  D1 --> E
  E -->|Duplicate photo or a mistake| F["Void with a reason"]
  E -->|Hidden detail in a public field| E1["Save refused, staff move it"]
  E1 --> E
  E -->|All correct| G["Type the shelf location and confirm"]
  G --> H["Searchable, questions ready, checked against open reports"]
  H -->|Model says maybe| I["Suggested matches: confirm or dismiss"]
```

### When it goes well

1. Staff sign in at the start of a shift and land on `/staff`: a large "Log item" button, a lookup box for claim codes (starting `C`) and report codes (starting `R`), and counts in order: claims waiting for a decision, drafts to review (with the oldest draft's age), suggested matches, transfers due, transfers arriving.
2. Someone hands in a phone. Staff tap "Log item", take 2 photos, type "Platform 2 bench, 6 pm" and press Save. The reference code appears in large type, and they write it on the tag. Under 30 seconds.
3. Shortly after, the home screen shows "1 draft ready". When the queue is quiet, staff open drafts, oldest first. Photos are on one side and fields on the other, with low-confidence fields highlighted. Everything is right, so they type the shelf location and tap Confirm. For a bag or an umbrella they could also tick one photo to show passengers. Phones, laptops, wallets and ID documents don't have that option.
4. The item becomes searchable, and its questions are ready a few seconds later.

### When it doesn't

| What happens | What staff see | What they can do |
|---|---|---|
| The upload fails on a weak network | "Not saved yet, retrying." The photos and note stay on screen | Wait, or press Retry. The retry can't create a second item (flow 6.1), and no reference code appears until the item is saved, so no tag is written for an item that doesn't exist |
| The photo matches an item already logged at this operator | "This photo matches LF-2026-00398 at Rajiv Chowk" | Void the new draft if it's a duplicate. If both records are already confirmed, tell the supervisor, who voids one |
| The vision step fails 3 times | An empty draft: "Description failed. Fill in the fields yourself." | Type the fields, or press "Try the description again" |
| A field is wrong | The highlighted low-confidence field | Fix it before confirming |
| The redaction step rebuilt the summary | A redaction warning on the draft | Check the summary and the hidden details before confirming |
| They type a hidden detail into a public field | The save is refused, naming the field to fix | Move the detail into hidden details |
| A wallet with cards inside | The log screen tip: "Wallets and ID: photograph the outside only, and type the contents into the note" | Follow the tip. The note is stored encrypted |
| They logged the wrong thing | "Void" on the draft, with a reason | Confirm the warning and void it |
| They need to check an item's hidden details outside a claim | Hidden details aren't on the item page by default | Press "Show hidden details". The view is logged |
| A generated question gives its answer away | The question on the item page | Press "Use the safe question instead". New claims get the template. In open claims, answers to the old question stop counting and the recommendation is worked out again |
| Drafts pile up during a rush | The drafts count with the oldest draft's age. An unconfirmed draft isn't searchable, so its owner can't find it yet | Review oldest first when the queue drops. The supervisor sees waiting drafts too |
| Their session expires mid-shift (12 hours) | The sign-in page, then back to the page they were on | Sign in again |
| A suggested match needs a decision | The suggested matches count. Each pair shows the report, the item and the model's reason, or "Model check failed, compare these yourself" | Confirm, which alerts the reporter, or dismiss |

## 7. Counter staff: a claimant at the counter

### At a glance

```mermaid
flowchart TD
  A["Passenger shows the claim code"] --> B{"Lookup"}
  B -->|Not found| B1["Check the code with the passenger"]
  B -->|Item at another counter| B2["Send the passenger there"]
  B -->|No code, phone dead| B3["Find the claim on the item page, with a warning banner"]
  B3 --> C
  B -->|Found| C["Claim page: answers, verdicts, recommendation, checklist"]
  C -->|Still judging| C1["Decide without the recommendation"]
  C1 --> D
  C --> D["Check photo ID and physical proof"]
  D -->|Item not on the shelf| D1["Can't find it on the shelf: item leaves search"]
  D --> E{"Decision"}
  E -->|Approve| F["Handover form on the same screen, item returned"]
  E -->|Believable, document missing| G["Come back with more proof"]
  E -->|Clearly not the owner| H["Reject with a reason from the list"]
  F -->|Someone approved a moment earlier| F1["Already returned, nothing to do"]
```

### When it goes well

1. A passenger shows the claim code `C-K7Q-3MP`. Staff type it into the box on the home screen, and the claim opens.
2. The claim page shows each answer next to its hidden detail, the verdict and reason, the score and recommendation (`likely_owner`), the photos, and the checklist for phones: "Unlock it in front of staff."
3. The passenger unlocks the phone. Staff tick the checklist and press Approve. The reason is prefilled from the ticked items, and the handover form opens on the same screen: collector name, ID type, last 4 digits. Staff confirm, save, and the item is returned.

### When it doesn't

| What happens | What staff see | What they can do |
|---|---|---|
| The code isn't found | "No claim with that code" | Check the code with the passenger |
| The claim is for an item at another counter | "This claim is for an item at Kashmere Gate" and nothing else | Send the passenger there |
| The passenger has no code (phone dead or lost) | The item page lists its open claims with masked emails, like `ra***@gmail.com` | If the claim was answered, open it. A banner warns that the person hasn't shown they own the account, so staff decide from ID and proof. If it wasn't answered, start a staff-assisted claim instead |
| Answers are still being judged | "Checking the answers", or after a failed try "The automatic check isn't working right now", with "Decide without the recommendation" | Press it and decide from the answers and the proof |
| The account is flagged | A warning on the claim | Ask for stronger proof |
| An answer is to a question staff later withdrew | "Question gave its answer away, not counted" next to it | Rely on the other answers and the proof |
| The recommendation is `unlikely_owner` but the proof is strong | Approval needs a reason. Approvals against the recommendation appear on the supervisor page | Approve with a reason |
| A bag holds a phone or laptop | The bag checklist | Add the phone's or laptop's checklist items and ask the passenger to unlock it or log in |
| They believe the passenger but a document is missing | "Come back with more proof", picking the missing items from the item's checklist, or "Proof for any valuables inside" for something found inside it | The claim stays open and the passenger sees what to bring. Not for someone who is clearly not the owner: reject them, so the limits apply |
| The person clearly isn't the owner | Reject, with a reason from the fixed list (the passenger sees it) and a staff-only note | Confirm and reject. The list has no reason about answers, so it gives nothing away |
| Someone else came to collect | The nominated collector's name on the claim | Match it to their ID and apply the full checklist. If there's no name or it doesn't match, hand nothing over and leave the claim open |
| The item isn't on its shelf | "Can't find it on the shelf" on the item page | Press it. The item leaves search, claimants and alerted reporters see that staff are locating it, the claim stops expiring, and it appears on the supervisor page. Press "Found it" when it turns up |
| Another staff member approved it a moment earlier | "This item was already returned" | Nothing. The row lock prevented a double handover |
| The passenger disputes a rejection | The claim, now final | Give them the operator's help contact and tell the supervisor through the usual staff channel. The supervisor can take a new claim in person if they agree |

## 8. Counter and central office staff: transfers

### At a glance

```mermaid
flowchart TD
  A["Transfers due on the home screen"] --> B["Pack the items and mark them sent"]
  B --> C["Claimants and alerted reporters get item_moved"]
  C --> D{"Arrives within 72 hours?"}
  D -->|Yes| E["Central office marks it received and types the shelf"]
  E --> F["item_ready to claimants, item matched again"]
  D -->|Wrong item or counter, before overdue| G["Sending counter cancels the transfer"]
  G --> A
  D -->|No| H["Overdue: out of search, on the supervisor page"]
  H -->|Turns up late| E
  H -->|Never found| I["Supervisor disposes of it, claimants are told"]
```

### When it goes well

1. The Rajiv Chowk home screen shows "4 transfers due". Staff pack the items, open Transfers and mark each one sent to Kashmere Gate. Items with a claim ready for collection stay off the list for up to 48 hours, and items marked missing can't be sent.
2. Claimants and alerted reporters get `item_moved`, and their pages show "On its way".
3. At Kashmere Gate, the home screen shows "4 transfers arriving". Staff mark each one received and type its shelf location. Claimants who have answered get `item_ready`, their collection clock restarts, and each item is checked again against open reports.

### When it doesn't

| What happens | What staff see | What they can do |
|---|---|---|
| They sent the wrong item, or to the wrong counter | "Cancel transfer" on the sending counter's list, until the item is received or the transfer is overdue, and only with the item back in hand | Cancel it. Claimants who answered get `item_ready` and alerted reporters get `item_moved`. Send it again correctly. Once overdue, it can only arrive or be disposed of |
| An item arrives that was never marked sent | It isn't in the arriving list | Ask the sending counter to mark it sent, then receive it |
| An item marked sent doesn't arrive | After 72 hours it's overdue: it leaves search and appears on the supervisor page with its open claim count | Search for it. Claimants see "delayed", and their claims don't expire |
| It turns up late | It's still `in_transit` | Receive it as normal. It's matched again, so reports filed while it was overdue are checked |

## 9. Supervisor

### At a glance

```mermaid
flowchart TD
  A["Morning: supervisor overview"] --> B{"What needs attention?"}
  B -->|Paused claims| C{"Was it abuse?"}
  C -->|Yes| C1["Leave claims paused"]
  C -->|No| C2["Resume online claims"]
  B -->|Flagged account| D["Review, then clear the flag"]
  B -->|Overdue transfer or missing item| E["Trace it, or dispose of it with a reason"]
  B -->|Unclaimed items| F["Record disposal as the operator's policy says"]
  B -->|Duplicate records| G["Void one, naming the record that stays"]
  B -->|Disputed rejection| H["Review the proof, maybe a new assisted claim"]
  B -->|Unusual staff activity| I["Talk to them, deactivate if needed"]
```

### When it goes well

1. Each morning the supervisor opens `/staff/supervisor`, which covers every counter. It shows:
   - overdue transfers, items missing from their shelf, unclaimed items and paused claims
   - staff-assisted claims per item, per staff member and per recorded account, and staff-filed reports per staff member
   - flagged accounts, failed notifications and hidden-detail views outside any claim
   - approvals made against the recommendation, and "This isn't mine" counts
2. They look into each paused item. If the burst of attempts was abuse, they leave claims paused. If the claims were genuine, they resume online claims. They clear a flag after review, and record disposal for unclaimed items as the operator's policy says.
3. A supervisor can file a walk-in lost report too. They pick the network first, because they cover all of them.
4. When someone joins a counter, they add them under "Staff accounts" on `/staff` with their email and a counter. The system emails them the sign-in page and a temporary password, and they choose their own the first time they sign in. When someone leaves, they deactivate the account.

### When it doesn't

| What happens | What they see | What they can do |
|---|---|---|
| A transfer never arrives | The overdue list, with each item's open claim count | Confirm and dispose of it with a reason. Its claimants get `claim_update` saying it couldn't be returned |
| A staff member forgets their password | "Forgot your password?" on the sign-in page, and a "New password" button next to their name on `/staff` | Tell them to use the link on the sign-in page. If they can't, press the button. The system emails them a new temporary password, the old one stops working and any open session ends |
| An item stays missing from its shelf | The missing list, with how long each item has been missing | Dispose of it with the method `other` and a reason such as "lost from shelf", or have staff mark it found |
| The same item was logged twice and both records are confirmed | The duplicate-photo warning staff reported, or two matching records | Void one, naming the record that stays. Open claims on the voided record close without using a try, and their message links to the record that stays. Alerts for reports filed before the surviving record was handed in move to it, with a fresh `match_found` and no "no longer available" message. Other alerted reporters get `match_closed` |
| One person keeps making staff-assisted claims | Assisted claims per recorded account and per staff member, and items with two or more | Check the proof recorded for each and talk to the staff involved. Rejected assisted claims with a recorded account count towards that account's flag |
| A staff member keeps approving against the recommendation | Those approvals listed per staff member, with reasons | Talk to them. Deactivating an account can't be undone in the capstone, so it's a last step |
| A staff member views hidden details outside claims a lot | The views list, per staff member per day. Routine item page visits don't appear, because hidden details load only on request | Ask why. Deactivate if needed |
| A passenger disputes a rejection | The final claim, its answers and the staff reason | Review the proof. If they agree, they take a new staff-assisted claim and decide it. A supervisor can do this at any counter |
| A passenger says the item went to the wrong person | The handover record: collector, ID type, last 4 digits, proof checked | Follow the operator's process outside the system. The handover can't be undone in the system, and the passenger's report stays open |
| Emails keep failing | Failed notifications, with the error class | Tell whoever runs the deployment, since email settings are environment variables. In-app alerts still reach passengers |

## 10. Someone claiming what isn't theirs

This journey shows what the design gives away and what it doesn't. Here a good experience for this person is a bad outcome.

```mermaid
flowchart TD
  A["Searches: summaries only, never a phone's photo"] --> B["Starts a claim, same questions as everyone"]
  B --> C["Guesses or picks Not sure, never sees a verdict"]
  C --> D["At the counter, can't unlock it or show proof"]
  D --> E["Rejected, and the reason says nothing about answers"]
  E --> F{"Tries again?"}
  F -->|Same item| G["2 tries per account, 5 answered claims pause the item"]
  F -->|Other items| H["3 failures in 7 days flag the account"]
  G --> I["Only the counter is left, and only with physical proof"]
```

1. They search "phone" and see summaries: category, colour, counter. Phones never show a photo.
2. They start a claim and get the same questions every claimant gets. Another claim from another account shows nothing new.
3. They guess, or press "Not sure". They never see whether an answer was right: the page only says "Checking your answers", then "Go to the counter".
4. At the counter, staff see `unlikely_owner` and the checklist asks them to unlock the phone. They can't, and staff reject with "The proof didn't match the item". The reason says nothing about which answers were wrong.
5. Each account gets 2 attempts per item. Five answered online claims on one item, from any accounts, the owner's included, pause online claims. Three failed claims on different items within 7 days flag the account.
6. Once out of online attempts, the message only suggests the counter if they have physical proof. A staff-assisted claim needs that proof. Their account is recorded on it only if they prove it with a code, and then a rejection counts towards their flag. The supervisor sees assisted claims per item, per staff member and per account.
7. Giving staff someone else's email gets them nothing: an assisted claim never appears on any account's `/me` and sends no messages.
8. A claim code seen over someone's shoulder doesn't help: whoever collects needs photo ID with the nominated name and the full proof checklist.

What they could still learn: which kinds of detail exist ("What name is written on it?" tells them a name is written on it). Section 10 accepts that. The finder, who held the item, knows the answers, and physical proof is the control against them. If a generated question gave its answer away before staff withdrew it, their answer to it stops counting.

## 11. Limits the design accepts

Each of these stays, and each journey above shows how the design softens it:

- **An item nobody handed in can't be found.** The coverage line says which counters are included, `/me` shows the report is still being checked, renewal keeps it looking, and "Other things you can do" gives practical steps.
- **The finder knows the hidden details.** Physical proof and the staff decision are the control.
- **The owner has to come to the counter, or nominate a collector who meets the same checklist.** Pages show "Open now", the location note, a map link and a collect-by date. Items with a claim ready for collection are held back from transfer, and reminders go out before claims expire.
- **Walk-ins without email get no alerts.** The slip has the report or claim code, the counter's phone number and the report's closing date, and any counter of the operator can look the report up. A public status page and WhatsApp come later.
- **A person with a dead phone can't prove an account is theirs at the counter.** Staff can't send them an email code they can read, so their online claim gets the neutral "handed over at the counter" message instead of "You collected this item", and a report not linked by its code stays open until they withdraw it.
- **Rejections and handovers are final in the system.** Disputes go to the operator's help contact, and a supervisor can take a new claim in person.
- **A report covers one network.** Losing something between two networks means filing two reports.
- **Opening hours don't record holidays.** Pages say hours may differ on public holidays.
