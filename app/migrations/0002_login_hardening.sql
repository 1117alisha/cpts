-- 0002 login hardening
-- Track failed login attempts and account lockout on the User table.
-- locked_at NULL = active; non-NULL = locked (set when the failed-attempt
-- threshold is reached). last_login_at records the most recent successful login.

ALTER TABLE User
    ADD COLUMN failed_login_attempts INT NOT NULL DEFAULT 0
-- statement-breakpoint
ALTER TABLE User
    ADD COLUMN locked_at DATETIME NULL DEFAULT NULL
-- statement-breakpoint
ALTER TABLE User
    ADD COLUMN last_login_at DATETIME NULL DEFAULT NULL
