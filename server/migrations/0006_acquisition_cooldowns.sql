CREATE TABLE acquisition_cooldowns (
    origin          TEXT PRIMARY KEY,
    next_request_at REAL NOT NULL
);
