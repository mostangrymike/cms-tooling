# Roadmap

**Canonical gap/TODO list for `cms-tooling`.** Keep the repository in steady
state before adding features: every item below needs offline tests and must not
claim live-CMS validation it does not have.

## 1. Offline lifecycle coverage

- Add an offline end-to-end harness for plan → create → activate → delete that
  simulates CMS responses without touching a live system.
- Cover rollback/restore paths after failed activation.
- Add edge-case tests: malformed profile, missing profile file, duplicate
  profile names, invalid ports, missing credentials file.

## 2. Runbook hardening

- Add rollback, monitoring/alerting hooks, and incident-response steps to
  `Production_Runbook.md`.
- Document promotion gates (offline build, credential scan, review) explicitly.
- Link the runbook from `README.md`.

## 3. Profile system polish

- Document the full profile schema and precedence in `Profiles_Runbook.md`.
- Confirm no destination environment variables remain anywhere; profiles are
  the only destination selector.
- Add a `--list-profiles` style read-only helper (optional).

## 4. Build and CI

- Keep `build_cms_tooling.py` authoritative: every new test module must be added
  to `ENTRY_POINTS` or to `EXCLUDED_SOURCES` with a reason (a missed module is a
  build error by design).
- Add a PR-level credential scan step if not already covered.

## 5. Repository hygiene

- `STEADY_STATE.md` and `PR_DESCRIPTION.md` are planning drafts; fold useful
  content into `STATUS.md`/`ROADMAP.md` and retire the drafts.
- Keep `NOTES.md` append-only history.

## 6. In-guest tooling (z/VM 6.3)

Verified environment facts are in `docs/OE_BFS.md` and
`docs/TLS_ASSESSMENT.md`. Remaining work:

- **CMS↔BFS bridge (text).** Done for ASCII text: `cms-execs/CMS2BFS.EXEC`
  and `cms-execs/BFS2CMS.EXEC` use `OPENVM PUTBFS`/`GETBFS` with explicit
  `TRANSLATE 1047 TO 819`; round trips are byte-exact at 80 and 300 columns.
  See `docs/OE_BFS.md`. Remaining: UTF-8 (code page `1208` fails), and binary
  or MODULE transfer, which must stay on FTP.
- **`mkmodule` driver.** Done: `cms-execs/MKMODULE.EXEC` stages a BFS source to
  `name C A1` and runs the site `CMSCLNK` exec (`GCCE` → `ASSEMBLE` → `LOAD`
  → `GENMOD`). `PLAIN` is the default; `NAPI` needs `GITCAPI`/`GITINFA`
  ASSEMBLE files that the base install lacks. Long source lines compile; the
  real limit is the assembler card, so identifiers must stay short.
  See `docs/OE_BFS.md`. Remaining: pull the listing or MODULE back for
  inspection without FTP (a MODULE cannot round trip through `GETBFS`).
- **Long-line handling.** CMS records are 80 columns; BFS is byte stream. Pick
  a framing rule and test it at both ends.
- **Outbound HTTPS.** Done: `https_proxy.py` terminates TLS on the host and
  `HTTPGET -p` speaks plain HTTP to it; verified against `example.com`,
  `api.github.com`, and a `git-upload-pack` advertisement. POST with a capped
  `Content-Length` body and origin-form requests let cms-git clone, fetch, and
  push through the same proxy; `--forward-authorization` carries the guest
  credential. Remaining: chunked request bodies, PUT/DELETE, binary responses,
  and per-request auth tokens. Do not attempt native TLS.
- **Agent harness.** Shell loop that uses `cms` for build and publish, with an
  append-only audit log. Never run generated code in the agent guest; use a
  separate userid with read-only links and CPU/storage caps.
- **Native edit and search.** Done: `cms-execs/PATCH.EXEC` applies
  `-old`/`+new` hunks with a `fn BAK fm` backup and refuses ambiguity;
  `cms-execs/GREP.EXEC` searches file contents across accessed minidisks.
  Contract and gotchas: `docs/TOOLS.md`. Remaining: an RC/quiet wrapper so an
  agent can call either from one line without parsing prose.
- **Missing utilities** in the guest: `patch`, `jq`, `curl`, `base64`,
  `sha256sum`, `timeout`. `patch` is now served natively by `PATCH.EXEC`;
  decide the rest per tool (small C implementation or a shell substitute).

## 7. Security and correctness defects

- Fix Telnet password logging: `CmsSession.connect()` currently sends the
  password through `_send()`, which can write verbose/session logs. Add a
  redaction regression test before using `-v` or `--log` again.
- Make the logon userid configurable; `connect()` currently hardcodes `MAINT`
  even when credentials/profiles name another user.
- Implement or remove `--interrupt-after`; it is parsed but unused.
- Make `CommandResult.ok` distinguish `rc=None` (no RC captured) from numeric
  RC 0, or provide an explicit `rc_known` field.
- Reconcile bridge packaging: `BRIDGE.md`/`AGENTS.md` say the host bridge is not
  shipped, but the current build manifest includes it and its test.
- Qualify CMS-side bridge clone/pull/push on a disposable repository; host
  health/discovery alone is not target proof.
