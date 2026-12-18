import { Chat } from "./chat";
import { BackLink } from "@/components/back-link";

export default function ReportChatPage() {
  return (
    <article className="py-8">
      <BackLink href="/report">Report form</BackLink>
      <h1 className="text-2xl font-semibold">Tell us what you lost</h1>
      <p className="mt-2">
        An automated assistant asks a few short questions and looks through the items handed in. It can make mistakes, and nothing is sent until you
        check it.
      </p>
      <Chat />
    </article>
  );
}
