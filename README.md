# Kairovix — Render + PostgreSQL

Smart Lab Equipment Scheduler · Powered by TOBI HealthOps AI

Migrated from the supplied August 2025 Kairovix Streamlit source. The production runtime has no Firebase dependency. The separate migration utility is the only component requiring Firebase access.

## 1. Deploy on Render (staging first)

1. Back up the current GitHub branch and create a new branch (e.g. `render-postgres`). Copy the files from this directory into the repository root, including hidden `.streamlit/config.toml` and `.gitignore`. Never commit credentials or exported records.
2. In Render, create a **paid Postgres database** named `kairovix-db`, database `kairovix`. Select your existing project's region. Create a Web Service connected to the new branch in the same region. Python 3.12 is the intended runtime. Use a paid web service for production and for SMTP/shell access.
3. Use these settings:

   Build command: `pip install -r requirements.txt`

   Start command: `python -c "from database import init_db; init_db()" && streamlit run app.py --server.address=0.0.0.0 --server.port=$PORT --server.headless=true`

   Health check: `/_stcore/health`

4. Set `DATABASE_URL` to the database's **Internal Database URL**. Set `ADMIN_EMAIL` to the existing administrator's email (from your original app). Set `LAB_TIMEZONE` to `America/New_York` if the lab operates in Buffalo. No Firebase secrets are needed in the web service.
5. Deploy the new branch. The start command creates the schema. `render.yaml` is an optional alternative using Render Blueprints: it proposes paid Starter web compute, Ohio, paid 0.1c-256mb Postgres, 1GB storage, and blocks external DB connections. Review region, plan, disk size, and charges before approving; do not create duplicate resources if you configured them manually. Set `ADMIN_EMAIL` when prompted.

## 2. Move your existing Firebase records

Do not delete Firebase, revoke its service account, or enable live bookings on the new service before the final migration. Stop new bookings on the old app for the final export, including signups/changes, then take a fresh backup. Work from a trusted workstation; do not paste credentials into chats or commit them.

Install migration-only dependencies in a virtual environment:

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements-migration.txt
```

Windows PowerShell: activate with `.venv\Scripts\Activate.ps1`; set variables with `$env:NAME = 'value'`.

Set `GOOGLE_APPLICATION_CREDENTIALS` locally to the path of your Firebase service-account JSON with Firestore read and Firebase Auth user-list permissions. Set `DATABASE_URL` locally to Render's **external** database URL (require SSL, e.g. append `?sslmode=require` if no query parameters). In the Render database's Networking settings temporarily allow only your workstation's public IP, then remove it after import. Alternatively, run the migration from a trusted same-region paid Render shell using the internal URL and a securely mounted temporary credential and backup; do not keep the backup on ephemeral storage. The Blueprint defaults to no external connections; change the allowlist temporarily if migrating locally.

```bash
# Export only; keep this backup offline and encrypted.
python migrate_firebase.py --backup firebase-backup-final.json --backup-only
# Dry run; rolls back data changes, may initialize tables.
python migrate_firebase.py --from-backup firebase-backup-final.json --report migration-report-dry.json
# After reviewing counts/issues, commit the same export.
python migrate_firebase.py --from-backup firebase-backup-final.json --apply --report migration-report-final.json
```

The script reads only the `bookings` collection and Firebase Auth users (the services used by the supplied app). It preserves booking IDs, original booking JSON, dates/times, lab, email, equipment, slot and timestamp. User email, Firebase UID and disabled status are migrated; original provider, verification, name and phone metadata are in the private backup. Firebase password hashes are **not** imported; existing users activate a new password. The script never writes to Firebase. The original app uses local wall-clock times without timezone offsets, so these are stored as `timestamp without time zone` to avoid shifting old reservations. Verify the original lab timezone.

The dry run detects conflicting/malformed records and missing/duplicate emails. It rolls back all imported data if issues occur. Review the private report, correct the export or source and retry. `--allow-archive-only` is an explicit exception for reviewed historical problems: valid rows are committed, rejected bookings remain in `firebase_booking_archive` (not available as active reservations), and rejected users remain in the private source backup. Do not approve this if it would drop an active reservation. Re-running an already imported backup skips known booking IDs and user identities; it does not synchronize changes/deletions. Use a fresh target for rehearsals and the final snapshot. Unknown source collections, subcollections, files, or custom claims are not migrated by this utility; inspect Firebase for any additional data before decommissioning it.

## 3. Activate accounts and administrator

Run after importing existing users. Use the paid Render service's Shell (or a trusted workstation with external URL and allowlist). The `ADMIN_EMAIL` environment variable must match the original administrator. If you did not use a Blueprint, configure it manually.

```bash
python manage.py invite "$ADMIN_EMAIL" --admin --lab 'Adelaiye-Ogala Lab'
```

Copy the private one-time code from the terminal; on the app open **Create Account / Forgot Password / Activate**, enter that email and code, and choose a new password of at least 12 characters. Then sign in. Codes expire after an hour. Never publish codes. Do not promote an account unless you have independently verified the email owner's identity.

Existing users and new members can receive operator-issued invitations/reset codes:

```bash
python manage.py invite member@buffalo.edu --lab 'Adelaiye-Ogala Lab'
python manage.py set-lab member@buffalo.edu 'Adelaiye-Ogala Lab'
python manage.py disable member@buffalo.edu
```

Only send an invitation/reset code securely to a verified account owner. Users with unmapped lab emails are `Unassigned` and see only their own bookings. The original known email and Buffalo domain mapping is retained in `settings.py`; confirm that all members of this domain should see this lab's bookings, or remove the domain mapping and manually assign labs before deployment. Lab names are no longer self-editable, because the original self-edit feature could grant access to other labs' records. For imported users, review lab assignments (historical booking lab values are retained but do not automatically grant membership). Admin permissions come from the database role; no public form assigns admin rights. Passwords use Argon2id; reset/activation codes are hashed, expire, and can be used once; rate limiting is database-backed. Password resets invalidate old sessions on next rerun. Authentication is a new implementation and needs staging/security review before use with sensitive records.

### Optional self-service signup and password reset

Configure these secret environment variables on Render: `SMTP_HOST`, `SMTP_PORT` (587 STARTTLS or 465 TLS), `SMTP_USER`, `SMTP_PASSWORD`, `SMTP_FROM`. The application then exposes email-based signup and forgot-password buttons. Email ownership is established by entering a code sent to that email. A provider account with verified sender is required. Without SMTP, account creation/reset is manual through `manage.py`. Render free web services block ports 465 and 587, so use a paid web service or manual invitations. Do not store SMTP secrets in the repo. Test email delivery and verify provider policies.

## 4. Acceptance checklist before switching users

- Verify user counts and booking counts against the private Firebase export; inspect migration issues and archived-only records.
- Activate the administrator, activate a test member, reset password, verify old session is rejected on rerun, log out; test invalid credentials and codes.
- Verify lab permissions, including an unassigned member and different lab. Verify intended Buffalo domain membership policy.
- Book the ten original equipment types, including six IncuCyte tray slots and two Fume Hoods. Test concurrent bookings for same slot: one must fail; adjacent time ranges and different slots must succeed.
- Verify booking dates/times and calendar including multi-day events, equipment/date filters, analytics, CSV and admin deletion confirmation.
- Back up PostgreSQL, verify restore procedure, restrict external DB connections, and announce new URL. Keep the original Firebase backup and original deployment until the new service is accepted. Do not run both systems accepting bookings simultaneously; rollback requires reconciliation of any new PostgreSQL records.

## 5. Tests and implementation notes

`python -m unittest discover -s tests -v` runs pure unit tests and, if `TEST_DATABASE_URL` is set, optional integration tests against a **disposable** PostgreSQL test database. Never point these tests at production. Install runtime requirements first for integration tests.

The supplied source had Firebase login, signup/reset, multi-lab filtering, ten equipment types, IncuCyte and Fume Hood slots, calendar, analytics, CSV and admin deletion. This rewrite retains those workflows with the disclosed membership and activation changes. Availability updates immediately outside a Streamlit form; calendar uses actual booking times instead of midnight dates; peak-hour charts use 24-hour values. A PostgreSQL GiST exclusion constraint rejects overlapping reservations for each equipment/slot, including concurrent inserts. PostgreSQL supports `btree_gist` on Render. Booking periods use half-open intervals (end time can equal the next booking's start). The original application treats equipment as global shared resources across labs; this is retained.

This package was syntax-checked and pure tests run locally. The creation environment did not have PostgreSQL, psycopg, Streamlit, or Firebase Admin installed and could not download dependencies. Real database, UI, SMTP and live migration tests are still required. No existing data was accessed or transferred.

Official references: https://render.com/docs/web-services · https://render.com/docs/postgresql-creating-connecting · https://render.com/docs/blueprint-spec · https://render.com/docs/postgresql-extensions · https://render.com/docs/free
