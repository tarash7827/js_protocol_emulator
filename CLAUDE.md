# js_protocol_emulator

Entry for the Jane Street Protocol Emulator ASIC competition
(https://blog.janestreet.com/protocol-emulator-asic-competition/): a reprogrammable
protocol-emulator ASIC on Tiny Tapeout, IHP 130nm (CMOS5L), 8x4 tiles.
Deadline: 11:59pm AoE, January 18, 2027. Two-person team.

## Git workflow (required)

- **Never commit or push directly to `main`.** Keep `main` clean.
- All work happens on a feature branch, e.g. `feat/uart-rx`, `fix/spi-mode-3`, `docs/isa`, `chore/...`.
  If you are on `main` when starting a change, create a branch first.
- Every change lands through a pull request against `main`.
- **Never merge a PR**, and never enable auto-merge. A human reviews and merges.
- Don't force-push to `main` or rewrite shared history. Force-pushing your own feature
  branch is fine only if nobody else is working on it.
- Keep PRs focused on one change so the other teammate can review them easily.

## Project layout

- `src/` RTL (list each file in `info.yaml` `source_files` and in `test/Makefile` `PROJECT_SOURCES`)
- `test/` cocotb testbench (`make -C test`)
- `info.yaml` Tiny Tapeout metadata (top module must start with `tt_um_`)
- `docs/info.md` project documentation
- `.github/workflows/` GDS, test, docs, and FPGA CI
