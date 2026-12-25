FROM docker.io/library/rust:1.100.1-bookworm AS build

WORKDIR /src

# Dependency layer: compile third-party crates against stub sources so this
# layer is reused until Cargo.toml or Cargo.lock change.
COPY Cargo.toml Cargo.lock ./
COPY crates/server/Cargo.toml crates/server/Cargo.toml
COPY crates/example/Cargo.toml crates/example/Cargo.toml
COPY crates/core/Cargo.toml crates/core/Cargo.toml
COPY crates/document/Cargo.toml crates/document/Cargo.toml
RUN mkdir crates/server/src crates/example/src crates/core/src crates/document/src \
    && echo 'fn main() {}' > crates/server/src/main.rs \
    && echo "fn main() {}" > crates/document/src/main.rs \
    && touch crates/example/src/lib.rs crates/core/src/lib.rs \
    && cargo build --release --locked

# Cargo decides freshness by mtime and COPY keeps the context's (older)
# timestamps, so touch the sources to force a rebuild over the stubs.
COPY crates/ crates/
RUN find crates/server/src crates/example/src crates/core/src crates/document/src -type f -name '*.rs' -exec touch {} + \
    && cargo build --release --locked \
    && strip target/release/lux-server

FROM docker.io/library/debian:bookworm-slim

RUN groupadd --system lux \
    && useradd --system --gid lux --no-create-home --shell /usr/sbin/nologin lux \
    && mkdir -p /data \
    && chown lux:lux /data

WORKDIR /app
COPY --from=build --chown=lux:lux /src/target/release/lux-server /app/lux-server
COPY --from=build --chown=lux:lux /src/crates/server/config /app/crates/server/config

ENV APP_ENVIRONMENT=prd \
    SQLITE_DSN=/data/lux.db

EXPOSE 8080
VOLUME ["/data"]
USER lux
ENTRYPOINT ["/app/lux-server"]
