-- AWS Student Builder Group - GEC Ambikapur
-- Supabase PostgreSQL Normalized Schema (All 17 tables, exact parity with SQLite schema)

-- 1. Website Settings
CREATE TABLE IF NOT EXISTS website_settings (
    setting_key   TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL DEFAULT '',
    value_type    TEXT NOT NULL DEFAULT 'text'
                  CHECK (value_type IN ('text', 'url', 'path', 'boolean', 'textarea')),
    description   TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

-- 2. Members
CREATE TABLE IF NOT EXISTS members (
    id             BIGSERIAL PRIMARY KEY,
    member_code    TEXT DEFAULT '',
    full_name      TEXT NOT NULL,
    email          TEXT NOT NULL,
    personal_email TEXT DEFAULT '',
    phone          TEXT DEFAULT '',
    student_id     TEXT,
    college_name   TEXT DEFAULT '',
    branch         TEXT NOT NULL,
    year_of_study  TEXT NOT NULL,
    member_type    TEXT NOT NULL DEFAULT 'community'
                   CHECK (member_type IN ('founding', 'community')),
    status         TEXT NOT NULL DEFAULT 'active'
                   CHECK (status IN ('active', 'inactive', 'alumni')),
    is_deleted     INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
    deleted_at     TEXT,
    avatar_path    TEXT DEFAULT '',
    bio            TEXT DEFAULT '',
    linkedin_url   TEXT DEFAULT '',
    github_url     TEXT DEFAULT '',
    application_id BIGINT,
    approved_at    TEXT,
    joined_at      TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    created_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_members_email_lower ON members (LOWER(email));
CREATE UNIQUE INDEX IF NOT EXISTS idx_members_student_id_uniq ON members (student_id) WHERE student_id IS NOT NULL AND student_id != '';
CREATE UNIQUE INDEX IF NOT EXISTS idx_members_code ON members (member_code) WHERE member_code IS NOT NULL AND member_code != '';
CREATE INDEX IF NOT EXISTS idx_members_type_status ON members (member_type, status);

-- 3. Founding Member Applications
CREATE TABLE IF NOT EXISTS founding_member_applications (
    id               BIGSERIAL PRIMARY KEY,
    application_code TEXT DEFAULT '',
    full_name        TEXT NOT NULL,
    email            TEXT NOT NULL,
    personal_email   TEXT DEFAULT '',
    phone            TEXT NOT NULL DEFAULT '',
    student_id       TEXT NOT NULL DEFAULT '',
    college_name     TEXT DEFAULT '',
    branch           TEXT NOT NULL,
    year_of_study    TEXT NOT NULL,
    aws_experience   TEXT NOT NULL DEFAULT 'beginner'
                     CHECK (aws_experience IN ('beginner', 'intermediate', 'advanced')),
    skills           TEXT NOT NULL DEFAULT '',
    motivation       TEXT NOT NULL,
    linkedin_url     TEXT DEFAULT '',
    github_url       TEXT DEFAULT '',
    status           TEXT NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'approved', 'rejected')),
    review_notes     TEXT DEFAULT '',
    reviewed_by      TEXT DEFAULT '',
    reviewed_at      TEXT,
    member_id        BIGINT REFERENCES members (id) ON DELETE SET NULL,
    created_at       TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at       TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_fma_code ON founding_member_applications (application_code) WHERE application_code IS NOT NULL AND application_code != '';
CREATE INDEX IF NOT EXISTS idx_fma_status ON founding_member_applications (status, created_at);
CREATE INDEX IF NOT EXISTS idx_fma_email ON founding_member_applications (LOWER(email));

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM pg_constraint WHERE conname = 'fk_members_application_id'
    ) THEN
        ALTER TABLE members
            ADD CONSTRAINT fk_members_application_id
            FOREIGN KEY (application_id)
            REFERENCES founding_member_applications (id)
            ON DELETE SET NULL;
    END IF;
END $$;

-- 4. Events
CREATE TABLE IF NOT EXISTS events (
    id                    BIGSERIAL PRIMARY KEY,
    slug                  TEXT NOT NULL UNIQUE,
    title                 TEXT NOT NULL,
    category              TEXT NOT NULL DEFAULT 'Workshop',
    event_date            TEXT NOT NULL,
    start_time            TEXT DEFAULT '',
    end_time              TEXT DEFAULT '',
    venue                 TEXT NOT NULL,
    short_description     TEXT NOT NULL,
    full_description      TEXT NOT NULL DEFAULT '',
    agenda                TEXT DEFAULT '',
    speaker_name          TEXT DEFAULT '',
    image_path            TEXT DEFAULT '',
    registration_enabled  INTEGER NOT NULL DEFAULT 1 CHECK (registration_enabled IN (0, 1)),
    registration_deadline TEXT,
    registration_url      TEXT DEFAULT '',
    max_participants      INTEGER,
    status                TEXT NOT NULL DEFAULT 'upcoming'
                          CHECK (status IN ('upcoming', 'ongoing', 'completed', 'cancelled')),
    is_featured           INTEGER NOT NULL DEFAULT 0 CHECK (is_featured IN (0, 1)),
    is_published          INTEGER NOT NULL DEFAULT 1 CHECK (is_published IN (0, 1)),
    created_at            TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at            TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_events_status_date ON events (status, event_date);

-- 5. Event Registrations
CREATE TABLE IF NOT EXISTS event_registrations (
    id            BIGSERIAL PRIMARY KEY,
    event_id      BIGINT NOT NULL REFERENCES events (id) ON DELETE CASCADE,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL,
    phone         TEXT DEFAULT '',
    student_id    TEXT DEFAULT '',
    branch        TEXT NOT NULL,
    year_of_study TEXT NOT NULL,
    expectation   TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'registered'
                  CHECK (status IN ('registered', 'attended', 'cancelled')),
    registered_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_event_reg_unique ON event_registrations (event_id, LOWER(email));
CREATE INDEX IF NOT EXISTS idx_event_reg_event ON event_registrations (event_id, status);

-- 6. Announcements
CREATE TABLE IF NOT EXISTS announcements (
    id             BIGSERIAL PRIMARY KEY,
    title          TEXT NOT NULL,
    summary        TEXT NOT NULL,
    content        TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT 'General',
    priority       TEXT NOT NULL DEFAULT 'normal'
                   CHECK (priority IN ('normal', 'important')),
    published_date TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD'),
    expires_at     TEXT,
    image_path     TEXT DEFAULT '',
    is_pinned      INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_announcements_active_date
    ON announcements (is_active, is_pinned DESC, published_date DESC);

-- 7. Media Gallery
CREATE TABLE IF NOT EXISTS media (
    id           BIGSERIAL PRIMARY KEY,
    title        TEXT NOT NULL,
    caption      TEXT DEFAULT '',
    category     TEXT NOT NULL DEFAULT 'Community',
    image_path   TEXT NOT NULL,
    event_id     BIGINT REFERENCES events (id) ON DELETE SET NULL,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1 CHECK (is_published IN (0, 1)),
    uploaded_at  TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_media_published ON media (is_published, category, sort_order);

-- 8. Learning Resources
CREATE TABLE IF NOT EXISTS resources (
    id             BIGSERIAL PRIMARY KEY,
    title          TEXT NOT NULL,
    category       TEXT NOT NULL DEFAULT 'Cloud Fundamentals',
    resource_type  TEXT NOT NULL DEFAULT 'course'
                   CHECK (resource_type IN ('course', 'documentation', 'lab', 'video', 'tool', 'guide')),
    difficulty     TEXT NOT NULL DEFAULT 'beginner'
                   CHECK (difficulty IN ('beginner', 'intermediate', 'advanced')),
    description    TEXT NOT NULL,
    url            TEXT NOT NULL,
    thumbnail_path TEXT DEFAULT '',
    is_featured    INTEGER NOT NULL DEFAULT 0 CHECK (is_featured IN (0, 1)),
    sort_order     INTEGER NOT NULL DEFAULT 0,
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_resources_active ON resources (is_active, category, sort_order);

-- 9. Team Members
CREATE TABLE IF NOT EXISTS team_members (
    id            BIGSERIAL PRIMARY KEY,
    member_id     BIGINT REFERENCES members (id) ON DELETE SET NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL,
    group_type    TEXT NOT NULL DEFAULT 'core'
                  CHECK (group_type IN ('faculty', 'core', 'volunteer')),
    department    TEXT DEFAULT '',
    year_of_study TEXT DEFAULT '',
    bio           TEXT DEFAULT '',
    photo_path    TEXT DEFAULT '',
    email         TEXT DEFAULT '',
    linkedin_url   TEXT DEFAULT '',
    github_url     TEXT DEFAULT '',
    ring_color     TEXT DEFAULT '',
    ring_color_2   TEXT DEFAULT '',
    ring_style     TEXT DEFAULT 'dashed'
                   CHECK (ring_style IN ('dashed', 'dotted', 'solid', 'double', 'none')),
    ring_width     INTEGER NOT NULL DEFAULT 3 CHECK (ring_width >= 1 AND ring_width <= 8),
    ring_speed     INTEGER NOT NULL DEFAULT 13 CHECK (ring_speed >= 3 AND ring_speed <= 40),
    ring_direction TEXT DEFAULT 'normal'
                   CHECK (ring_direction IN ('normal', 'reverse')),
    sort_order     INTEGER NOT NULL DEFAULT 0,
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_team_active_group ON team_members (is_active, group_type, sort_order);

-- 10. Leaderboard
CREATE TABLE IF NOT EXISTS leaderboard (
    id                 BIGSERIAL PRIMARY KEY,
    member_id          BIGINT NOT NULL UNIQUE REFERENCES members (id) ON DELETE CASCADE,
    points             INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    events_attended    INTEGER NOT NULL DEFAULT 0 CHECK (events_attended >= 0),
    badges_count       INTEGER NOT NULL DEFAULT 0 CHECK (badges_count >= 0),
    contributions_note TEXT DEFAULT '',
    is_visible         INTEGER NOT NULL DEFAULT 1 CHECK (is_visible IN (0, 1)),
    updated_at         TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_leaderboard_points ON leaderboard (points DESC, events_attended DESC);

-- 11. Certificate Templates
CREATE TABLE IF NOT EXISTS certificate_templates (
    id           BIGSERIAL PRIMARY KEY,
    template_key TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    category     TEXT NOT NULL DEFAULT 'founding_member'
                 CHECK (category IN ('founding_member', 'participation', 'volunteer', 'speaker', 'organizer', 'core_team', 'appreciation', 'winner', 'other')),
    file_path    TEXT NOT NULL,
    description  TEXT DEFAULT '',
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    width_px     INTEGER NOT NULL DEFAULT 0,
    height_px    INTEGER NOT NULL DEFAULT 0,
    field_config TEXT DEFAULT '',
    uploaded_at  TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at   TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

-- 12. Certificates
CREATE TABLE IF NOT EXISTS certificates (
    id                BIGSERIAL PRIMARY KEY,
    certificate_id    TEXT NOT NULL,
    member_id         BIGINT REFERENCES members (id) ON DELETE SET NULL,
    event_id          BIGINT REFERENCES events (id) ON DELETE SET NULL,
    recipient_name    TEXT NOT NULL,
    recipient_email   TEXT DEFAULT '',
    certificate_type  TEXT NOT NULL DEFAULT 'participation'
                      CHECK (certificate_type IN ('founding_member', 'participation', 'volunteer', 'speaker', 'organizer', 'core_team', 'appreciation', 'winner', 'other')),
    title             TEXT NOT NULL DEFAULT '',
    issue_date        TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD'),
    template_key      TEXT NOT NULL DEFAULT 'default',
    template_id       BIGINT REFERENCES certificate_templates (id) ON DELETE SET NULL,
    member_code_ref   TEXT DEFAULT '',
    pdf_path          TEXT DEFAULT '',
    verification_hash TEXT DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'pending_generation'
                      CHECK (status IN ('pending_generation', 'issued', 'revoked')),
    otp_required      INTEGER NOT NULL DEFAULT 1 CHECK (otp_required IN (0, 1)),
    download_count    INTEGER NOT NULL DEFAULT 0 CHECK (download_count >= 0),
    created_by        TEXT DEFAULT '',
    revoked_at        TEXT,
    created_at        TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at        TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_certificates_code_lower ON certificates (UPPER(certificate_id));
CREATE INDEX IF NOT EXISTS idx_certificates_status ON certificates (status, issue_date DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_certs_active_member_founding
    ON certificates (member_id, certificate_type)
    WHERE member_id IS NOT NULL AND certificate_type = 'founding_member' AND status = 'issued';
CREATE UNIQUE INDEX IF NOT EXISTS idx_certs_active_event_recipient
    ON certificates (event_id, LOWER(recipient_email), certificate_type)
    WHERE event_id IS NOT NULL AND recipient_email != '' AND status = 'issued';

-- 13. Contact & Feedback Messages
CREATE TABLE IF NOT EXISTS contact_messages (
    id         BIGSERIAL PRIMARY KEY,
    full_name  TEXT NOT NULL,
    email      TEXT NOT NULL,
    subject    TEXT NOT NULL,
    message    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'unread'
               CHECK (status IN ('unread', 'read', 'replied')),
    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_contact_status ON contact_messages (status, created_at DESC);

-- 14. Admin Accounts
CREATE TABLE IF NOT EXISTS admins (
    id            BIGSERIAL PRIMARY KEY,
    username      TEXT NOT NULL,
    email         TEXT NOT NULL,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'editor'
                  CHECK (role IN ('super_admin', 'admin', 'editor')),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    updated_at    TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS'),
    last_login    TEXT
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_admins_username_lower ON admins (LOWER(username));
CREATE UNIQUE INDEX IF NOT EXISTS idx_admins_email_lower ON admins (LOWER(email));
CREATE INDEX IF NOT EXISTS idx_admins_role_active ON admins (role, is_active);

-- 15. Failed Login Attempts
CREATE TABLE IF NOT EXISTS login_attempts (
    id           BIGSERIAL PRIMARY KEY,
    identifier   TEXT NOT NULL,
    ip_address   TEXT NOT NULL,
    attempted_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time
    ON login_attempts (ip_address, attempted_at DESC);
CREATE INDEX IF NOT EXISTS idx_login_attempts_id_time
    ON login_attempts (LOWER(identifier), attempted_at DESC);

-- 16. Admin Activity Logs
CREATE TABLE IF NOT EXISTS activity_logs (
    id             BIGSERIAL PRIMARY KEY,
    admin_id       BIGINT REFERENCES admins (id) ON DELETE SET NULL,
    admin_username TEXT NOT NULL DEFAULT 'system',
    action         TEXT NOT NULL,
    module         TEXT NOT NULL DEFAULT 'system',
    description    TEXT NOT NULL DEFAULT '',
    ip_address     TEXT DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_time ON activity_logs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_module ON activity_logs (module, action);

-- 17. Backup History
CREATE TABLE IF NOT EXISTS backup_history (
    id         BIGSERIAL PRIMARY KEY,
    filename   TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    created_by BIGINT REFERENCES admins (id) ON DELETE SET NULL,
    notes      TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

-- 18. Daily Public Website Visit Counter (1 compact row per day, excludes admin/health/bots)
CREATE TABLE IF NOT EXISTS daily_visits (
    visit_date TEXT PRIMARY KEY,
    visits     INTEGER NOT NULL DEFAULT 0 CHECK (visits >= 0),
    updated_at TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

-- 19. Certificate Download History (tracks name, certificate ID, category & timestamp)
CREATE TABLE IF NOT EXISTS certificate_downloads (
    id                BIGSERIAL PRIMARY KEY,
    certificate_db_id BIGINT REFERENCES certificates (id) ON DELETE SET NULL,
    certificate_id    TEXT NOT NULL,
    recipient_name    TEXT NOT NULL,
    certificate_type  TEXT NOT NULL DEFAULT 'participation',
    downloaded_at     TEXT NOT NULL DEFAULT to_char(now() AT TIME ZONE 'UTC', 'YYYY-MM-DD HH24:MI:SS')
);

CREATE INDEX IF NOT EXISTS idx_cert_dl_time ON certificate_downloads (downloaded_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_cert_dl_code ON certificate_downloads (certificate_id);
