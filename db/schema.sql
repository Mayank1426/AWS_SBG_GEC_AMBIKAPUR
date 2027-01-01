-- AWS Student Builder Group - GEC Ambikapur
-- Phase 1 Normalized SQLite Schema (Future Admin & Certificate Engine Ready)

PRAGMA foreign_keys = ON;

-- 1. Website Settings (Dynamic branding, media paths, social links, feature flags)
CREATE TABLE IF NOT EXISTS website_settings (
    setting_key   TEXT PRIMARY KEY,
    setting_value TEXT NOT NULL DEFAULT '',
    value_type    TEXT NOT NULL DEFAULT 'text'
                  CHECK (value_type IN ('text', 'url', 'path', 'boolean', 'textarea')),
    description   TEXT NOT NULL DEFAULT '',
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 2. Members (Approved community & founding members only)
CREATE TABLE IF NOT EXISTS members (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    phone         TEXT DEFAULT '',
    student_id    TEXT UNIQUE,
    college_name  TEXT DEFAULT '',
    branch        TEXT NOT NULL,
    year_of_study TEXT NOT NULL,
    member_type   TEXT NOT NULL DEFAULT 'community'
                  CHECK (member_type IN ('founding', 'community')),
    status        TEXT NOT NULL DEFAULT 'active'
                  CHECK (status IN ('active', 'inactive', 'alumni')),
    is_deleted    INTEGER NOT NULL DEFAULT 0 CHECK (is_deleted IN (0, 1)),
    deleted_at    TEXT,
    avatar_path   TEXT DEFAULT '',
    bio           TEXT DEFAULT '',
    linkedin_url  TEXT DEFAULT '',
    github_url    TEXT DEFAULT '',
    joined_at     TEXT NOT NULL DEFAULT (datetime('now')),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_members_type_status ON members (member_type, status);

-- 3. Founding Member Applications (Reviewed manually in future Admin Panel; never auto-approved)
CREATE TABLE IF NOT EXISTS founding_member_applications (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name       TEXT NOT NULL,
    email           TEXT NOT NULL COLLATE NOCASE,
    phone           TEXT NOT NULL DEFAULT '',
    student_id      TEXT NOT NULL DEFAULT '',
    college_name    TEXT DEFAULT '',
    branch          TEXT NOT NULL,
    year_of_study   TEXT NOT NULL,
    aws_experience  TEXT NOT NULL DEFAULT 'beginner'
                    CHECK (aws_experience IN ('beginner', 'intermediate', 'advanced')),
    skills          TEXT NOT NULL DEFAULT '',
    motivation      TEXT NOT NULL,
    linkedin_url    TEXT DEFAULT '',
    github_url      TEXT DEFAULT '',
    status          TEXT NOT NULL DEFAULT 'pending'
                    CHECK (status IN ('pending', 'approved', 'rejected')),
    review_notes    TEXT DEFAULT '',
    reviewed_by     TEXT DEFAULT '',
    reviewed_at     TEXT,
    member_id       INTEGER REFERENCES members (id) ON DELETE SET NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_fma_status ON founding_member_applications (status, created_at);
CREATE INDEX IF NOT EXISTS idx_fma_email ON founding_member_applications (email);

-- 4. Events
CREATE TABLE IF NOT EXISTS events (
    id                    INTEGER PRIMARY KEY AUTOINCREMENT,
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
    max_participants      INTEGER,
    status                TEXT NOT NULL DEFAULT 'upcoming'
                          CHECK (status IN ('upcoming', 'ongoing', 'completed', 'cancelled')),
    is_featured           INTEGER NOT NULL DEFAULT 0 CHECK (is_featured IN (0, 1)),
    created_at            TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at            TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_events_status_date ON events (status, event_date);

-- 5. Event Registrations
CREATE TABLE IF NOT EXISTS event_registrations (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id      INTEGER NOT NULL REFERENCES events (id) ON DELETE CASCADE,
    full_name     TEXT NOT NULL,
    email         TEXT NOT NULL COLLATE NOCASE,
    phone         TEXT DEFAULT '',
    student_id    TEXT DEFAULT '',
    branch        TEXT NOT NULL,
    year_of_study TEXT NOT NULL,
    expectation   TEXT DEFAULT '',
    status        TEXT NOT NULL DEFAULT 'registered'
                  CHECK (status IN ('registered', 'attended', 'cancelled')),
    registered_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (event_id, email)
);

CREATE INDEX IF NOT EXISTS idx_event_reg_event ON event_registrations (event_id, status);

-- 6. Announcements
CREATE TABLE IF NOT EXISTS announcements (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    title          TEXT NOT NULL,
    summary        TEXT NOT NULL,
    content        TEXT NOT NULL DEFAULT '',
    category       TEXT NOT NULL DEFAULT 'General',
    priority       TEXT NOT NULL DEFAULT 'normal'
                   CHECK (priority IN ('normal', 'important')),
    published_date TEXT NOT NULL DEFAULT (date('now')),
    expires_at     TEXT,
    is_pinned      INTEGER NOT NULL DEFAULT 0 CHECK (is_pinned IN (0, 1)),
    is_active      INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_announcements_active_date
    ON announcements (is_active, is_pinned DESC, published_date DESC);

-- 7. Media Gallery (Stores only real uploaded image paths)
CREATE TABLE IF NOT EXISTS media (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    title        TEXT NOT NULL,
    caption      TEXT DEFAULT '',
    category     TEXT NOT NULL DEFAULT 'Community',
    image_path   TEXT NOT NULL,
    event_id     INTEGER REFERENCES events (id) ON DELETE SET NULL,
    sort_order   INTEGER NOT NULL DEFAULT 0,
    is_published INTEGER NOT NULL DEFAULT 1 CHECK (is_published IN (0, 1)),
    uploaded_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_media_published ON media (is_published, category, sort_order);

-- 8. Learning Resources
CREATE TABLE IF NOT EXISTS resources (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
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
    created_at     TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_resources_active ON resources (is_active, category, sort_order);

-- 9. Team Members (Faculty coordinators, core leads, volunteers)
CREATE TABLE IF NOT EXISTS team_members (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id    INTEGER REFERENCES members (id) ON DELETE SET NULL,
    full_name    TEXT NOT NULL,
    role         TEXT NOT NULL,
    group_type   TEXT NOT NULL DEFAULT 'core'
                 CHECK (group_type IN ('faculty', 'core', 'volunteer')),
    department   TEXT DEFAULT '',
    year_of_study TEXT DEFAULT '',
    bio          TEXT DEFAULT '',
    photo_path   TEXT DEFAULT '',
    email        TEXT DEFAULT '',
    linkedin_url TEXT DEFAULT '',
    github_url   TEXT DEFAULT '',
    ring_color     TEXT DEFAULT '',
    ring_color_2   TEXT DEFAULT '',
    ring_style     TEXT DEFAULT 'dashed'
                   CHECK (ring_style IN ('dashed', 'dotted', 'solid', 'double', 'none')),
    ring_width     INTEGER NOT NULL DEFAULT 3 CHECK (ring_width >= 1 AND ring_width <= 8),
    ring_speed     INTEGER NOT NULL DEFAULT 13 CHECK (ring_speed >= 3 AND ring_speed <= 40),
    ring_direction TEXT DEFAULT 'normal'
                   CHECK (ring_direction IN ('normal', 'reverse')),
    sort_order   INTEGER NOT NULL DEFAULT 0,
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_team_active_group ON team_members (is_active, group_type, sort_order);

-- 10. Leaderboard (Single source of truth for student points; no duplication in members)
CREATE TABLE IF NOT EXISTS leaderboard (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    member_id          INTEGER NOT NULL UNIQUE REFERENCES members (id) ON DELETE CASCADE,
    points             INTEGER NOT NULL DEFAULT 0 CHECK (points >= 0),
    events_attended    INTEGER NOT NULL DEFAULT 0 CHECK (events_attended >= 0),
    badges_count       INTEGER NOT NULL DEFAULT 0 CHECK (badges_count >= 0),
    contributions_note TEXT DEFAULT '',
    updated_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_leaderboard_points ON leaderboard (points DESC, events_attended DESC);

-- 11. Certificate Records (Prepared for Canva-background automated PDF engine & OTP phase)
CREATE TABLE IF NOT EXISTS certificates (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    certificate_id    TEXT NOT NULL UNIQUE COLLATE NOCASE,
    member_id         INTEGER REFERENCES members (id) ON DELETE SET NULL,
    event_id          INTEGER REFERENCES events (id) ON DELETE SET NULL,
    recipient_name    TEXT NOT NULL,
    recipient_email   TEXT DEFAULT '' COLLATE NOCASE,
    certificate_type  TEXT NOT NULL DEFAULT 'participation'
                      CHECK (certificate_type IN ('founding_member', 'participation', 'appreciation', 'winner', 'organizer')),
    title             TEXT NOT NULL DEFAULT '',
    issue_date        TEXT NOT NULL DEFAULT (date('now')),
    template_key      TEXT NOT NULL DEFAULT 'default',
    pdf_path          TEXT DEFAULT '',
    verification_hash TEXT DEFAULT '',
    status            TEXT NOT NULL DEFAULT 'pending_generation'
                      CHECK (status IN ('pending_generation', 'issued', 'revoked')),
    otp_required      INTEGER NOT NULL DEFAULT 1 CHECK (otp_required IN (0, 1)),
    download_count    INTEGER NOT NULL DEFAULT 0 CHECK (download_count >= 0),
    created_at        TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at        TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_certificates_code ON certificates (certificate_id);
CREATE INDEX IF NOT EXISTS idx_certificates_status ON certificates (status, issue_date DESC);

-- 12. Contact Messages (Persists public Contact page submissions for future Admin review)
CREATE TABLE IF NOT EXISTS contact_messages (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name  TEXT NOT NULL,
    email      TEXT NOT NULL COLLATE NOCASE,
    subject    TEXT NOT NULL,
    message    TEXT NOT NULL,
    status     TEXT NOT NULL DEFAULT 'unread'
               CHECK (status IN ('unread', 'read', 'replied')),
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_contact_status ON contact_messages (status, created_at DESC);

-- ==========================================================================
-- Phase 2: Admin Authentication & Login Rate-Limiting Tables
-- ==========================================================================

-- 13. Admin Accounts (Role-based access: super_admin, admin, editor)
CREATE TABLE IF NOT EXISTS admins (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    username      TEXT NOT NULL UNIQUE COLLATE NOCASE,
    email         TEXT NOT NULL UNIQUE COLLATE NOCASE,
    password_hash TEXT NOT NULL,
    full_name     TEXT NOT NULL,
    role          TEXT NOT NULL DEFAULT 'editor'
                  CHECK (role IN ('super_admin', 'admin', 'editor')),
    is_active     INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at    TEXT NOT NULL DEFAULT (datetime('now')),
    last_login    TEXT
);

CREATE INDEX IF NOT EXISTS idx_admins_role_active ON admins (role, is_active);

-- 14. Failed Login Attempts (SQLite-backed rate limiting, zero external deps)
CREATE TABLE IF NOT EXISTS login_attempts (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    identifier   TEXT NOT NULL COLLATE NOCASE,
    ip_address   TEXT NOT NULL,
    attempted_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_login_attempts_ip_time
    ON login_attempts (ip_address, attempted_at DESC);
CREATE INDEX IF NOT EXISTS idx_login_attempts_id_time
    ON login_attempts (identifier, attempted_at DESC);

-- ==========================================================================
-- Phase 3: Activity Logs, Certificate Templates & Backup History
-- ==========================================================================

-- 15. Admin Activity Logs (Never stores passwords, hashes, or tokens)
CREATE TABLE IF NOT EXISTS activity_logs (
    id             INTEGER PRIMARY KEY AUTOINCREMENT,
    admin_id       INTEGER REFERENCES admins (id) ON DELETE SET NULL,
    admin_username TEXT NOT NULL DEFAULT 'system',
    action         TEXT NOT NULL,
    module         TEXT NOT NULL DEFAULT 'system',
    description    TEXT NOT NULL DEFAULT '',
    ip_address     TEXT DEFAULT '',
    created_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_activity_logs_time ON activity_logs (created_at DESC);
CREATE INDEX IF NOT EXISTS idx_activity_logs_module ON activity_logs (module, action);

-- 16. Certificate Templates (Preserves original uploaded designs for Phase 5)
CREATE TABLE IF NOT EXISTS certificate_templates (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    template_key TEXT NOT NULL UNIQUE,
    name         TEXT NOT NULL,
    category     TEXT NOT NULL DEFAULT 'founding_member'
                 CHECK (category IN ('founding_member', 'participation', 'appreciation', 'winner', 'organizer', 'other')),
    file_path    TEXT NOT NULL,
    description  TEXT DEFAULT '',
    is_active    INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    uploaded_at  TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 17. Database Backup History
CREATE TABLE IF NOT EXISTS backup_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    filename   TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL DEFAULT 0,
    created_by INTEGER REFERENCES admins (id) ON DELETE SET NULL,
    notes      TEXT DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 18. Daily Public Website Visit Counter (1 compact row per day, excludes admin/health/bots)
CREATE TABLE IF NOT EXISTS daily_visits (
    visit_date TEXT PRIMARY KEY,
    visits     INTEGER NOT NULL DEFAULT 0 CHECK (visits >= 0),
    updated_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- 19. Certificate Download History (tracks name, certificate ID, category & timestamp)
CREATE TABLE IF NOT EXISTS certificate_downloads (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    certificate_db_id INTEGER REFERENCES certificates (id) ON DELETE SET NULL,
    certificate_id    TEXT NOT NULL,
    recipient_name    TEXT NOT NULL,
    certificate_type  TEXT NOT NULL DEFAULT 'participation',
    downloaded_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_cert_dl_time ON certificate_downloads (downloaded_at DESC, id DESC);
CREATE INDEX IF NOT EXISTS idx_cert_dl_code ON certificate_downloads (certificate_id);
