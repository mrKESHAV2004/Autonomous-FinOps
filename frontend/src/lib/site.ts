// Public URLs and identity shared by metadata, the sitemap, robots.txt and page links.
import type { Metadata } from "next";

const DEFAULT_SITE_URL = "https://autonomousfinops.keshavshrimali.com";

/** Canonical origin. Override with NEXT_PUBLIC_SITE_URL (no trailing slash) for another deploy. */
export const SITE_URL = (process.env.NEXT_PUBLIC_SITE_URL ?? DEFAULT_SITE_URL).replace(/\/+$/, "");

export const SITE_NAME = "Autonomous-FinOps";
export const SITE_DESCRIPTION =
  "Reads FOCUS billing exports, flags idle and overpriced cloud resources with the reason, and forecasts spend with and without the waste.";

export const REPO_URL = "https://github.com/mrKESHAV2004/Autonomous-FinOps";

export const AUTHOR = {
  name: "Keshav Shrimali",
  url: "https://keshavshrimali.com",
  github: "https://github.com/mrKESHAV2004",
} as const;

/** Bump when page content changes; used as the sitemap's lastmod. */
export const CONTENT_UPDATED = new Date("2026-11-30");

export const OG_IMAGE = {
  url: "/og.jpg",
  width: 1200,
  height: 630,
  type: "image/jpeg",
  alt: "Autonomous-FinOps: $1,420.50 a month on a server nobody uses.",
} as const;

// Next merges metadata shallowly: a page that sets openGraph or twitter replaces the
// layout's whole object, so pages spread these bases to keep the image and card type.
export const BASE_OPEN_GRAPH = {
  type: "website",
  siteName: SITE_NAME,
  locale: "en_US",
  images: [{ ...OG_IMAGE }],
} satisfies NonNullable<Metadata["openGraph"]>;

export const BASE_TWITTER = {
  card: "summary_large_image",
  images: [OG_IMAGE.url],
} satisfies NonNullable<Metadata["twitter"]>;
