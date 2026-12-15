# Repository instructions

- Before a hardware run, reproduce what you can offline. Prefer a replay, independent protocol bytes, or a simulated peer for regression tests.
- Change one variable per hardware run. Record the setup and observation, and cite game code before treating an observation as a protocol rule.
- Confirm the console and board are ready before starting a live run. Tell the operator before restarting a host. Never change the console clock or system settings to bypass an in-game gate.
- Keep game dumps in place and extract only what the task needs. Check available space before a large write and clean up your own temporary output.
- Keep hardware evidence and its provenance in the relevant protocol page. Keep machine-specific commands and state in local notes.
- Leave AI attribution out of commits and PRs. Publish changes only when the user asks.
- Run tests with `python -m pytest tests/`, never from a wider folder: `examples/ios/support` holds whole Python copies whose own tests open windows and use the network.
