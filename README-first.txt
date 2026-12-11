KAIROVIX — FIRST STAGE GITHUB FIX (NOT PRODUCTION READY)

Create a separate render-postgres branch before replacing anything.
Replace database.py and requirements.txt; add inventory_firebase.py.
Keep the existing schema.sql, app.py, accounts.py, manage.py and
requirements-migration.txt. Do not delete the old Firebase branch.

The new database.py implements the app's current SQL/authentication interface.
It uses lab-local wall-clock times to match schema.sql and settings.py; dates
include bookings overlapping the selected day. Do not deploy until the source
migration time convention, tests, and access policy are reviewed.

The existing migrate_firebase.py is still incomplete. Do not run --apply.
Run inventory_firebase.py from a trusted local machine, using the existing
requirements-migration.txt and GOOGLE_APPLICATION_CREDENTIALS pointing at a
private service account key. The script prints counts and field names only.
Review the inventory for unexpected sensitive field names before sharing.
It is not a backup and does not migrate records.

No credentials are included. No live database or app tests were possible.
Only Python syntax checking was performed; dependencies are not installed here.
