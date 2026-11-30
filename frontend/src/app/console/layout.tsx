import type { Metadata } from "next";
import { BASE_OPEN_GRAPH, BASE_TWITTER } from "@/lib/site";
import { QueryProvider } from "@/providers/query-provider";

// The console page is a client component, so its metadata lives here. Only the console
// fetches data, so the query client is provided here rather than on the public pages.
const TITLE = "Console";
const DESCRIPTION =
  "Triage idle and overpriced cloud resources from a sample FOCUS billing export, and compare spend forecasts with and without the waste.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: "/console" },
  openGraph: { ...BASE_OPEN_GRAPH, url: "/console", title: `${TITLE} · Autonomous-FinOps`, description: DESCRIPTION },
  twitter: { ...BASE_TWITTER, title: `${TITLE} · Autonomous-FinOps`, description: DESCRIPTION },
};

export default function ConsoleLayout({ children }: Readonly<{ children: React.ReactNode }>) {
  return <QueryProvider>{children}</QueryProvider>;
}
