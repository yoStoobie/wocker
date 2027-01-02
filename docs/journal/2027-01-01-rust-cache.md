# Reusing compiled tests

A binary can match its own digest and still belong to another build. The [cache contract](../../tests/rust_cache_contract.py) swaps in a correctly named foreign executable and separately changes the recorded input identity. Both cases must leave the destination store empty.

The build claim records completion without storing callback output. Replaying the same request key cannot stage an executable on another machine. [ADR 009](../adr/009-rust-cache.md) keeps attempt identity separate from reusable build inputs. Measure binary hits separately from Cargo freshness when qualifying workers.

The Windows QA trial confirmed that a second machine could run the same verified executable without compilation. The first dependency trial reported no fresh artifacts even though QA retained the target directory. A fresh export gave unchanged path dependencies new timestamps. Keep timestamps only for matching file paths, contents and modes in the same private build group. Check the Cargo freshness count before attributing any timing change to reuse.
