//! Compatibility entry point for the offline snapshot benchmark.

#[path = "../src/bin/paradis-snapshot.rs"]
mod snapshot;

fn main() -> Result<(), Box<dyn std::error::Error>> {
    snapshot::main()
}
