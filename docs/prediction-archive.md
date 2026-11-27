# Local prediction archive

Open **Prediction Data** in the workspace sidebar, or `/prediction-data`.
The archive lives at `models/prediction_archive/` inside the project. It does not connect to MongoDB,
send orders, train models, or replace the source databases. It is excluded from Git.

## Contents

- `predictions.db`: searchable copies of Chart predictions, Research Autopilot forecasts, daily signals,
  historical replay predictions, controlled challengers and diagnosis walk-forward outputs.
- `files/`: checksum-addressed copies of the original compressed prediction files, research reports,
  frozen-model manifests and diagnosis reports. A baseline copied into a comparison counts once only
  when its experiment identity and complete uncompressed CSV bytes match the original replay.
- SQLite metadata retains Chart model records, candidate manifests, decision contexts and missing-forecast audits.
  Forward records include their available entry/exit quotes, source/settlement receipts and cost heads.
  Daily records include their available Scorekeeper result. Chart records retain timing and exact available
  source/target candles. Original CSV field values are preserved, including empty calibration fields.

Different models predicting the same candle are separate records, not independent market observations.
Older late and timing-unverified calls are retained without being labelled verified successes/failures.
Previously unseen dates or predictions that were never saved are not fabricated. Reports that retained only
aggregate metrics remain reports; individual predictions cannot be recovered from those totals.

## Update and verify

The normal `start.bat` server copies new saved calls and updated outcomes every 60 seconds. Initial historical
import takes longer. The archive does not collect new market data while the computer is off. Existing records
survive source files disappearing; failed imports are reported in the tab and retried.

```powershell
.\.venv\Scripts\python.exe -m app.prediction_archive sync
.\.venv\Scripts\python.exe -m app.prediction_archive verify
```

Sources are read with consistent read-only SQLite transactions, one database at a time. The archive uses an
OS process lock, source-level transactions, WAL and full synchronous commits. A failed file import rolls back
its records. File copies are verified before being published; `verify` checks SQLite integrity, retained-file
SHA-256 hashes and all prediction document sizes. It does not independently validate model quality.

Signed-in users can filter by source, timeframe and instrument, page through records, inspect original fields,
and download the filtered selection as gzip-compressed JSON Lines. Downloads stream a consistent archive
snapshot. No broker credentials or user-account tables are copied. Existing complete-backup tooling includes
the archive database and retained files; restore puts the database back under `models/prediction_archive/`.

## Optional MongoDB capacity estimate

The page is local-only. BSON size is measured for the exact export shape:
`{"_id": "record ID", "dataset": "source ID", "record": {"original": "fields"}}`.
The estimate uses 500,000,000 bytes, reserves 20%, and assumes 100–300 index bytes per document. Index size
is not measured; actual indexes, other collections and schema changes affect capacity. The estimate excludes
the source files, model artifacts and supporting metadata tables. Local SQLite/file size is shown separately.

MongoDB Atlas Free advertises 512 MB for uncompressed documents plus their indexes. Gzip file sizes do not
measure this quota. Sources: [Free cluster limits](https://www.mongodb.com/docs/atlas/reference/free-shared-limitations/)
and [storage usage](https://www.mongodb.com/docs/atlas/reference/faq/storage/).
