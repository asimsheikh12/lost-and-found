import { Banner } from "@/components/banner";
import Link from "next/link";
import { Counters, HowItWorks, SectionTitle } from "@/components/passenger-info";
import { Accordion, AccordionContent, AccordionItem, AccordionTrigger } from "@/components/ui/accordion";
import { Card, CardContent } from "@/components/ui/card";
import { serverApi } from "@/lib/api";

export const metadata = { title: "Help · Lost and found" };

const QUESTIONS: [string, React.ReactNode][] = [
  ["Does it cost anything?", "No. Searching, reporting and collecting are free, and staff will never ask you to pay."],
  [
    "What do I bring to collect an item?",
    "Photo ID with your name: Aadhaar, PAN card, passport, driving licence or voter ID. For a phone, laptop or anything valuable, staff may also ask you to unlock it or show the box or bill.",
  ],
  [
    "Can someone else collect it for me?",
    "Yes. Name them on your claim. They bring their own photo ID showing that name, and the same proof you would.",
  ],
  [
    "My item isn't listed. What now?",
    <>
      Items often arrive a day or two later. <Link href="/report" className="font-medium underline">Tell us what you lost</Link> and we&apos;ll check every new item
      against it and email you if one looks like yours.
    </>,
  ],
  [
    "How long are items kept?",
    "Items stay at the counter until their owner collects them. After about 30 days each network may move unclaimed items on under its own rules, such as donation or auction.",
  ],
  [
    "Why do some items have no photo?",
    "Staff only show a photo when it gives nothing private away. Phones, laptops, wallets and ID documents never have one. Some details stay hidden too, so that only the real owner can describe them.",
  ],
];

export default async function HelpPage() {
  const { data: counters, response } = await (await serverApi()).GET("/service-counters");
  if (!counters) throw new Error(`Counters lookup failed with ${response.status}`);

  return (
    <>
      <Banner>
        <h1 className="text-3xl font-semibold tracking-tight sm:text-4xl">Help</h1>
        <p className="mt-2 text-lg text-sky-ink">How finding and collecting your things works, and where the counters are.</p>
      </Banner>

      <HowItWorks />

      <section className="mt-14">
        <SectionTitle>Questions</SectionTitle>
        <Card>
          <CardContent>
            <Accordion type="single" collapsible>
              {QUESTIONS.map(([question, answer]) => (
                <AccordionItem key={question} value={question}>
                  <AccordionTrigger className="text-base">{question}</AccordionTrigger>
                  <AccordionContent className="text-muted-foreground">{answer}</AccordionContent>
                </AccordionItem>
              ))}
            </Accordion>
          </CardContent>
        </Card>
      </section>

      <Counters counters={counters} />
    </>
  );
}
