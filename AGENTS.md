# Repository instructions

- Before a hardware run, reproduce what you can offline. Prefer a replay, independent protocol bytes, or a simulated peer for regression tests.
- Change one variable per hardware run. Record the setup and observation, and cite game code before treating an observation as a protocol rule.
- Confirm the console and board are ready before starting a live run. Tell the operator before restarting a host. Never change the console clock or system settings to bypass an in-game gate.
- Keep game dumps in place and extract only what the task needs. Check available space before a large write and clean up your own temporary output.
- Keep hardware evidence and its provenance in the relevant protocol page. Keep machine-specific commands and state in local notes.
- Leave AI attribution out of commits and PRs. Publish changes only when the user asks.
- Run tests with `python -m pytest tests/`, never from a wider folder: `examples/ios/support` holds whole Python copies whose own tests open windows and use the network.
- A release is not finished until AltStore lists it. Once the GitHub release is published, run
  `.venv/bin/python scripts/altstore_source.py`, commit `.github/altstore/source.json` alone as
  `AltStore lists X.Y.Z`, and push it to `main`. If you find that file modified or behind the latest
  release, that step was skipped: rerun the script, commit and push it. Do not leave it for later.
- `UNRELEASED` in `pokeldn/frlg/gift/builder.py` holds features that are on `main` but not in the app yet.
  Move one into `PRESETS` only when the user asks for it to ship in the GUI.
