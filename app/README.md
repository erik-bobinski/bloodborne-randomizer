# Desktop app

A front end for the randomizer, written in Rust with [GPUI](https://github.com/zed-industries/gpui).
It edits the rules, runs `BloodborneRandomizer.exe`, and shows its progress. All of the actual
randomizing happens in the Python code and native writers in this repository.

```powershell
cargo build --release
```

`rust-toolchain.toml` selects the Rust version. At run time the app looks for
`BloodborneRandomizer.exe` beside itself or in a `randomizer` folder next to it. To run it
against the source instead, set `BB_RANDOMIZER_BACKEND` to a program and its arguments,
separated by semicolons.

`src/input.rs` is adapted from GPUI's text input example (Apache-2.0).
