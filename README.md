# Hospital Bulk Processing API

Takes a CSV of up to 20 hospitals, creates each one through the
[Hospital Directory API](https://hospital-directory.onrender.com/docs), and activates
the batch once all of them exist.

## Run it

With Docker:

```bash
docker compose up --build
```

If port 8000 is taken, use `HOST_PORT=8080 docker compose up --build`.

Without Docker (Python 3.12):

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload
```

Interactive docs are at http://localhost:8000/docs. Run the tests with `pytest`; they use
a fake directory and never touch the real one.

## Endpoints

| Endpoint | Purpose |
|---|---|
| `POST /hospitals/bulk` | Create and activate the hospitals in a CSV |
| `GET /hospitals/bulk/{batch_id}` | Progress or final result |
| `POST /hospitals/bulk/{batch_id}/resume` | Retry whatever did not finish |
| `POST /hospitals/bulk/validate` | Check a CSV without creating anything |
| `GET /health` | Health check |

```bash
curl -F file=@sample.csv http://localhost:8000/hospitals/bulk
```

```json
{
  "batch_id": "83e4e7cb-5e0c-48ad-846e-54a5aefa5e9b",
  "status": "completed",
  "total_hospitals": 3,
  "processed_hospitals": 3,
  "failed_hospitals": 0,
  "processing_time_seconds": 6.75,
  "batch_activated": true,
  "hospitals": [
    {"row": 1, "hospital_id": 188, "name": "City General Hospital", "status": "created_and_activated"}
  ]
}
```

(`hospitals` is shortened here.)

The request waits for the batch to finish. To get the batch ID straight away and poll for
progress, add `?background=true`, which returns 202. Resume accepts it too.

A batch that ran but has failed rows still returns 200, with `status: "incomplete"` and an
`error` on each failed row. An invalid CSV returns 422 with every problem listed by row.

### CSV format

```
name,address,phone
City General Hospital,"123 Main St, Pune",020-555-0101
```

`phone` is optional. Repeated hospitals (same name and address) are rejected.

## Design decisions

**The CSV is validated in full before anything is created.** A typo in row 15 should not
leave 14 hospitals behind.

**Requests run concurrently, up to a shared limit.** The directory only creates one
hospital per call. The limit covers all uploads together, so many users at once cannot
flood it. Against a fake directory with a 300 ms delay per call, 20 hospitals took 6.4 s
one at a time and 0.9 s with the default limit of 10.

**Retries check the directory first.** A create that times out may still have been saved,
and sending it again would make a duplicate. Before each retry the service fetches the
batch and only sends what is missing. Activation gets a similar check, because the
directory rejects activating a batch twice.

**Failed batches are kept, not rolled back.** Their hospitals stay inactive, and resume
picks up only the unfinished work.

## Limits

- Batches are kept in memory, so a restart loses them and the app must run as a single
  process. To scale out I would move batches to Postgres, processing to a job queue, and
  the request limit to something shared, such as Redis.
- A duplicate is still possible if the directory saves a timed-out request after the
  check. Fixing that fully needs an idempotency key in the directory API.

## Configuration

Set through environment variables; defaults are in `app/config.py`. The useful ones are
`DIRECTORY_URL`, `MAX_CONCURRENT_REQUESTS`, `MAX_ATTEMPTS`, `RETRY_DELAY` and
`DIRECTORY_TIMEOUT`.
