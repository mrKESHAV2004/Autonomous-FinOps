import type { Metadata } from "next";
import Link from "next/link";
import { SiteFooter, SiteHeader } from "@/components/site/SiteChrome";
import { BASE_OPEN_GRAPH, BASE_TWITTER, REPO_URL, SITE_URL } from "@/lib/site";
import "../landing.css";

// Every number on this page comes from version-5/src/finops_core (resources.py, rules.py,
// detection.py, forecast_baseline.py, schema.py). Change them together.

const TITLE = "How it finds idle cloud resources";
const DESCRIPTION =
  "The rules behind Autonomous-FinOps: how it reads a FOCUS billing export, flags idle EBS volumes, load balancers, stopped instances and overpriced resources, and forecasts cloud spend.";

export const metadata: Metadata = {
  title: TITLE,
  description: DESCRIPTION,
  alternates: { canonical: "/how-it-works" },
  openGraph: { ...BASE_OPEN_GRAPH, url: "/how-it-works", title: TITLE, description: DESCRIPTION },
  twitter: { ...BASE_TWITTER, title: TITLE, description: DESCRIPTION },
};

const RULES = [
  {
    id: "unattached_ebs",
    name: "Unattached EBS volume",
    when: "A volume (vol- id, or an EBS volume by name) is billed but recorded zero usage.",
    waste: "The whole cost",
  },
  {
    id: "idle_elb",
    name: "Idle load balancer",
    when: "An ALB, NLB or classic ELB is billed with zero processed traffic.",
    waste: "The whole cost",
  },
  {
    id: "stopped_instance",
    name: "Stopped instance",
    when: "A compute instance (i- or vm- id) keeps billing for its allocation and storage with zero hours used.",
    waste: "The whole cost",
  },
  {
    id: "idle_ip",
    name: "Idle Elastic IP",
    when: "An Elastic IP allocation (eipalloc- id) is billed with zero recorded usage.",
    waste: "The whole cost",
  },
  {
    id: "old_snapshot",
    name: "Aged snapshot",
    when: "A snapshot has been billed for 90 days or more.",
    waste: "75% of its cost",
  },
];

const CONFIDENCE = [
  { level: "High", when: "Idle, or one of the resource rules above (except an aged snapshot), or overpriced and unusual together." },
  { level: "Medium", when: "Overpriced against its peers, or an aged snapshot." },
  { level: "Low", when: "Only the Isolation Forest ensemble found it unusual." },
];

const ARTICLE_LD = {
  "@context": "https://schema.org",
  "@type": "TechArticle",
  headline: TITLE,
  description: DESCRIPTION,
  url: `${SITE_URL}/how-it-works`,
  isPartOf: { "@id": `${SITE_URL}/#website` },
  about: ["FinOps", "Cloud cost optimization", "FOCUS billing"],
};
// Escape "<" so the JSON can never close the script tag; the content is our own constants.
const ARTICLE_LD_HTML = JSON.stringify(ARTICLE_LD).replace(/</g, "\\u003c");

export default function HowItWorks() {
  return (
    <div className="site">
      <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: ARTICLE_LD_HTML }} />
      <SiteHeader />

      <main className="doc">
        <header className="container doc-hero">
          <p className="signal-id">How it works</p>
          <h1>How Autonomous-FinOps finds idle and overpriced cloud resources</h1>
          <p className="lead">
            It reads a FOCUS billing export, groups the rows into resources, and checks each one against explicit
            rules. A finding is only reported with a dollar amount and the reason it was flagged.
          </p>
        </header>

        <section className="container doc-section" aria-labelledby="input-head">
          <h2 id="input-head">1. What it reads</h2>
          <p>
            Any FOCUS 1.0 style CSV. Two columns are required: a cost column (<code>EffectiveCost</code>,{" "}
            <code>BilledCost</code>, <code>UnblendedCost</code>, <code>Cost</code> or <code>Amount</code>) and a usage
            column (<code>ConsumedQuantity</code>, <code>UsageQuantity</code>, <code>UsageAmount</code> or{" "}
            <code>PricingQuantity</code>). A date column such as <code>ChargePeriodStart</code> and resource
            descriptors are optional; without them, the analysis falls back gracefully.
          </p>
          <p>
            Rows are grouped by <code>ResourceId</code>. When a row has no resource id, it is grouped by service, region
            and account instead. The file needs at least 10 rows. AWS Cost and Usage Reports (CUR 2.0) or FOCUS exports
            can also be read straight from S3 through a read-only cross-account IAM role, so no access keys are stored.
          </p>
        </section>

        <section className="container doc-section" aria-labelledby="rules-head">
          <h2 id="rules-head">2. Resource rules</h2>
          <p>
            Five rules catch the most common forms of cloud waste. Each one, except the snapshot rule, needs the
            resource to have recorded zero usage on every row, not just missing usage.
          </p>
          <table className="spec">
            <thead>
              <tr>
                <th scope="col">Rule</th>
                <th scope="col">Flagged when</th>
                <th scope="col">Counted as waste</th>
              </tr>
            </thead>
            <tbody>
              {RULES.map((r) => (
                <tr key={r.id}>
                  <td>{r.name}</td>
                  <td>{r.when}</td>
                  <td>{r.waste}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        <section className="container doc-section" aria-labelledby="peers-head">
          <h2 id="peers-head">3. Idle and overpriced</h2>
          <p>
            <strong>Idle</strong>: any resource that was billed with zero usage across the whole period. The full cost
            counts as waste.
          </p>
          <p>
            <strong>Overpriced</strong>: each of a resource&apos;s meters (its SKU and usage unit) is compared with the
            other resources on the same meter, and only when there are at least three of them, so a large VM is never
            compared with a small one. Only usage charges are priced: tax, purchases, credits and fixed fees are not. A
            meter is flagged when its cost per unit is at least <strong>3×</strong> the peer median <em>and</em> it is
            a robust outlier among them, with a modified z-score of the log price of <strong>3.5</strong> or more. The
            second test stops SKUs with naturally wide price ranges from being flagged wholesale. Only the cost above
            the peer median, on the flagged meters, counts as waste.
          </p>
        </section>

        <section className="container doc-section" aria-labelledby="ml-head">
          <h2 id="ml-head">4. The machine-learning signal</h2>
          <p>
            Three Isolation Forests, one balanced, one aggressive and one conservative, score every billing row on
            cost, usage, weekday and month features, and on how each row compares with its service&apos;s average.
            The share of rows expected to be unusual adapts to the size and cost spread of the file, between 2% and
            15%.
          </p>
          <p>
            The ensemble supports the rules rather than replacing them. On its own it only raises a Low-confidence
            finding, and only for the part of the cost above the peer median.
          </p>
        </section>

        <section className="container doc-section" aria-labelledby="confidence-head">
          <h2 id="confidence-head">5. Confidence</h2>
          <ul className="rows">
            {CONFIDENCE.map((c) => (
              <li key={c.level}>
                <h3>{c.level}</h3>
                <p>{c.when}</p>
              </li>
            ))}
          </ul>
          <p>Resources with less than one cent of estimated waste are not reported.</p>
        </section>

        <section className="container doc-section" aria-labelledby="forecast-head">
          <h2 id="forecast-head">6. The spend forecast</h2>
          <p>
            Daily spend is forecast with three simple methods: a 7-day moving average, a weekly seasonal model built
            from the last two weeks, and yesterday&apos;s spend carried forward. Each is backtested on recent history,
            and the one with the lowest error wins. If the seasonal model wins but its error on the last held-out week
            is above 50%, or worse than the moving average, it falls back to the moving average. The 95% band comes
            from the spread of the backtest errors.
          </p>
          <p>
            The console shows that baseline beside the run-rate once the flagged waste is removed. An LSTM model can be
            trained offline as well, and its error on held-out days is reported next to the statistical
            baseline&apos;s, so you can see whether it actually does better.
          </p>
        </section>

        <section className="container doc-section" aria-labelledby="people-head">
          <h2 id="people-head">7. A person decides</h2>
          <p>
            Nothing in your cloud changes automatically. Each finding can be snoozed for up to 365 days, marked
            resolved (and checked again against the next upload), or ignored as a false positive with a note. Every
            change is kept in an audit log with who made it and when.
          </p>
        </section>

        <section className="container doc-section doc-cta" aria-labelledby="try-head">
          <h2 id="try-head">Try it or help build it</h2>
          <p>
            The console opens on a sample FOCUS export, so there is nothing to upload first. The project is open source
            and still in progress: the Azure and GCP connectors are stubs, and contributions are welcome.
          </p>
          <div className="actions">
            <Link href="/console" className="btn btn--primary">
              Open the console
            </Link>
            <a href={REPO_URL} className="btn" target="_blank" rel="noopener noreferrer">
              Source on GitHub
            </a>
          </div>
        </section>
      </main>

      <SiteFooter />
    </div>
  );
}
