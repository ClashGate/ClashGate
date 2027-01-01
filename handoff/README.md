# ClashGate Agent Handoff Guide

This guide is for whoever maintains ClashGate, agent or person. It records current status, standing rules, architecture, CLI/Mihomo conventions, the `test` → `main` promotion procedure, and compact version history. Public repository: https://github.com/ClashGate/ClashGate

> **Keep this file.** Nothing imports it and it is not in `CS_TREE_PARTS`, so a cleanup may think it is unused; it is the only record of these decisions. Do not delete or move it. Keep it in English. Update it in the same commit as every version bump.

## 0. Current status · 2027-01-01 (`v1.97`)

- **Version:** **1.97** on both `test` and `main` (supersedes `1.96`). Next version number: **1.98**.
- **What shipped in `v1.97`** — The version card uses a small branch name in the header and flowing contour lines for checks and upgrades. The desktop host card keeps a single column with the adjacent column reserved.
- **Logo in `v1.97`** — Restored the original orange cat proportions, sky, sun and star accents with SVG paths. Keep the standalone favicon gradient and the per-instance Vue gradient bindings in sync.
- **What shipped in `v1.96`** — VersionCard.vue shows actual upgrade stages from the existing status poll and remembers terminal feedback through the automatic reload. The CLI writes optional timestamp-bound progress alongside upgrade_status.json for panel jobs only. Wait for the exit code even if the new version appears before the job exits. The new progress UI applies to upgrades started from v1.96 onward. Added nonblocking CPU sampling, memory and disk meters, refreshed home and node cards, measured sidebar highlight and reduced-motion styling.
- **What shipped in `v1.95`** — The login view uses a responsive SVG lake scene, theme-aware glass form and reduced-motion support. Edit `panel/web/src/clashgate.svg` for both the slimmer orange cat logo and favicon. Vite loads it as a template in `CgLogo.vue` and emits `assets/clashgate.svg` for the two HTML entry points. Old PNG and ICO paths remain for compatibility. Login submission and authentication are unchanged.
- **What shipped in `v1.94`** — Deduplicated shell certificate public-key matching and IP helpers into a single `cert_key_match` / `is_ipv4` / `is_ipv6` implementation in `scripts/lib/acme.sh` (eliminating empty-stream digest collisions and divergent copies across `certctl.sh`, `cert.sh`, and `common.sh`); added `guardlib.assert_shell_guards()` static checks against stdin-clobbering `</dev/null` and duplicate shell helpers plus a closed-loop `acme.sh --reloadcmd` OpenSSL test matrix in `tests/test_certctl.py`. Hardened unchecked critical steps (`install_files`, `save_env`, `write_panel_cfg`, `set_panel_password`, `systemctl restart`) under suppressed `errexit` in `clashgate.sh`/`panel.sh`/`core.sh`. Fixed SSH deploy Punycode/IDN domain regexes and Python 3.9+ interpreter resolution (`_REMOTE_PY_SH`) for RHEL/Rocky/Alma 8 targets, validated `anytls_user`, parsed custom-mode `trojan` listeners explicitly instead of falling back to `socks5`, rewrote direct `vless-xhttp` host fields on domain switches and cluster sync, and moved `systemctl` calls outside `LOCK` with canonical `cert_task_lock -> LOCK` ordering in `cg_http_certs.py`.
- **What shipped in `v1.93`** — Status waves follow the existing core tone. The traffic card keeps cumulative totals and shows only download speed. `DownloadRate.vue` opens `/api/download-rate` (session-authenticated SSE, 12 concurrent streams per panel, reconnect after 120 samples) on the visible home page when the controller is listening. Only the `down` counter from Mihomo's local `/traffic` stream is forwarded. If samples are unavailable, the card falls back to the average between state refreshes. The version card now shows the panel and channel over animated SVG contours. Core updates remain in Settings. Rebuilt all themes and verified local Mihomo traffic, tab visibility, reduced motion and responsive layouts.
- **What shipped in `v1.92`** — The new panel unit runs `certctl.sh post-update` so even an upgrade started by the older CLI checks the deployed pair. Under the certificate lock, the first start on a newer version resets only the matching three-failure pause and queues normal automatic renewal for a paused, invalid or temporary certificate. The timer can resume a missed migration. Keep `.cert-checked-version` in the installation root across restarts. A failed retry still backs off and pauses after three attempts. Manual certificates, internal TLS and no-cert installs are excluded.
- **Cluster join** — Confirmation describes the two-way outbound changes without displaying the URL. The form retains errors until edited and clears the password. If the start response is lost, the task changes or three consecutive status requests fail, the UI asks the user to check membership before retrying.
- **What shipped in `v1.91`** — Certificate deployment stages and validates the exact files to be installed, retains the previous key until the certificate rename succeeds, and reports failed copies, renames, ACME installs and Mihomo restarts. Failed deployment no longer counts as successful renewal or triggers stale-record cleanup. Controller recovery uses the same validated deployment path. ShellCheck warnings now fail the test runner instead of being ignored by an AND list.
- **v1.90 incident review** — On 2026-12-20 at 14:47 UTC+8, `bf2d0cf` (test still labelled 1.60, after `f3e935a`) redirected stdin in the shared public-key helper. The certificate side reads its public key from a pipe, so it instead hashed empty output. Inside conditional shell calls, failed pipelines could still leave a digest in both variables. This rejected matching pairs and could accept malformed keys. The first subsequent test release was 1.61, and the first affected main release was 1.62 (`da068d0`, 2026-12-21). 1.89 inherited it. 1.90 (`ec53a28`) restored the pipe and checked failures. Replayed those revisions offline with valid, mismatched and malformed keys. Earlier fake ACME tests verified flags and cron status without a successful deployment. Keep real offline OpenSSL fixtures, test the files after failed updates, and never rely on errexit inside a function invoked under `||` or `if`.
- **What shipped in `v1.90`:**
  - **Hotfix `scripts/certctl.sh` `pubkey_sum` stdin redirect:** Removed `</dev/null` from `pubkey_sum()` (keeping `</dev/null` only on the `-in "$key"` call and guarding both calls under `pipefail`) so `valid_pair()` no longer hashes empty stdin (`e3b0c44...`) instead of the piped certificate public key, fixing `证书与私钥不匹配` failures on `certctl.sh deploy`; added `test_deploy_valid_pair_matches_and_rejects_mismatch` in `tests/test_certctl.py`.
- **What shipped in `v1.89`:**
  - **Inline SVG SingGate logo & SVG MIME type fix:** Replaced the broken external `<img src="/assets/singgate.svg">` in `AboutPage.vue` with an inline `<svg>` vinyl record mark (deleted unused `panel/web/public/assets/singgate.svg`), and added `image/svg+xml; charset=utf-8` MIME type handling to `panel/cg_http.py` `/assets/` serving so future `.svg` assets are not blocked under `X-Content-Type-Options: nosniff`.
- **What shipped in `v1.88`:**
  - **New SingGate vinyl SVG logo & homepage top-card animations:** Replaced `singgate.png` with the new official `singgate.svg` vinyl record icon (`panel/web/public/assets/singgate.svg`) with subtle hover spin in `AboutPage.vue`; added staggered entry (`cg-rail-in`), hover sheen sweep, live status icon pulse rings (`cg-status-pulse-*`), traffic directional micro-motion, and update-available arrow nudge (`cg-up-nudge`) to the three top homepage status cards (`#stat-card-status`, `#stat-card-traffic`, `#stat-card-version`) with full `prefers-reduced-motion` support.
- **What shipped in `v1.87`:**
  - **Homepage UI polish & SingGate logo:** Added the official SingGate icon (`panel/web/public/assets/singgate.png`) to `#about-friends` in `AboutPage.vue` matching the Mihomo/Xray credit cards; stretched top homepage cards (`#sub-card` and `#zashboard-card`) to equal height while keeping `#host-info-card` at single-column width below; added unified `.cg-rail-icon` header badges, subtle footer dividers, `.cg-home-card`/`.cg-host-row` hover polish, and refined `.cg-rail-cell` typography/chips/lift across all themes.
- **What shipped in `v1.86`:**
  - **Backend & shell hardening:** Fixed AB-BA lock-order inversion in `cg_http_certs.do_cert_manual` (`cert_task_lock` before `LOCK`, I/O and restarts outside locks); moved `respond_mutation()` / `_cjson()` outside `LOCK` and `_SESSION_LOCK` across `cg_http.py` and `cg_http_cluster.py`; removed premature `FRAG_CONTROLLER` write in `do_reset_secret`; applied `ipv6_listen()` in custom config mode (`_sync_custom_conf_listeners`, `custom_conf_with_cluster`, `refresh_cluster_fragments`); fixed `external-controller-tls:` port remap regex and `ROUTING_JSON` `0o600` mode in `cg_deploy.py`; moved `clear_pending_reload()` after `reload_core()` succeeds in `cg_deploy.py`/`cg_backup.py`; guarded `None` link in `cg_cluster.cluster_sync`; bounded candidate file reads in `cg_manual._resolve_dir` to 4 KiB; validated `http_user`/`socks_user` in `cg_inbounds.py`; synced Hysteria2 `fast-open: true` / `del(.tfo)` normalization into `core.sh` and `clashgate.sh`; fixed `test_status_summaries_156` and cleaned up unused UI i18n keys.
  - **Frontend stability:** Added safe `timeoutSignal()` helper in `api.js` and bounded previously unbounded fetches; preserved in-flight draft edits in `useOutbounds.js` and `useRouting.js`; prevented false core-update success on failed start requests; removed misleading cert overlay on CF token-only saves; synced untouched cert target/manual dir on state polls; snapshotted `deployForm` before confirm; fixed `copyRaw` timer race, confirm-dialog error handling, `pending_reload_count` watcher disposal, `pageshow` bfcache login button reset, Escape handling during blocking operations and `#cert-guide-modal`, expanded routing editor text selection, config-sync modal disabled states, empty-field keyboard reveal, and `dialog.js` focus trap selector.
  - **UI animations & visual polish:** Upgraded `.cg-collapse` to CSS Grid `0fr → 1fr` (pending diff, cert alert, toast detail, routing editors); added `.cg-pop` lang menu + rotating caret, native `<select>` picker-icon rotation and `@starting-style` fade/slide, FLIP `.cg-list-move` for routing reorder, cluster nodes `.cg-skeleton` shimmer, tactile button press, optically centered Lucide `X` modal close buttons (`.cg-modal-close`), responsive `xl:grid-cols-5` cert grid, unified MCP secret pill styling, and proper `prefers-reduced-motion` static spinner arc. Updated `dark-theme.py` for CSS Color 4 `rgb(r g b / a)` shadows + subtle dark card highlight, boosted Liquid Glass active segmented contrast + picker fallbacks, fixed Christmas `.cg-dir-up` blue leak + toast clearance, and added `.cg-page-title` to Farsi font fallback.
- **Earlier `v1.85` notes:** Removed decorative and redundant status dots. Node and certificate selects use native customizable pickers on supported desktops and the system picker elsewhere. Add-node retries use submitted fields and a five-minute server cache containing only confirmation metadata.

- Add-node leaves the name blank across protocol changes and after success. Blank names resolve to `<protocol>-<allocated port>` on the server. Explicit names and existing node names stay unchanged.
- Hysteria2 client exports include `fast-open: true` and omit `tfo`, including previously saved nodes and custom listeners. Local HTTP over Hysteria v2.14.1 timed out against Mihomo v1.19.36 without Fast Open even with sniffing disabled. The same request worked with Fast Open or with an official Hysteria server. TCP Fast Open (tfo) is separate.
- **Lifecycle:** ClashGate is in **maintenance mode** while primary feature work focuses on SingGate. Do not add cross-product AnyTLS relays (`ClashGate ↔ ClashGate` keeps native VLESS Enc mesh; cross-product links with SingGate remain panel-management-only for SSO open panel, remote upgrade, and explicit node inventory).
- **What shipped in `v1.80`:**
  - **Audit fixes:** Port allocation before manual early return, punycode TLD regexes, explicit `CERT_MODE_SET=1`, `certs.new/` cleanup, `cg_inbounds._rewrite_inbounds_host` (private `_` helper preserving `guardlib.assert_surface`), lowercased `panel_base_url()`, `_restart_mihomo_for_cert_status()`, `/tmp` & `/var/tmp` blocked in `cg_manual.read_file()`, IPv6 canonicalization, `LOCK`-free subprocess/manual validation, dual-stack `::` bind (`IPV6_V6ONLY=0`) with fallback, per-IP rate-limited `do_cluster_address_proof`, `apply_live=False` on SingGate peer address moves, and synced EN/RU/FA shell + server + UI i18n.
  - **HTTPS cert & renewal hardening:** `certctl.sh` validates `ACTION` and takes `flock` before reading `$ENV_FILE`, honors `CS_DOMAIN_OVERRIDE` on `reissue`/`deploy`, checks wildcard SANs and `Le_Alt` mismatches, skips overwriting `$FAILED_FILE` on overrides, includes `CF_TOKEN` in `scope`, respects `CS_NO_RESTART_MIHOMO=1`, defers stale dir cleanup until success; `panel.sh`/`cg_deploy.py`/`clashgate.sh` use `--connect-to` instead of `--resolve`; `cert.sh` rejects port 80 for panel/controller in port mode; `do_install()`/`do_cert()` open TCP 80 for port mode, lock all modes, move key before cert, mask `CF_TOKEN` in logs, use `py_bin`, and clean temp dirs before `verify()`; `update_self()` updates `acme.sh` even in manual mode; `cg_http.py` syncs manual cert synchronously before binding `TLSServer`; `cg_http_certs.py` rejects wildcards in port mode (reusing existing translated key), passes `cf_token` on DNS delegate, locks `do_cert_mode`, writes key before cert; `cg_inbounds._rewrite_inbounds_host` preserves `0o600`; IP cert warning threshold lowered from `2` to `1` day with hour-level display (`{n} 小时`).
  - **Frontend & icons:** Removed `w-full` and centered `开始 SSH 部署` and `添加到集群`; kept `成员之间自动保持双向后量子加密互联。` untouched; trimmed duplicate hints (level A); synced `dark-theme.py` and `theme-glass.css`; desktop nav icons swapped (`navCluster` = `Network`, `navOut` = `SquareArrowUpRight`).
- **Verification note:** Full local test suites passed cleanly on both SingGate `v0.49` (`check-i18n`, `go vet`, all Go packages incl. `internal/panel`, `test-acme-ports.sh`) and ClashGate `v1.82` (`dark-theme.py --check`, `check_guard.py`, `tests/run.sh` incl. 187+ unit tests, `cluster_e2e.py`, UI & shell i18n parity). No live VPS or public CA verification was performed.

## 1. Standing rules & owner decisions

- **Default skin & themes:** Default stays **light** (`default`); opt-in skins are `dark` (generated via `python3 panel/web/dark-theme.py` — keep in sync), `glass` (`src/theme-glass.css`), and `christmas` (auto Dec 22–28 when unset). CSP allows only bundled JS and hashed `_THEME_JS`.
- **Committed build output:** Always rebuild `panel/web` and commit `panel/dist` (CI checks `git diff --exit-code -- panel/dist`). Never commit `tests/.cache/`.
- **Keep `Convert` tab after shared tabs** and keep `成员之间自动保持双向后量子加密互联。` untouched. Use `18px` Lucide icons (stroke `1.8`, trailing locks, `42px` rows; **Cluster** = `Network`, **Outbounds** = `SquareArrowUpRight`). Accent `#1d6fe0`, cat icon.
- **API surface guard:** Helper functions added to `cg_*.py` that are not part of `tests/api_surface.txt` must start with `_`. Keep all panel module names defined/imported (`test_panel_modules_use_only_bound_names`).
- **No temporary/self-signed certs** (except `TLS=internal` in dev). If issuance fails, stop with the reason. Do not change only CF token into a cert reissue. Timer runs every 6h (`clashgate-cert.timer`, IP retries 5h, domain backs off `min(n, 3)` days).
- **Cluster identity is machine-local:** Backups and config sync never carry `cluster.json`, cluster fragments, `node_name`, or `cluster_nodes`. Outbounds end in `|Cluster` (exit-only `proxy: DIRECT`, never hidden-edited in custom editor). Default and custom modes never mix. SSH deploy uses `StrictHostKeyChecking=accept-new` with `/etc/clashgate/ssh_known_hosts`. Password changes stay local.
- **UI conventions:** Inbound states use protocol-tag flowing borders and header counts (no per-row status pills). Keep `AboutPage.vue` `CHANGELOG` at ≤8 entries starting with `VERSION`. Busy buttons show `CgSpinner`.
- **Language & secrets:** Dev docs/comments/commits are English; user strings are Chinese translated to EN/RU/FA (panel/UI) and EN/RU (shell TSVs). Keep LF line endings. Never put `skip-cert-verify: true` in client configs, never commit secrets/live IPs, and keep internal repo names out of `README*.md`. Keep `com.clsahgate` telemetry path spelling as-is.
- **Testing pace:** Skip full local suites when conserving tokens; never hit Let's Encrypt production in tests.

## 2. Architecture, CLI & Mihomo conventions

- **Runtime root:** `/etc/clashgate` (`CS_TREE_PARTS`: `install.sh`, `uninstall.sh`, `panel`, `resources`, `scripts`); CLI `/usr/local/bin/clashgate`; core `/etc/clashgate/mihomo` (`mihomo` user). No reverse proxy/Caddy.
- **Units:** `mihomo.service` (`mihomo -t` before start), `clashgate.service` (`panel/panel.py serve`), `clashgate-cert.{service,timer}` (`certctl.sh auto` every 6h).
- **Modes:** `no-cert` (Reality only), `auto-cert` (`CERT_MODE=port|dns|manual`, short-lived IP cert under `port`, subscription `/sub/<token>/mihomo.yaml`).
- **Key modules:** `scripts/cmd/clashgate.sh`, `scripts/certctl.sh`, `scripts/lib/{common,core,cert,acme,panel,i18n}.sh`; `panel/{panel,cg_http,cg_http_certs,cg_http_cluster,cg_config,cg_inbounds,cg_pending,cg_update,cg_cluster,cg_deploy,cg_backup,cg_manual,cg_mcp,cg_cert,cg_yaml,cg_masque,cg_qr,routing_mgr,i18n_en}.py`; `panel/web/src/composables/use*.js`, `panel/web/src/CgIcon.vue`, `panel/dist/`.
- **CLI commands:** `status`, `info`, `log`, `restart`, `sub`, `reset-sub`, `reset-password`, `cert [domain]`, `update`, `lang [zh|en|ru]`, `install`, `uninstall` (leaves cluster; never closes firewall ports), `help`. Hidden dev flags: `--domain`, `--cert-mode port|dns|manual`, `--cf-token`, `--panel-port`, `--controller-port`, `--staging`/`--tls-staging`, `--production`, `--tls-internal`.
- **Core pitfalls:**
  - `LOCK` (`cg_config.py`) is non-reentrant: never hold across HTTP/SSH I/O or nested `LOCK` helpers.
  - Drafts stay isolated via `live_nodes_and_inbounds()` (`cg_pending.py`) until「应用配置」.
  - Snapshot + `atomic_write()` (preserving `mihomo` group) + `validate_config` + `reload_core` (hot SIGHUP; restart only for new binary/certs), rolling back on failure. Update `panel.json` passwords only after validation+reload succeed.
  - Probe ports via `socket.bind()`; bracket IPv6 `[::1]`; pass secrets via `SSH_ASKPASS`/`0600` temp files and mask tokens in logs.
  - Pre-download `geoip.metadb`, `GeoSite.dat`, `ASN.mmdb` (`ensure_geodata`) and symlink them during `mihomo -t`. IPv6-only hosts rewrite listeners/controller to `::` and use `DNS_IPV6_ONLY` in both `core.sh` and `cg_config.py`. Keep `type="module"` on Vite ES entry.
  - Versions compare as integer tuples (`1.09 < 1.10 < 1.80`); never write `1.1`/`1.2`.

## 3. Release workflow (`test` → `main`), version bumps & tests

`test` and `main` have diverged and **cannot fast-forward**. Promote `test` to `main` via a detached worktree:

```bash
git fetch origin
git worktree add --detach /tmp/cg-main origin/main
# inside /tmp/cg-main:
git merge --no-ff --no-commit -s ours origin/test
git read-tree -m -u origin/test
git checkout origin/main -- .github
```

Then restore **only** the 3 `main` default-branch lines before committing:
- `install.sh` header URL: `.../ClashGate/main/install.sh`
- `install.sh`: `${REPO_BRANCH:-main}`
- `scripts/lib/common.sh`: `REPO_BRANCH=${REPO_BRANCH:-main}`

Verify `git diff origin/test -- install.sh scripts/lib/common.sh` shows only those 3 lines and `bash -n install.sh scripts/lib/common.sh`, then commit, `git push origin HEAD:main`, and remove `/tmp/cg-main`. Never force push. Preserve `origin/main`'s `.github`.

**Version bump locations (update together):** `README.md`, `README.en.md`, `panel/panel.py` (`VERSION` + header), `panel/routing_mgr.py` (header), `panel/web/package.json` + `package-lock.json` (`X.YY.0`), `scripts/lib/common.sh` (`CS_VERSION`, `CS_SOURCE_SHA=YYYYMMDD-vX.YY`, comment), `tests/test_panel.py` (`order` list), `panel/web/src/pages/AboutPage.vue` (top `CHANGELOG`), `handoff/README.md`.

The subscription fixture stays at its original version. `tests/guardlib.py` substitutes the current version in the expected header before byte comparison.

**Update check:** `fetch_channel_tip()` (`panel/cg_update.py`) fetches the branch tip commit SHA from GitHub API, reads `scripts/lib/common.sh` at that commit, and compares `CS_VERSION` via `parse_version_tuple`.

**Test commands:**
```bash
python3 panel/web/dark-theme.py --check
npm --prefix panel/web run build
python3 tests/check_guard.py
tests/run.sh --no-build   # full shellcheck + unittest + cluster_e2e + i18n
```
CI (`.github/workflows/ci.yml`) runs `tests/run.sh` on every push and PR.

## 4. Compact version history

| Version | Highlights |
| --- | --- |
| `1.94` | Deduplicate shell cert/IP checks (`cert_key_match`), add closed-loop ACME `reloadcmd` & static `</dev/null` guards, fix SSH deploy Python 3.9+/IDN support, custom Trojan parsing, `vless-xhttp` host sync, and cert lock ordering. |
| `1.93` | Animate home status and panel version cards, stream download speed and show recent traffic history. |
| `1.92` | Resume paused certificate renewal on upgrade and keep cluster join errors visible. |
| `1.91` | Report certificate deployment failures, roll back partial writes and validate restored pairs. |
| `1.90` | Hotfix `scripts/certctl.sh` `pubkey_sum` stdin redirect (`</dev/null`) that caused false cert/key mismatch on deploy; added deploy regression test. |
| `1.89` | Rendered SingGate vinyl logo as inline `<svg>` in `AboutPage.vue` and added `image/svg+xml` MIME type in `panel/cg_http.py`. |
| `1.88` | Updated SingGate logo to new vinyl SVG and added staggered entry, live status pulse, sheen, and micro-motion animations to the top 3 homepage cards. |
| `1.87` | Homepage card & status rail UI polish (equal-height top cards, icon headers, dividers) and official SingGate logo in AboutPage friends card. |
| `1.86` | Backend lock-ordering & custom-mode IPv6 fixes, frontend async/draft/a11y hardening, CSS Grid collapse/FLIP/picker animations, and four-theme UI polish. |
| `1.85` | Simplified status dots, native node/certificate pickers, stale-response protection for async forms and add-node retries. |
| `1.84` | Generate blank node names from protocol and port. Export Hysteria2 clients with Fast Open enabled and no tfo field. |
| `1.83` | Simplified manual cert mode to a single directory path (`_resolve_dir`) with auto-detection; removed upload UI, misleading upload-renewal notice, and `（端口模式）` suffix on IP cert label. |
| `1.82` | Removed CertsPage subtitle and panel URL preview line, aligned `#cert-guide-btn` to `h-10 rounded-xl text-sm`, fixed `cg_deploy.py` `SyntaxWarning`, restored UI/shell i18n parity (0 problems), added cert/custom-mode regression tests. |
| `1.81` | Allow certificate/domain changes and external manual sync in custom server mode (preserving `custom_config.yaml`); replaced tall right-hand cert guide card with compact「配置指引」modal button. |
| `1.80` | Audit fixes, deep HTTPS cert/renewal hardening, `Network`→Cluster & `SquareArrowUpRight`→Outbounds nav icon swap, condensed handoff; promoted to `test` and `main`. |
| `1.79` | Manual cert SAN detection, 6h external watch, in-panel HTTPS address switching (test-only; superseded by `1.80`). |
| `1.78` | Verified panel address migration (`cluster-address-v1`), SingGate desktop/retry/MCP parity. |
| `1.76–1.77` | Concurrent leave notifications, orphan relay reconciliation, rejoin revocation safety. |
| `1.73–1.75` | NaiveProxy mixed inventory, SingGate peer names/upgrades, removed cross-product AnyTLS relays (maintenance mode). |
| `1.70–1.72` | NaiveProxy (UoT) & Sudoku v2 on Mihomo v1.19.36, live outbound latency checks, cleaner Outbound nodes card. |
| `1.24–1.69` | Multi-lang CLI/panel (zh/en/ru/fa), geo data pre-download, draft/apply isolation, `clashgate cert`, CSP, CPU-level Mihomo downloads, single `cg-cluster-in` inbound, hot SIGHUP reload, custom server mode, `vless-enc`/`vless-xhttp`, Liquid Glass & Christmas skins, ARI/short-lived IP certs, MCP (50 tools), backup/restore, TelemetryDeck heartbeat, SSH deploy, cluster config sync, `handoff/` restoration. |
