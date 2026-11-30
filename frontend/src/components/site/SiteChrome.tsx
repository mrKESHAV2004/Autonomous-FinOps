import Link from "next/link";
import { AUTHOR, REPO_URL } from "@/lib/site";

// Header and footer shared by the public pages (landing, how it works).
// Section links are absolute ("/#forecast") so they work from any page.

const NAV = [
  { href: "/how-it-works", label: "How it works" },
  { href: "/#forecast", label: "Forecast" },
  { href: "/#sources", label: "Sources" },
];

export function SiteHeader() {
  return (
    <header className="slab">
      <nav className="container" aria-label="Main">
        <Link href="/" className="wordmark" aria-label="Autonomous-FinOps home">
          Autonomous-FinOps
        </Link>
        <ul className="slab-links">
          {NAV.map((item) => (
            <li key={item.href}>
              <Link href={item.href}>{item.label}</Link>
            </li>
          ))}
        </ul>
        <div className="slab-actions">
          <a href={REPO_URL} className="btn btn--nav btn--github" target="_blank" rel="noopener noreferrer">
            GitHub
          </a>
          <Link href="/console" className="btn btn--nav btn--primary">
            Open the console
          </Link>
        </div>
      </nav>
    </header>
  );
}

export function SiteFooter() {
  return (
    <footer className="colophon">
      <div className="container">
        <p>
          Autonomous-FinOps reads FOCUS 1.0 billing exports, flags idle and overpriced resources with the reason, and
          forecasts spend with and without the waste. Recommendations are read-only: nothing in your cloud changes
          without a person. Built by{" "}
          <a href={AUTHOR.url} className="text-link" rel="author">
            {AUTHOR.name}
          </a>
          .
        </p>
        <ul>
          <li><Link href="/how-it-works" className="text-link">How it works</Link></li>
          <li><Link href="/console" className="text-link">Console</Link></li>
          <li><a href={REPO_URL} className="text-link" target="_blank" rel="noopener noreferrer">Source on GitHub</a></li>
          <li><a href={AUTHOR.url} className="text-link" rel="author">keshavshrimali.com</a></li>
        </ul>
      </div>
    </footer>
  );
}
