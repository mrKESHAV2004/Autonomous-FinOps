# Public training data

Real, anonymised FOCUS billing exports used to train and evaluate the model.
The source repos are git submodules under `data/sources/`, pinned to a commit.
The large files (about 700 MB) are Git LFS objects and are not checked out by
`git clone`; fetch them with:

```bash
bash data/fetch_datasets.sh
```

To move both repos to their latest upstream commit, then commit the new pins:

```bash
bash data/fetch_datasets.sh --update
```

```bash
git add data/sources && git commit -m "chore(data): update dataset sources"
```

The script checks each file against the SHA-256 in its LFS pointer at the
pinned commit, so a pin always means the same bytes. Both submodules are
shallow, and the Microsoft toolkit (about 1 GB upstream) is a sparse, blob-less
clone of `src/open-data/` only, so a fresh checkout is about 17 MB of git data
plus the two files. Use the script rather than `git lfs pull`: in the partial
clone, `git lfs pull` lists the whole tree and downloads every blob.
`.gitmodules` sets `ignore = dirty`, because upstream's
`FOCUS-1.0/focus_sample_100000.csv.gz` is committed as a plain file despite its
LFS rule and would otherwise always show as modified.

| File | Source | Licence | Contents |
|---|---|---|---|
| `data/sources/focus-sample-data/FOCUS-1.0/focus_data_table.csv.gz` (496 MB) | [FinOps Foundation FOCUS-Sample-Data](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data/tree/main/FOCUS-1.0), branch `main` | CC BY 4.0 (credit the FinOps Foundation) | 5.49M rows, 44 columns, FOCUS 1.0 |
| `data/sources/finops-toolkit/src/open-data/dataset-examples/EA-Cost-FOCUS_1.0.csv` (204 MB) | [Microsoft FinOps toolkit](https://github.com/microsoft/finops-toolkit/tree/dev/src/open-data/dataset-examples), branch `dev` | MIT | 135k rows, 96 columns (FOCUS 1.0 plus Azure `x_*` columns) |

The same submodules also hold smaller files that need no fetch:
`focus_sample.csv` (1k rows), `focus_sample_10000.csv` and
`focus_sample_100000.csv.gz` in `FOCUS-1.0/`, and Microsoft's reference tables in
`src/open-data/`: `Services.csv` (service name → FOCUS category),
`PricingUnits.csv` (unit normalisation), `ResourceTypes.csv`, `Regions.csv` and
`InstanceSizeFlexibility.csv`.

## Watching for newer data (checked 2026-12-26)

Nothing newer than FOCUS 1.0 has been merged upstream. Open pull requests on
FOCUS-Sample-Data add synthetic FOCUS 1.2 and 1.3 samples for AWS, Azure and GCP,
1,000 rows per provider ([#6](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data/pull/6),
[#7](https://github.com/FinOps-Open-Cost-and-Usage-Spec/FOCUS-Sample-Data/pull/7)),
and 1.1–1.4 samples (#5). Once merged they arrive as new `FOCUS-*` folders on
`--update`; the script lists the folders it finds. They are small and generated,
so use them for schema tests, not training. Google publishes no public sample
of its FOCUS export; real GCP data has to come from a billing account's own
BigQuery export.

## What is in them (profiled 2026-12-21)

| Provider | Dates | Rows | Resources | Sub-accounts |
|---|---|---|---|---|
| AWS (multicloud file) | 2024-09-01 to 09-30, hourly | 5,181,336 | 562,326 | 174 |
| Oracle (multicloud file) | 2024-09-01 to 09-30 | 36,416 | 877 | 4 |
| Microsoft (multicloud file) | 2024-09-01 to 09-19 | 270,492 | 642 | 12 |
| Google Cloud (multicloud file) | 2024-03-20 to 03-21 | 115 | 0 | 1 |
| Azure (toolkit file) | 2024-06-01 to 06-19, daily | 135,272 | 642 | 12 |

## Caveats

- **The Microsoft rows in the multicloud file are the Azure toolkit file again.** They have the same 642 resource IDs, dates moved from June to September, and twice the rows per resource and SKU, so Azure cost is double-counted there. For Azure, use `azure-ea-focus-1.0.csv` and drop `ProviderName == "Microsoft"` from the multicloud file.
- **The Google slice is unusable:** 115 rows, no resource IDs, zero cost.
- **AWS cost is anonymised to small amounts** (about $2k for the month across 5.2M rows). Relative patterns are usable; absolute dollar figures are not.
- **Each provider has at most 30 days.** That is enough to test idle-resource detection, but not enough history to train a long-range forecast.
