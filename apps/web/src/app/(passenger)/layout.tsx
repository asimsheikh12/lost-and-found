import type { Metadata } from "next";
import Link from "next/link";
import { LanguageProvider } from "@/components/language-provider";
import { getLanguage, getStrings } from "@/lib/language";
import { setLanguageAction } from "./language-action";

export async function generateMetadata(): Promise<Metadata> {
  const t = await getStrings();
  return { title: t.siteName, description: t.siteDescription };
}

export default async function PassengerLayout({ children }: { children: React.ReactNode }) {
  const language = await getLanguage();
  const t = await getStrings();
  const other = language === "hi" ? "en" : "hi";
  return (
    <div lang={language} className="mx-auto flex min-h-dvh max-w-2xl flex-col px-4">
      <header className="flex items-baseline gap-4 py-4">
        <Link href="/" className="mr-auto text-lg font-semibold">
          {t.siteName}
        </Link>
        <Link href="/me" className="underline">
          {t.yourItems}
        </Link>
        <form action={setLanguageAction.bind(null, other)}>
          <button lang={other} className="underline">
            {other === "hi" ? "हिंदी" : "English"}
          </button>
        </form>
      </header>
      <main className="flex-1">
        <LanguageProvider language={language}>{children}</LanguageProvider>
      </main>
      <footer className="py-6 text-sm text-neutral-600 dark:text-neutral-400">{t.free}</footer>
    </div>
  );
}
