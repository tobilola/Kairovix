CREATE EXTENSION IF NOT EXISTS btree_gist;
CREATE TABLE IF NOT EXISTS users (
    email text PRIMARY KEY CHECK (email = lower(trim(email))),
    lab text NOT NULL DEFAULT 'Unassigned',
    role text NOT NULL DEFAULT 'member' CHECK (role IN ('member','admin')),
    password_hash text,
    session_version integer NOT NULL DEFAULT 1,
    disabled boolean NOT NULL DEFAULT false,
    firebase_uid text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE IF NOT EXISTS account_codes (
    email text PRIMARY KEY REFERENCES users(email) ON DELETE CASCADE,
    digest text NOT NULL,
    expires_at timestamptz NOT NULL
);
CREATE TABLE IF NOT EXISTS auth_limits (
    bucket text PRIMARY KEY,
    window_start timestamptz NOT NULL DEFAULT now(),
    attempts integer NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS bookings (
    id text PRIMARY KEY,
    name text NOT NULL,
    email text NOT NULL,
    lab text NOT NULL,
    equipment text NOT NULL,
    slot text NOT NULL DEFAULT '',
    starts_at timestamp NOT NULL,
    ends_at timestamp NOT NULL,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (starts_at < ends_at),
    CHECK ((equipment = 'IncuCyte' AND slot IN ('Top Left','Top Right','Middle Left','Middle Right','Bottom Left','Bottom Right')) OR
           (equipment = 'Fume Hood' AND slot IN ('Fume Hood 1','Fume Hood 2')) OR
           (equipment NOT IN ('IncuCyte','Fume Hood') AND slot = '')),
    EXCLUDE USING gist (equipment WITH =, slot WITH =, tsrange(starts_at, ends_at, '[)') WITH &&)
);
CREATE INDEX IF NOT EXISTS bookings_lab_idx ON bookings(lab, starts_at);
CREATE INDEX IF NOT EXISTS bookings_email_idx ON bookings(email);
CREATE TABLE IF NOT EXISTS firebase_booking_archive (
    id text PRIMARY KEY,
    original jsonb NOT NULL,
    import_status text NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
-- Non-password source metadata retained for verification. Legacy password hashes
-- live only in users.password_hash and are replaced on successful login.
CREATE TABLE IF NOT EXISTS firebase_user_archive (
    uid text PRIMARY KEY,
    original jsonb NOT NULL,
    imported_at timestamptz NOT NULL DEFAULT now()
);
