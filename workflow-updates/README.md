# Workflow updates (manual move needed)

GitHub does not let apps/API integrations create or edit files under
`.github/workflows/` (they need a special `workflows` permission), so the three
updated workflow files are staged here instead:

- `check.yml` — self-test first, 45-minute timeout, history push retry, WORKER_API_SECRET
- `deploy-worker.yml` — verifies the cron step result, 15-minute timeout
- `test.yml` — NEW: runs both offline test suites on every push and PR

To apply: move each file to `.github/workflows/<same name>` (replace the old
ones) in the GitHub web UI or locally, then delete this folder.
