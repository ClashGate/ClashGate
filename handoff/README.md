# ClashGate Agent Handoff Guide

### Handover to the next maintainer · 2026-12-27

The test channel now serves [1.79 at db87f9c](https://github.com/ClashGate/ClashGate/commit/db87f9c0dcde5aa05d7692a2d5269a1b28e7d524). Main stayed at 633f60a, version 1.78. This project updates from branch files. There is no separate 1.79 GitHub Release. Start from the latest test branch including this handover. The next code version is 1.80. Do not promote without explicit owner approval.

The tracked panel/dist bundle was built with npm run build in panel/web and committed. The owner explicitly requested no tests. No unit, integration, browser, live server or public CA checks ran for 1.79. The push used [skip ci]. Keep this distinction in future reports.

- The reference UI is SingGate v0.48-test.4. Show the complete HTTPS URL and configured panel port on the candidate, wildcard preview and confirmation. Keep bare hostnames in certificate validation. The cluster card starts with the existing panel tab. SSH is second. Show a port conflict after failed deployment only.
- Entry points are scripts/lib/cert.sh, scripts/cmd/clashgate.sh, panel/cg_manual.py, panel/cg_http_certs.py and panel/cg_http.py. The Vue flow uses useCerts.js, CertsPage.vue, useCluster.js and ClusterPage.vue. The new authenticated /action/cert-select runs the CLI with CS_PANEL_CERT=1 to keep the panel process alive. The older /action/cert-mode remains available to existing clients. Keep the manual file paths and private key contents out of logs.
- Open items for future acceptance include switching the active hostname over an existing browser session, offline peer reconnection and SSO, renewal through rotating symlinks, mismatched key rollback and confirming the panel and Mihomo both serve the new chain. Manual synchronization runs in the managed panel process, skips custom configuration and may restart a running Mihomo. The external service handles issuance. Some new messages still need localization beyond Chinese and English.
- Keep the existing panel password, node identities, cluster credentials and subscription token. Clients may need the new subscription host. Do not reinstall an active server for an upgrade. No owner VPS was modified.

### 1.79 on test · certificate sources and cluster entry (2026-12-27)

Test branch only. No local tests or CI requested. The tracked desktop bundle was rebuilt. Stable remains at 1.78. Mobile is deferred.

Use the manual option in install.sh, clashgate cert or HTTPS. The CLI accepts --cert-file and --key-file together. Create the upload directory before asking for files. The panel also accepts direct uploads via a session and CSRF protected action. Keep source files and Nginx untouched. cg_manual.py reads a PEM pair, checks the key and validity, and selects a SAN. Prefer the existing covered host, otherwise a single host or unique local DNS match. Require a concrete name for wildcard-only certificates. Render the full panel URL with port throughout.

Store external paths in certs/source.json with root-only access. The managed panel checks on start and every six hours. Keep the same host and restore the prior pair on a core restart failure. External issuers remain responsible for renewal. Uploads have no source tracking. ACME still uses certctl.sh. Panel switches use the CLI backup and validation path without restarting the initiating panel. Address changes announce the new URL to peers. Preserve subscriptions and nodes. Cluster opens on adding an existing panel, confirms the destination and keeps SSH deployment as the second tab.

### 1.78 on test and main · address migration and SingGate parity (2026-12-27)

Owner decision for both products. A certificate or host change must preserve cluster membership, existing nodes, ports, credentials, routing and subscription tokens. Upgrade all peers before switching. External clients using the old URL may need to replace the host while keeping the path and token. Ensure DNS and the new HTTPS port are reachable first. Desktop scope only.

Authenticated status announces the current origin. Treat third-party addresses as hints. Before committing a change, POST a fresh nonce and the receiver ID to /api/cluster/address-proof over HTTPS. Verify the original pairing key via HMAC-SHA256 over the newline-separated protocol label cluster-address-v1, sender ID, receiver ID, canonical origin and nonce. Never send a pairing key to the candidate. Reject conflicts and roll back failed local applies. Same-product relays follow the move. Mixed links retain SSO and node sharing without enabling mixed relays.

The cert command keeps node fragments, auth and cluster state intact. Startup announces the new URL. The existing watch and Check handle missed notifications. A staged edit delays migration until a later retry. Test with the local Python suite and SingGate's mixed HTTPS fixture. No live VPS or public ACME switch was performed. Publish both branches with rebuilt panel/dist and no release tag. Restore the main installer defaults on stable.

Desktop parity with SingGate 0.48 uses 18px Lucide icons, stroke 1.8, trailing locks and 42px rows. Keep Convert after the shared tabs. Manual tasks show a branded progress dialog. Auto checks stay quiet. Count online and offline members separately from unpaired invitations. Deployment results with passwords are limited to the initiating session for ten minutes. Never log or persist them in the browser.

Keep acme.sh ARI scheduling. Track up to three consecutive automatic failures per leaf, host and mode, independently of manual attempts. Preserve the diagnostic until success. The HTTPS page follows the exact task ID, and the MCP certificate status includes the failure count. Reject non-boolean MCP flags. Ignore imported-node snapshots from before a membership or address change. Preserve unsaved custom server text through unrelated state refreshes and in-flight saves. Cluster tests mock external peers. The HTTPS end-to-end suite uses loopback panels, cached geodata and a local proxy client.

### 1.77 on test · rejoin safety

A revoked link alone does not establish which side left. Drop that local link and skip stale introductions in this pass. Only explicit departures and removals should be advertised to other members. No departure broadcast on rollback or on receipt of leave(all). Prefer 1.77 over the intermediate 1.76 build. The three-panel local HTTPS test covered a missed leave with the leaver shut down, surviving traffic and final listener cleanup.

### 1.76 on test · departure reconciliation

On exit, remove local links and notify paired peers concurrently. The manual check repairs live entries even at zero members, prunes orphan imports and exchanges recent departure timestamps between ClashGate peers. A timeout alone never removes a link. A newer pairing supersedes a departure. Keep native VLESS relays on ClashGate only, including custom mode and consistency checks. Cross-product membership and explicit node imports remain supported. Test channel only.

### Historical 1.75 mixed cluster review

**Cluster → Add an existing panel** takes one HTTPS panel origin and the other panel's password. Either side can start. Both must be able to reach and verify the advertised HTTPS origins. Pair directly, introduce reachable members and install reciprocal server exits. Retain native VLESS Encryption between ClashGate instances. Use AnyTLS for SingGate links. The mixed inbound always exits directly.

This change targets `test` only. The reviewed baseline was 1.66 through 1.68 and the documentation tip `515da88`. SingGate 0.22 is the paired release. See the review and local verification notes at the end. The old 1.66–1.67 workflows are retired.

This document is for agents taking over ClashGate development. It covers product principles, repository layout, the release process, and rules you must follow, so later versions can be handed off seamlessly. Current test version: **1.79**. Next version number: **1.80**. Public repository: https://github.com/ClashGate/ClashGate


> **Keep this file.** It is the handoff guide for whoever continues ClashGate, agent or person: the product rules the owner decided, the release process, where the version number lives, and the version history with the reasons behind changes. Nothing imports it and it is not installed (it is not in `CS_TREE_PARTS`), so to a cleanup it looks unused, but it is the only record of these decisions. Do not delete, move or shorten it in a cleanup: "Clean up unused files" deleted it once (1.63) and 1.65 had to restore it from git history. Keep it in English. Update it in the same commit as every version bump: the current and next version above, a row in section 8, and any new owner decision in section 9.

---

## 1. Product positioning and principles

ClashGate is a Mihomo proxy server for beginners. Simplicity matters more than 100% feature coverage.

- **Make choices for users.** Do not add options, subcommands, explanatory asides, or extra scope on your own. The more you take on, the more bugs you get.
- **Keep user-facing output and docs minimal.** Do not explain “why”; over-explaining is a mistake.
- **The installer must set up every dependency up front** (including geo data `geoip.metadb`, `GeoSite.dat`, and `ASN.mmdb`). Users must not hit errors later when they first use a feature.
- **Updates must fix existing installs automatically.** Do not require a manual step.
- **Panel skins:** 默认 (default, light), 深色 (dark), 玻璃 (glass, frosted translucent cards, hand-written `src/theme-glass.css`; every rule starts with `html[data-theme="glass"]` and keeps the no-backdrop-filter / reduced-transparency fallbacks) and 圣诞 (christmas, also auto-selected Dec 22–28 when no manual skin is saved; 1.52), picked in Settings and kept per browser (`theme.js`, `<html data-theme>`). The default stays light; do not make another skin the default. `src/theme-dark.css` is generated: after changing colours in `style.css` or adding an arbitrary colour class (`bg-[#...]`), run `python3 panel/web/dark-theme.py` (a test fails while it is out of date).
- **Content-Security-Policy** (`CSP` in `panel/cg_http.py`): no inline scripts except `_THEME_JS` (allowed by its hash). Put new browser code in the Vite bundle; page data goes into the `cs-boot` JSON block.
- **Fix rough UI spots directly**; do not ask first. Keep cards and forms symmetric. Accent color is `#1d6fe0`. The brand icon is a cat.
- **Panel languages:** Chinese / English / Русский / فارسی, default Chinese. Installer and CLI: Chinese / English / Русский (`clashgate lang` or `CLASHGATE_LANG`).
- **Development language** (dev docs, code comments, commit messages) is English. User-facing source strings are Chinese, translated to en/ru/fa with CI parity checks (`check_i18n.py`, `check_shell_i18n.py`).
- License: MIT.

---

## 2. Architecture and layout

The unified install directory is `/etc/clashgate`. The management command is `/usr/local/bin/clashgate` (a symlink to the installed `scripts/cmd/clashgate.sh`). The core binary is `/etc/clashgate/mihomo`, running as the `mihomo` user. In certificate modes the panel serves HTTPS itself (sharing `/etc/clashgate/certs` with the core). **Do not use Caddy or a reverse proxy.**

### Install modes

- **No-certificate mode** (`MODE=no-cert`): generates only VLESS Reality nodes and prints a client config after install.
- **Automatic-certificate mode** (`MODE=auto-cert`): obtains and renews a Let's Encrypt certificate for a domain or public IPv4/IPv6 (`--cert-mode ip`, short-lived ~6-day ARI cert), and provides the HTTPS admin panel and a subscription URL.
- **Manual-certificate mode** (`MODE=auto-cert` and `CERT_MODE=manual`): uses a certificate the user supplies; after validation, the panel and subscription are provided the same way.

Certificate methods (`CERT_MODE`; all can be switched on the panel's 「HTTPS 证书」 (HTTPS certificate) page):

| Value | Name | Notes |
| --- | --- | --- |
| `port` | 端口模式 / IP 证书 (port mode, default) | Temporarily binds port 80 during issue/renew; also used for Let's Encrypt IP certificates when `DOMAIN` is a public IP |
| `dns` | DNS API 模式 (DNS API mode) | Cloudflare API Token; port 80 not required; supports `*.` wildcards |
| `manual` | 手动证书 (manual certificate) | User places the cert in `/etc/clashgate/certs/`; no issue or renew |

The default certificate source is the Let's Encrypt production environment (`TLS=production`). Do not issue a “production self-signed certificate” as the user-facing solution. If issuance fails, the install or the panel action stops with the reason (1.48: no temporary or self-signed fallback, see section 9); `TLS=internal` is for development only and does not use ACME.

Subscription URL: `https://<domain>:<panel-port>/sub/<token>/mihomo.yaml` (the filename `mihomo.yaml` is allowed).

Inbound protocols the panel can add: VLESS Reality, VLESS Encryption, Shadowsocks, Hysteria2, Snell v6, AnyTLS, TUIC, TrustTunnel, ShadowQUIC, Mieru, NaiveProxy, Sudoku v2, HTTP, SOCKS5. Custom server mode also offers VLESS XHTTP (`CUSTOM_ONLY_TYPES`).

### systemd units

| Unit | Role |
| --- | --- |
| `mihomo.service` | Core. Runs `mihomo -t -d /etc/clashgate -f /etc/clashgate/config.yaml` before start |
| `clashgate.service` | Admin panel (certificate modes only). `python3 /etc/clashgate/panel/panel.py serve --config /etc/clashgate/panel.json` |
| `clashgate-cert.service` / `clashgate-cert.timer` | Calls `certctl.sh auto` every 6 hours (ARI & ~6-day IP certs; domain failures back off `min(n, 3)` days, IP cert failures retry on the 6-hour cadence) |

### Repository layout (source)

| Path | Role |
| --- | --- |
| `install.sh` | One-click install entry. When run via `curl\|bash`, downloads the branch tarball from GitHub, then hands off to `scripts/cmd/clashgate.sh` to install. Language: `CLASHGATE_LANG=zh\|en\|ru` or an interactive prompt, saved to `/etc/clashgate/clashgate.env` |
| `uninstall.sh` | Same as `clashgate uninstall` |
| `scripts/cmd/clashgate.sh` | CLI and the main install / update / uninstall flow |
| `scripts/lib/common.sh` | Version constants, paths, env persistence, `install_files`, update channels |
| `scripts/lib/core.sh` | Dependencies, core download, `ensure_geodata`, config rendering, systemd, opening the host firewall if ufw/firewalld is enabled |
| `scripts/lib/cert.sh` | Certificate preflight, DNS check, manual certs, ACME issuance |
| `scripts/lib/acme.sh` | Pins and installs acme.sh 3.1.8 under `/etc/clashgate/acme.sh` |
| `scripts/lib/panel.sh` | Panel unit, subscription URL, panel password |
| `scripts/lib/i18n.sh`, `i18n.en.tsv`, `i18n.ru.tsv` | Installer and CLI translations |
| `scripts/certctl.sh` | `issue` / `renew` / `deploy`. When the panel invokes it, output is fixed to Chinese so failure reasons can be parsed. CLI language follows `CLASHGATE_LANG` |
| `scripts/init/` | Templates for the systemd units above (including the cert timer) |
| `panel/panel.py` | Panel entry point (Python 3.9+, stdlib only). Subcommands: `serve`, `hash-password`, `cluster-leave` (leave the cluster on uninstall) |
| `panel/cg_http.py` | HTTPS server and API (including `do_check_update`) |
| `panel/cg_http_certs.py` | Certificate and backup / restore routes (a mixin of `Panel`) |
| `panel/cg_http_cluster.py` | Cluster routes (a mixin of `Panel`): pairing, 检查, config sync, SSO quick-open, member upgrade |
| `panel/cg_config.py` | Node / inbound / config generation, `ensure_geodata`, `validate_config` (`mihomo -t`) |
| `panel/cg_inbounds.py` | Inbound protocol builders, custom-config parser, credential rotation |
| `panel/cg_pending.py` | Pending-reload log (待应用 drafts), draft baseline, reconciliation with the live config |
| `panel/cg_update.py` | Traffic stats, core updates, panel self-upgrade, channel checks |
| `panel/cg_cluster.py` | Cluster protocol |
| `panel/cg_deploy.py` | SSH one-click deploy of a new VPS (system `ssh` client, Cloudflare DNS, non-interactive install, pairing) and the cluster config sync bundle |
| `panel/cg_backup.py` | Backup export / restore (`.tar.gz` allowlist, size limits, rollback; no cluster identity) |
| `panel/cg_mcp.py` | Built-in MCP API (`POST /mcp`, JSON-RPC 2.0, Bearer token, off by default) |
| `panel/cg_cert.py` | Rewrites certificate paths in a config to this project's certificates |
| `panel/cg_yaml.py` | YAML read/write |
| `panel/cg_masque.py` | Cloudflare MASQUE registration |
| `panel/cg_qr.py` | QR codes |
| `panel/routing_mgr.py` | Server-side routing: `/etc/clashgate/routing/` + `routing.json`, assembled into the template |
| `panel/i18n_en.py` | English translations of server API messages (source strings stay Chinese) |
| `panel/web/` | Vue 3 + Tailwind frontend source (`package.json` version is `1.65.0`). `src/composables/usePanel.js` holds the shared core (boot data, toast, dialogs, `postAction`, server-state sync, tabs); each page's state and actions are in `src/composables/use*.js` and receive the core through one `shared` object |
| `panel/dist/` | **Committed build output.** After frontend changes, run `cd panel/web && npm ci && npm run build` and commit the `panel/dist` updates (CI checks `git diff --exit-code -- panel/dist`) |
| `resources/server.yaml.tpl`, `resources/client.yaml.tpl` | Server / client config templates |
| `resources/routing/` | Default routing groups (节点选择 / node select, 漏网之鱼 / final / unmatched) |
| `panel/web/public/assets/` | Bundled static images (`logo.png`, `mihomo.png`, `xray.png`) copied into `panel/dist/assets/` |
| `tests/` | Tests (see section 7) |
| `.github/workflows/ci.yml` | Runs `tests/run.sh` on every push and pull request |
| `handoff/` | This handoff guide. Not in `CS_TREE_PARTS`, so it is not installed onto machines |

`install_files` atomically replaces only these top-level items (`CS_TREE_PARTS`): `install.sh`, `uninstall.sh`, `panel`, `resources`, `scripts`. Config, certificates, the core binary, and geo data are kept.

### Important runtime paths (all under `/etc/clashgate`)

`config.yaml` (current server config), `custom_config.yaml` (user-supplied full server config), `clashgate.env`, `panel.json`, `panel_settings.json`, `sessions.json`, `ssh_known_hosts`, `certs/fullchain.pem` and `privkey.pem`, `client/`, `nodes.tsv`, various `*.yaml` fragments (controller / listeners / proxies / routing / cluster), `inbounds.json`, `client_routing.json`, `cluster.json`, `routing.json`, `routing/`, and the geo data files.

### Core mechanisms and common pitfalls

These invariants sit underneath most features; breaking them is where subtle regressions come from:

- **Locking & deadlocks:** `LOCK` (`cg_config.py`) is a **non-reentrant** `threading.Lock` protecting config files. Never hold `LOCK` while doing remote HTTP/SSH I/O, and never call another `LOCK`-acquiring helper (such as `refresh_cluster_fragments()`) from inside a `with LOCK:` block. Long-running cluster jobs serialize on `_CLUSTER_OP_LOCK`, and in-memory `Panel.cfg` / sessions serialize on `_SESSION_LOCK`.
- **Draft vs. live subscription isolation:** Panel edits write drafts and record a pre-draft snapshot (`cg_pending.py`). Client subscriptions read `live_nodes_and_inbounds()` from that baseline so unapplied nodes or rotated credentials never leak to clients before 「应用配置」.
- **Atomic writes, rollback & password ordering:** Multi-file changes (backup restore, custom-config apply, cluster config sync) must snapshot all touched paths (including `routing/` files) up front, write via `atomic_write()` (which preserves `mihomo` group ownership), run `validate_config` + `reload_core`, and roll back the entire snapshot on any failure. When overwriting `panel.json` passwords (e.g., cluster config sync), update the password hash and revoke old sessions **only after** config validation and core reload succeed.
- **Port conflict probing vs. self-occupancy:** Checking `used_ports()` alone misses other processes on the host; always probe with real `socket.bind()` (`port_is_available`) across the protocol's TCP/UDP needs, while avoiding 80/443, `PANEL_PORT`, controller port, and `cluster_reserved_ports()`. During config sync or restore, exempt `(port, proto)` pairs currently held by this panel's own user Mihomo listeners being replaced—otherwise reloading onto the same port falsely reports `EADDRINUSE`.
- **Cross-host config hygiene (backups & cluster sync):** Never carry a machine's certs, IP/domain, panel port, `node_name`, `cluster.json`, cluster fragments, or imported `cluster_nodes` onto another host. When syncing inbounds across machines, rewrite client `server`/`sni` and listener cert paths to the target host, and sanitize `|Cluster` references in synced/restored routing YAMLs (`_sanitize_routing_yaml_for_target`) so a target never references itself or unknown peers.
- **Cluster peer lifecycle:** Peer-bound SSO sessions (`cluster_peer`) must invalidate immediately once the peer disappears from `cluster.json`. Imported remote client nodes auto-prune on peer departure or online node deletion, never when a peer is merely offline. Reset status/cluster caches after any restore or config sync.
- **IPv6, secrets & packaging:** Always bracket IPv6 literals (`[::1]`) in URLs, controller addresses, and `Host` headers. Never pass SSH passwords, panel passwords, or API tokens on command lines (`SSH_ASKPASS` / `0600` temp files), and mask secrets before logging or returning errors. Keep shell scripts, `.tsv` tables, and systemd units LF-only (`.gitattributes`), and keep `type="module"` on the Vite ES entry in `render_spa_html()`.

---

## 3. Current CLI commands (v1.49)

With no argument: opens the management menu if already installed, otherwise starts install. `clashgate help` lists every subcommand.

| Command | Description |
| --- | --- |
| `clashgate status` | Show running status |
| `clashgate info` | Show node configuration |
| `clashgate log` | Show recent logs |
| `clashgate restart` | Validate the config, then restart the core |
| `clashgate sub` | Show the subscription URL (certificate modes only) |
| `clashgate reset-sub` | Rotate the subscription URL; the old URL stops working immediately (certificate modes only) |
| `clashgate reset-password` | Reset the panel password to a random value (certificate modes only) |
| `clashgate cert [domain]` | Change the domain (certificate modes only). In a terminal it first asks for the certificate method (port / DNS API / manual; Enter keeps the current one), then the domain, then the token or the certificate files; one short y/N confirmation. Gets the new certificate first (manual mode: from `/etc/clashgate/certs.new/`); if that fails, nothing changes. Then, like a reinstall: leaves the cluster, deletes every inbound node and creates one new default VLESS Reality node, and rotates the subscription token and the Zashboard API secret. Keeps the panel password and port, server outbounds and routing. Refuses while panel drafts are pending or the custom server config is on |
| `clashgate update` | Update the core, scripts, and panel together (the panel's 「升级」 (Upgrade) action and auto-update also call this) |
| `clashgate lang [zh\|en\|ru]` | Switch and save the CLI language (no argument: choose from a list) |
| `clashgate install` | Reinstall (choose the mode when prompted) |
| `clashgate uninstall` | Uninstall: leave the cluster first if linked, then delete the install. **Do not touch firewall ports** (do not add logic that closes ports that were opened) |
| `clashgate help` | Help |

Removed; do not add them back: `clashgate passwd`, `clashgate reset-secret`, and the split `update core` / `update self` commands. Changing the panel password and resetting the Zashboard secret are done in the panel; certificate renewal and the certificate method are on the panel's 「HTTPS 证书」 page. `clashgate cert` came back in 1.37 with a different job (changing the domain, see above) at the owner's request.

Hidden flags for development and testing (do not put these in user docs): `--domain`, `--cert-mode port|dns|manual`, `--cf-token`, `--panel-port`, `--controller-port`, `--staging` / `--tls-staging`, `--production`, `--tls-internal`. For certificate tests, use staging or reuse an existing certificate. **Do not re-issue certificates against the Let's Encrypt production environment in tests.**

---

## 4. Mihomo conventions

- Follow the [official Mihomo docs](https://wiki.metacubex.one/en/).
- **Do not put “mihomo” in downstream names** (the user-visible product name is ClashGate). The subscription filename `mihomo.yaml` is allowed; the core binary, `mihomo.service`, and the core's home directory belong to the core itself and are out of scope.
- **Never** put `skip-cert-verify` in issued client configs (generation strips the field; tests also check that sources must not contain `skip-cert-verify: true`).
- **Do not add a CDN mode.**
- **IPv6-only servers:** the installer prefers a public IPv4 and falls back to IPv6 (`SERVER_IP`). When `SERVER_IP` is IPv6, both `core.sh assemble_config` and the panel's `assemble_config()` rewrite `0.0.0.0` listeners / controller to `::` and replace the template's `dns:` block with `DNS_IPV6_ONLY` (system resolver, AAAA); the panel listens on `::`. Keep the two assemblers in sync. GitHub has no IPv6, so such servers need NAT64/DNS64 (or similar) to install.
- **Firewall:** install and the panel only ever *open* ports in ufw / firewalld; nothing closes them (node deletion, cluster changes, uninstall).
- Mihomo v1.19 uses `geoip.metadb` (do not rely only on the older `country.mmdb`). Install and `clashgate update` both call `ensure_geodata`, which pre-downloads `geoip.metadb`, `GeoSite.dat`, and `ASN.mmdb` into `/etc/clashgate` with system curl. Panel startup and `validate_config` also fill in any missing files.
- When the panel or scripts run `mihomo -t`, they must **symlink** these geo files (and certs, ruleset, and similar) into the temporary directory. The core must not download them during validation (its built-in DNS may fail to resolve at that point).

The core version pinned by the test suite is `MIHOMO_VERSION` in `tests/run.sh` (currently `v1.19.36`).

---

## 5. Branches and release process

The public default branch is `main` (stable). `test` is the test channel.

1. Develop and push on `test`. **Every feature or fix pushed to `test` must bump the version** (copy- or docs-only changes are the exception; see below).
2. The project owner verifies on a real machine (the owner clicks 「检查更新」 (Check for updates) in the panel).
3. **Push to `main` only after the owner explicitly agrees.** A version that fails acceptance is retired and must not be reused.

Version numbers are compared as **integers per segment** (`parse_version_tuple`): `1.09 < 1.10 < 1.49`. **Never write `1.1` or `1.2`** (they sort before `1.09`). The next numbers are `1.39`, `1.40`, and so on.

Commit messages are in English. **Never force push.**

**Copy- or docs-only changes:** do not run tests, do not wait for CI, and push directly. `test` and `main` have already diverged, so do not merge just to carry a doc; commit the same file separately on each branch. These changes **must not bump the version.** The `handoff/` directory follows this rule.

### Merging an accepted `test` into `main` (the branches have diverged; a fast-forward is not possible)

Create a worktree on `origin/main`, then:

```bash
git merge --no-ff --no-commit -s ours origin/test
git read-tree -m -u origin/test
git checkout origin/main -- .github
```

Then set the default branch back to `main`:

- `install.sh` header URL: `.../ClashGate/main/install.sh`
- `install.sh`: `${REPO_BRANCH:-main}`
- `scripts/lib/common.sh`: `REPO_BRANCH=${REPO_BRANCH:-main}`

(On the `test` branch these three defaults are `test`. They must be changed back on merge, or a stable install will pull from `test`.)

Then commit and `git push origin HEAD:main`. Do not force push.

The usual content difference between `test` and `main` is only those default-branch values, plus `.github` (keep the workflow history that is already on `main`).

---

## 6. Version bump locations and the update check

When bumping a version, update all of the following at the same time (1.31 as the example):

| Location | Form |
| --- | --- |
| Version badges in `README.md` and `README.en.md` | `v1.31` |
| `panel/panel.py` file-header docstring and `VERSION` | `v1.31` / `"1.31"` |
| `panel/routing_mgr.py` file-header docstring | `1.31` |
| `panel/web/package.json` and `package-lock.json` | `1.31.0` (three segments) |
| `CS_VERSION` in `scripts/lib/common.sh` | `1.31` |
| `CS_SOURCE_SHA` in the same file | `YYYYMMDD-vX.YY` (e.g. `20261120-v1.31`) |
| Version order list in `tests/test_panel.py` | Append the new version to `order` |
| First-line comment in `tests/golden/subscription.yaml` | `Generated by ClashGate v1.31...` |

Also update the version-comparison comments at the top of `common.sh` and `panel.py` to the new version, and name the next version number.

### Panel 「检查更新」 (Check for updates) mechanism

`fetch_channel_tip()` in `panel/cg_update.py`:

1. Resolve the repo and branch for the active channel: 正式 (stable) → `ClashGate/ClashGate@main`; 测试 (test) → `ClashGate/ClashGate@test`.
2. First call the GitHub commits API for that branch's tip SHA, then read `scripts/lib/common.sh` at that commit (raw reads by branch name can be cached for about five minutes). On failure, fall back to reading by branch name.
3. Parse `CS_VERSION` (and `CS_SOURCE_SHA`) from the file.
4. `check_panel_update()` compares with `parse_version_tuple`; only a **strictly newer** version counts as an update.

`POST /action/check-update` is handled by `do_check_update` in `cg_http.py`. On exception it returns **400** with the message 「检查更新失败：无法连接 GitHub 获取最新版本（…）」 (Update check failed: cannot reach GitHub for the latest version (…)). The server must be able to reach GitHub.

A panel upgrade actually runs `clashgate update` detached from the panel process (the update restarts the panel service itself, so it cannot finish synchronously inside the request).

---

## 7. Tests

Run the full local suite in one shot:

```bash
tests/run.sh            # everything (including the frontend build check)
tests/run.sh --no-build # skip the frontend build
```

Flow: `bash -n` on every script → `shellcheck` (warning level, excluding SC2034; missing shellcheck is a failure in CI) → if `MIHOMO_BIN` is unset, download the pinned core into `tests/.cache` → pre-download geo data into `tests/.cache/geo` → `python3 -m unittest discover -s tests -v` → `python3 tests/cluster_e2e.py` → frontend and shell i18n parity checks → frontend `npm run build`, and `panel/dist` must match what is committed.

Main test files: `tests/test_panel.py` (a throw-away `/etc/clashgate` tree + `mihomo -t`), `tests/test_seed_load.py` (script paths that import the panel), `tests/cluster_e2e.py` (multi-panel HTTPS cluster on one machine, using a throw-away CA; no real certificates are issued), `tests/check_i18n.py`, `tests/check_shell_i18n.py`. `tests/node-check.sh` is a pre-release check that imports a subscription into a local client; it is not part of CI. `tests/test_certctl.py` runs the real `certctl.sh` control flow against a fake ACME client (no CA requests).

Guard tests that catch refactor slips without running the code path: `test_panel_modules_use_only_bound_names` (every name a panel module uses is defined, imported, a builtin or bound from `panel.py`; a missing import broke the first cluster join in 1.51-1.55) and `test_user_messages_are_translated` (every message the panel shows has an entry in `panel/i18n_en.py`; `check_i18n.py` then requires the same keys in the `server` section of `locales/ru.json` and `fa.json`). When you add a user-facing server message, add it to all three.

CI: `.github/workflows/ci.yml`, `ubuntu-24.04`, Node 24, runs `tests/run.sh` on every push and pull request. Editing `.github` needs a token with the `workflow` scope; if `git push` is rejected, edit the file in the GitHub web UI.

Tests **must not** re-issue certificates against the Let's Encrypt production environment: use `--staging`, reuse an existing certificate, or the throw-away CA in the test fixtures. A reinstall keeps the acme.sh account and already-issued certificates, which avoids rate limits.

---

## 8. Recent version history

| Version | Highlights |
| --- | --- |
| 1.24 | Installer and CLI languages zh/en/ru; added `clashgate lang` |
| 1.25 | `certctl` output follows the CLI language; when the panel invokes it, output is fixed to Chinese so it can be parsed |
| 1.26 | README 「常用命令」 (Common commands) rewritten as grouped tables |
| 1.27 | Removed 「系统要求」 (System requirements); 「一键安装」 (One-click install) keeps only the command itself |
| 1.28 | Only `clashgate update` remains; dropped `update core` / `update self` |
| 1.29 | Removed the CLI `passwd`, `reset-secret`, and `cert` commands; uninstall only leaves the cluster and no longer closes firewall ports |
| 1.30 | Install checks print only the step header unless a check fails; the final summary is shorter |
| 1.31 | Pre-download geo data on install/update; the validation temp dir links geo files; the panel fills in missing files; yahoo removed from the Reality SNI pool |
| 1.32 | Added three opt-in panel skins (Airmail, Metro map, Departures); rolled back in 1.34 |
| 1.33 | Redesigned the opt-in skins (Bento, Console, Flow) and removed the duplicate copy button in the subscription QR modal; rolled back in 1.34 |
| 1.34 | Reverts the opt-in panel skins to restore the 1.31 UI; keeps only the removal of the duplicate copy button in the subscription QR modal |
| 1.35 | `clashgate update` keeps the live config while panel drafts are pending; the panel clears drafts that an older update already made live |
| 1.36 | Node status counts only the core's own sockets; a manual inbound port held by another program is rejected; `/api/*` answers 401 when the session expired; certificate issue / mode switch runs as a background job the page polls (with elapsed time); `clashgate reset-sub` drops a pending panel link change; the CLI menu confirms link / password resets and reopens after `update`; the panel never closes firewall ports; an update that waited for panel drafts lands once they are applied or discarded; IPv6-only servers; 「应用配置」 asks first when nothing is pending; the global login cap spares sources that signed in before; `usePanel.js` split into per-page composables; home status rail redesigned (live nodes online + core uptime, pending count or 「已全部生效」, traffic split + speed between two refreshes, per-component update shortcuts); the page links `/assets/app.js` and `style.css` with a `?v=<content hash>` (cached for a year, ETag / 304 otherwise) instead of inlining ~450 kB on every visit |
| 1.37 | Added `clashgate cert [domain]` (menu: 「更换域名证书」): change the domain; the new certificate comes first and a failure changes nothing; then the cluster is left, the inbound nodes are reset to one new VLESS Reality node and the subscription token / Zashboard secret are rotated. Panel UI: nodes deleted in the draft stay listed as 「待删除」 until applied; routing groups get up / down buttons (dragging does not work on touch screens); the four modals are real dialogs (focus moves in, Tab stays inside, focus returns; ✕ has a label); Zashboard card moved to the home page; Settings order: password, update channel, auto update, core, panel version (new, with 检查更新), skin, custom server last; the tab title shows the pending count; new opt-in 「深色」 skin (owner request); the cluster works in custom-server mode: `custom_conf_with_cluster` replaces only the cluster listeners / member outbounds in the user's file (on every cluster change and when a custom config is saved), the user's proxy-groups decide whether members are used; a change the user's file rejects (e.g. a group naming a member that renames) is rolled back |
| 1.38 | DNS API mode checks before asking Let's Encrypt that the token can see the domain's Cloudflare zone (clear message instead of acme.sh's `invalid domain`); `clashgate status` counts only the core's sockets; the home page shows a certificate alert only when the certificate is temporary, missing, expired or under 14 days; a typed Reality SNI must answer TLS 1.3 from the server; the Settings 面板版本 card is gone (the home status rail has it); Content-Security-Policy: scripts only from the panel plus the hashed skin snippet, boot data is a JSON block read by `src/boot.js`; cluster members are exits only: each cluster inbound has `proxy: DIRECT`, so traffic from another panel never follows this server's rules and A -> B -> A cannot loop (Mihomo's loopback detector only catches a core dialing itself); existing links get it on the first panel start after the update (`refresh_cluster_fragments`), in custom-server mode too (the user's file gets it back on every cluster change / save even if it was deleted by hand) |
| 1.39 | Installer and panel core update pick the Mihomo build by x86-64 level from `/proc/cpuinfo` (v3 / plain / v2 / v1 / compatible, best first) and silently try the next one when `-v` fails (no message: it is a one-click installer, the user only sees 「已安装」): the plain amd64 build needs an x86-64-v3 CPU and stopped installs on older VPS CPUs ("can only be run on AMD64 processors with v3 microarchitecture support"); the test scripts use the `amd64-compatible` build. Cluster add / check / remove / leave run in the background from the page (`async=1`, `/api/cluster-task-status`); a blocking overlay shows the current step (connecting, the other panel reloading, this panel reloading, notifying members) and the seconds, and comes back after a page reload; other panels and the CLI still get a blocking answer. A click while another action is running now says so instead of doing nothing |
| 1.40 | Cluster: a 等待互联 entry (a panel the members know but this panel could not link with) records the members that reported it (`via`) and goes away with them (`_prune_pending`, also on load, so a stale entry from 1.39 disappears once its members are gone); the page can dismiss one (「忽略」, `/cluster/dismiss`; the next 检查 tries again). 检查 asks every member that knows a missing panel, not only the first, and says which member cannot reach it (「X 现在也连不上它：…」) instead of the generic 「对方面板没有响应集群请求」; asking a member for a ticket retries a timeout once (`ClusterTimeout`). Add / 检查 run in two phases (`cluster_batch`): first every link is exchanged and only saved (this panel stages its changes; `join` / `connect` with `defer=1` make the other panels stage theirs), then this panel sends `/api/cluster/apply` to every panel it touched (one reload each) and reloads itself once. A panel that reports a failed apply has undone its side and the new link with it is dropped here; one that does not answer applies by itself after `CLUSTER_STAGE_TTL` (180 s), and a panel start also applies links that are saved but missing from the config (`refresh_cluster_fragments`); panels before 1.40 ignore `defer` and answer 401 to `/api/cluster/apply`, which counts as done. If the final local reload fails, the links made in the operation are undone on both sides. Links authenticate with their own keys, so changing a panel password never drops them (now said under the password field; e2e covers it). Members that failed (badge 「连接失败」, was 「联系不上」) or miss links get 「重试」 next to 「移除」 (`/cluster/retry`: asks that member again, then a full 检查); 等待互联 rows get 「重试」 (检查) next to 「忽略」. The custom-server note on the cluster page is gone (owner request) |
| 1.41 | config.yaml and the panel's fragments write every listener / outbound as multi-line YAML (`render_extra`, `render_cluster_*` use `dump_yaml_proxies`); before, panel inbounds and cluster entries were one JSON object per line. On the first start `reformat_flow_entries` rewrites `listeners.extra.yaml` and the live config.yaml (only the format: both parsed and compared, `mihomo -t` on a copy, no reload; skipped with drafts and in custom mode) and `refresh_cluster_fragments` compares entries instead of text (format-only differences rewrite the fragments, no reload). `yaml_scalar` quotes strings a YAML reader would take as numbers (1e5, 0x1f, 1:30, .inf, y/n) or that start with `@` / backtick; the Reality short-id is quoted (an all-digit id like 01234567 lost its leading zero). 退出集群 drops the links here first (one reload) and tells the members from a thread (a member not reached drops its link at its next 检查). Only the first 添加到集群 shows the blocking overlay (title + seconds + step, no extra text); 检查 / 重试 / 移除 / 退出 run behind their own button (「检查中…」 with a small spinner, `clusterBusy`), the rest of the panel stays usable. 恢复默认服务端模板 says what happens, keeps the user's file as `custom_config.yaml.saved` and turns custom server off afterwards |
| 1.42 | One cluster inbound per panel: `cg-cluster-in` (one port, one VLESS Encryption key pair, saved as `inbound` in cluster.json by `ensure_cluster_inbound`), every member is one user (its own UUID, `link["in"] = {"uuid"}`) in it. Adding a member adds a user, removing one deletes that user; the port and keys never change (the port stays reserved while no member uses it). The pairing requests are unchanged (each side still sends port / uuid / encryption), so 1.42 pairs with older panels. Links made before 1.42 (`link["in"]` has a port: `_link_legacy`) keep their dedicated inbound until `cluster_migrate_links` moves them: it sends the member its new node (`/api/cluster/node`, staged, applied with the batch's `/api/cluster/apply`) and drops the old inbound here; it runs during 检查 and in the background after a start (`start_cluster_migration`, every 15 min while old links remain); a member before 1.42 answers 401 and keeps its link as it is |
| 1.43 | Fewer core restarts: `reload_core` sends `systemctl reload` (SIGHUP; Mihomo applies the file in place: unchanged listeners keep their connections, the controller is rebuilt, new connections wait during the switch) and waits for the expected ports before judging; it restarts only when the reload is refused (core not running) or the ports never come up. 应用配置 used to check the ports right after the signal, before the core had applied the file, so adding an inbound nearly always ended in a restart. Hot reload now also for the cluster, custom server save / off, 恢复默认服务端模板, the template refresh, the Snell migration and `clashgate update` when the core binary did not change. Still a restart: a new core binary, renewed certificates (listeners keep the certificate they loaded), `clashgate restart`, a failed reload's rollback. `clashgate update` checks the core version first (`update_core`): already the latest, no download; the version could not be fetched (API tried twice, then the releases/latest redirect) or the download failed: the panel update goes on, a warning at the end and `core_update_failed`, which `/api/upgrade-status` reports (`core_failed`) so the page says the core was not updated. The panel's 更新内核 gets the same retry / redirect fallback and tries the next build when one download fails. The cluster page's 检查 is shown with no members too (another panel may have added this one), and opening the page runs it once by itself (`autoCheckCluster`: quiet, no toast, at most every 30 s, not while something else runs) |
| 1.44 | Custom server: the add-node form shows the options the safe defaults lock as optional fields (`ADV_FIELDS` in `useInbounds.js`: passwords, usernames, Shadowsocks cipher, UUID / Short ID / Reality key / VLESS Encryption on-off, Hysteria2 obfs, Snell PSK, Sudoku AEAD / table), sent as `adv_*`; `build_inbound(..., advanced=True)` uses them only in custom mode, validates them, and keeps the defaults for blank ones. The 安全默认策略 badge and the 已锁定安全默认 notes are hidden in custom mode. Settings: turning custom server off always asks; with a custom config in use the message says it restores the default server template. 退出集群 is clickable during 检查 / 重试 and takes over: `_cluster_job` sets `_CLUSTER_CANCEL` instead of refusing, the check stops at its next step / change (`ClusterCancelled`, staged changes are not applied, the leave applies once) and does not overwrite the leave's status. New loading visuals: `CgSpinner.vue`, the cluster add overlay has a progress bar and lists the steps done so far. New 关于 page (`/about`, from Settings): version, a short changelog (`CHANGELOG` in `AboutPage.vue`: one line per version, newest first; add the new version there on every release), credits mihomo and Xray with their GitHub links. Home page: Zashboard on the right with 添加节点 under it (without a certificate 添加节点 moves up) |

| 1.45 | New inbound `vless-enc` (VLESS Encryption on plain TCP, the minimal config: one user with `flow: xtls-rprx-vision` and an ML-KEM-768 `decryption` from `mihomo generate vless-mlkem768`; UDP via XUDP inside the TCP stream; firewall TCP only). Custom server only: `vless-xhttp` (VLESS over XHTTP with the certificate and VLESS Encryption; plain optional fields: host (blank = the panel domain), path (blank = random), mode, VLESS Encryption on/off, UUID; the panel does not set up a CDN for the user). `listener_to_inbound` keeps the stored client of an unchanged `vless-enc` / `vless-xhttp` node (the ML-KEM client key cannot be rebuilt from the listener), and `derive_vless_encryption` derives the client key of an ML-KEM seed with `mihomo generate vless-mlkem768 <seed>`. New nodes only: TUIC drops `reduce-rtt`, ShadowQUIC sets `zero-rtt: false` and drops `quic-version-probe` / `max-idle-time` / `disable-mtu-discovery`, HTTP / SOCKS5 default to TLS when a certificate exists, Hysteria2 has no Salamander obfuscation by default (standard HTTP/3 with the real certificate; reset keeps the node's choice). TUIC is labelled without “v5”. The cluster page checks by itself at most every 30 minutes (was 30 s; the time is kept in localStorage). Settings: the 关于 card has no subtitle. Custom-mode add-node form: every select starts on its default option (`advDefaults`; `''` is never sent), and the VLESS encryption switch is labelled 量子加密 so it is not confused with the VLESS Encryption protocol. |
| 1.46 | UI polish. The add-node card keeps one height in custom server mode too (the invisible copies under `cg-stack` include each protocol's optional fields). Every busy button shows `CgSpinner` (light on primary, inherit on red / amber buttons), the core-update icon turns into the spinner, and copy buttons show a check mark while they say 已复制. Row actions on the outbound, cluster and routing pages use the shared `cg-btn-sm cg-btn-secondary` / `cg-btn-danger` (new `cg-btn-xs` for the rule-provider list) instead of hand-made sky / slate / rose buttons. The protocol tag in the node list is neutral (the status pill is the only colour), and the hidden subscription / Zashboard links show an eye icon. New opt-in skin 玻璃 (`glass`, `theme-glass.css`): frosted translucent cards over a fixed soft colour field (backdrop-filter blur + saturate, white rim and top highlight); only large surfaces blur; no refraction; falls back to near-opaque white without backdrop-filter or with prefers-reduced-transparency. `_THEME_JS` (and so its CSP hash) lists it. 关于: a GitHub link to the project (`REPO_URL`), and the credits show mihomo's and Xray's own logos (`public/assets/mihomo.png`, `xray.png`: the MetaCubeX and XTLS GitHub organisation pictures, bundled because the CSP allows images from the panel only). |
| 1.47 | Node list: a node in the draft (added / new password, not applied) gets no `single_config` / `readable_config` and is left out of `all_proxies_yaml`; 复制配置 / 复制全部配置 show 「请先点顶部「应用配置」再复制」 instead of copying draft credentials. The default and custom modes are two separate states: entering custom mode (`apply_custom_config`, from the default mode) keeps the default mode's nodes / inbounds / outbounds / providers (`*.tplbak`) and its controller port / secret (`DEFAULT_ENV_BAK`) aside; turning custom server off (`disable_custom_config`) saves the custom config as `custom_config.yaml.saved` and brings the default mode back exactly as it was. Nothing made in custom mode goes into the default mode and nothing of the default mode goes into the custom config. Routing groups are default-mode only (custom mode never touches them). Fallbacks: no saved default state or it fails `mihomo -t` -> one new VlessReality node, routing kept; that fails too -> 恢复默认服务端模板. HTTPS page: in DNS mode a changed token makes the button 「更新 Cloudflare API Token」 (`/action/cert-token`, `do_cert_token`): the token is checked against Cloudflare (`cf_token_check`, the zone lookup of certctl's `cf_zone_check`) and saved, no new certificate; `/action/cert-mode` with the same mode and a new token takes that path too. The certificate timer runs daily (`certctl.sh auto`, was hourly `renew`); after n failed requests in a row it waits min(n, 3) days. `certctl.sh` writes `/etc/clashgate/cert-failed` (epoch, mode, failures in a row, its messages and acme.sh output, token masked) when an issue / renew fails and removes it after a success; the HTTPS page shows the short reason (`cert_failure_state`, `cert_failure_reason`) until then, never for manual certificates. The panel's 立即申请 / 续期 is never held back. |
| 1.48 | No temporary certificate any more (it trained users to click through browser warnings). Install: a wrong domain record (`check_dns`, port mode) stops before anything is installed (no "continue anyway?"); the certificate is requested right after `install_files`, before `gen_nodes`, and a failed request stops the install with the reason (`issue_cert` dies), so `$STATE` does not exist yet and rerunning the install command is a clean install. `certctl.sh selfsign` is gone (`selfsign()` stays for `TLS=internal`, development only). `render_controller` never creates one: missing files are put back from acme.sh's `live/` copy, else it stops with the reason. A temporary certificate left by an older version is still recognised (`is_temp`, panel `certIsTemp`) and replaced by the daily renewal or 立即申请 / 续期. |
| 1.49 | Cluster member outbounds are named `<name>|Cluster` (`CLUSTER_OUTBOUND_SUFFIX`, `cluster_outbound_name`, `is_cluster_outbound`); the suffix is reserved (server outbounds and routing names may not end with it), plain names are free for the user. `cluster.json` carries `names_v` (missing/1 = 1.48 names): the first `_cluster_commit` (start-up `refresh_cluster_fragments` triggers it) renames them once and passes `renames` to `apply_cluster_live`, which rewrites the custom config's proxy-groups / rules (`rename_cluster_refs`) and keeps Zashboard selections (`_group_selections` / `_select_in_group`); staged batches keep their renames (`_STAGED["renames"]`), chained renames compose. A member's rename (`_update_link`) does the same. Leaving / removal: `drop_group_refs` removes departed `|Cluster` names from custom proxy-groups' `proxies` only (no DIRECT added, a group that would become empty is left, rules untouched); a refusing `mihomo -t` raises `ClusterError` naming the groups / rules (`cluster_ref_problems`). `CUSTOM_SAVED` and the editor's start text have no cluster entries (`strip_cluster_entries`). Background check `start_cluster_watch`: every `CLUSTER_WATCH_EVERY` (3600 s) + up to `CLUSTER_WATCH_SPREAD` (900 s), first 5–20 min after start; `refresh_cluster_fragments` (stray `|Cluster` entries count, `_drop_stray_member_outbounds`), then a status call per member: `bad_token` drops the link, a new name is followed, offline is only marked; one member's failure is recorded on its link and the rest are still checked. A user's cluster job takes over (`_WATCH["on"]` → `_CLUSTER_CANCEL`, waits up to 40 s for the lock). 恢复默认服务端模板 from custom mode restores the default mode's controller port / secret (`_saved_default_env`, `ENV_FILE` in the rollback). |
| 1.50 | The custom-server editor never shows cluster entries, in custom mode too (owner: users editing them by hand broke the cluster): `build_client_state` sends `custom_config_raw` as `strip_cluster_entries(cur_cfg, cluster_proxy_names())`; the file on disk and routing keep the full config. Saving puts cluster.json's current entries back (`apply_custom_config` → `custom_conf_with_cluster`), so edited or pasted cluster entries are replaced and the user's proxy-groups / rules may still name `<name>|Cluster`. A user listener on the cluster port (`cluster_reserved_ports` + `_CLUSTER_PORT_HOLD`) is refused before anything is written: 节点「{}」的端口 {} 已被集群互联使用，请换一个端口. |
| 1.51 | Stability, bug fixes, code simplification, and UI polish across Python backend, shell scripts, and Vue frontend: fixed `atomic_write` group ownership (`mihomo`) and temp-file cleanup, `validate_config` `routing/` symlink, 3-field `no-resolve` rule corruption, SS-2022 credential rotation, IPv6 controller port / Zashboard URL / cluster live apply, `_CLUSTER_CANCEL` reset for `cluster_watch`, UTC `parse_cert`, non-blocking core download lock, custom-mode guards on routing endpoints, `certctl.sh` safe env parsing and `deploy()` permission fix, RSA/EC manual key discovery, `load_env` CLI flag precedence, atomic `save_env`, `LC_ALL=C ufw`, frontend check-update error toast, poll race guard, RTL & mobile fixes, unified modal/button/skin styling, and pruned ~1,800 lines of unused frontend boilerplate. |
| 1.52 | Upgraded the `glass` skin (`theme-glass.css`) to an iOS-style Liquid Glass aesthetic (optical translucency, layered specular rims, atmospheric mesh backdrop, capsule controls, spring feedback, preserving cross-browser pure CSS and fallbacks); added a Christmas Easter egg (`theme.js` + `_THEME_JS` in `cg_http.py`) that defaults to `christmas` during Dec 22–28 when no manual skin is saved, while persisting explicit `'default'` choices so users can opt out. |
| 1.53 | Add-node card switches from the tallest-protocol ghost stack to natural per-protocol height with smooth `ResizeObserver` animation (`.cg-opt-wrap`), and `.cg-home` uses two independent desktop columns (`.cg-home-col`) so row heights never force blank space; tightened verbose UI copy across Inbounds, Advanced, Certs, Cluster, Routing, and Converter pages (synced across zh/en/ru/fa); clicking revealed sensitive fields toggles them hidden; unified `api.js` `getJson`/`postForm`, `App.vue` `navItems`, and `_controller` (with IPv6 `[::1]` fallback), plus added fine-grained locks on `Panel.cfg`/`sessions` and `UPDATE_CHECK_JSON`. |
| 1.55 | Updated acme.sh to 3.1.8, Vue/Tailwind/fonts and Vite 8/plugin-vue 6; migrated icons to @lucide/vue. Improved mobile controls, editor labels, keyboard radio groups, dialog scrolling/focus and transitions. Fixed file-import ref unwrapping, invalid-response false successes, and shell test architecture syntax. Added frontend regression tests to CI. |
| 1.54 | Session cookies now use a 14-day TTL with daily sliding refresh and `SameSite=Lax`, and signed-in visits to `/login` redirect to `/`; login form gains a password visibility toggle and submit spinner; added `Ctrl+S`/`Cmd+S` save shortcuts on YAML/rule editors, `beforeunload` warning for unsaved custom configs, immediate state refresh on tab visibility return, unified busy-action toasts, balanced Certs/Advanced copy, authenticated-first `do_cluster_leave`, and cross-platform `check_shell_i18n.py` regex fix. |

| 1.56 | Inbound list (`InboundsPage.vue`): the header counts nodes per state next to 「入站节点」 (`nodeCounts`: 运行中 and 待应用 always, 未运行 only when > 0; a zero count is neutral, `.cg-node-count.is-zero`); rows have no status pill any more. A row's state is only its protocol tag's border (`.cg-node-proto.is-live / is-pending / is-down`): a gradient under a solid fill that flows (green 6 s, amber 2.4 s, rose 1.4 s; static solid border with reduced motion), plus a tooltip and `sr-only` text. `nodeState`: waiting for 应用配置 (`pending_reload` or `pending_delete`) wins over listening, so rows and counts agree. Colours are theme variables only (`--color-green-600 / amber-500 / rose-500`, slate), so the dark skin follows without new generated rules. Same for the cluster members (`ClusterPage.vue`): the header counts 正常 / 异常 (`memberCounts`, `memberProblem`: `ok === false` or `missing`), 等待互联 only when > 0; the 双向互联 tag is gone, only 连接失败 / 互联不完整 remain. Count badges (服务端出站, 外部订阅源) are neutral slate. The Zashboard card dot is `.cg-live` following `controller_listening`. 关于 changelog trimmed to 8 entries. Fix: `vless_mlkem768_keypair` (moved to cg_config in 1.51) was not imported into panel.py, so `cg_cluster.vless_mlkem768_pair` raised NameError and the first cluster join (no shared inbound yet) failed; guard test `test_panel_modules_use_only_bound_names` checks every panel module for names nothing defines. |
| 1.57 | Certificate issue/reissue uses EC-384 with pinned acme.sh 3.1.8; keep conditional force and cron renewal for existing ECC records. Installer failures preserve the last 12 diagnostic lines rather than guessing DNS/firewall causes. ACME output masks the configured Cloudflare token before display and logging. Frontend rebuilt; tests skipped at the owner's request. |
| 1.58 | Added Let's Encrypt short-lived IP address certificate support (`CERT_MODE=port` with public IPv4/IPv6 in `DOMAIN`, `--certificate-profile shortlived`, ARI renewal via 6-hour timer with 6-hour IP failure backoff, `openssl -checkip`, IP-aware panel UI/messages, 2-day warning threshold, `--cert-mode ip` shortcut, and domain↔IP switching via `clashgate cert`). Fixed indented YAML node conversion (`useConverter.js` / `cg_yaml.py`), IPv6 URL bracketing and `verify()` loopback, IPv6 stale acme.sh record cleanup, `do_cert_action` failure reporting and `prev_token` masking, `do_cert_mode` env-write race (via `CS_CERT_MODE_OVERRIDE`/`CS_CF_TOKEN_OVERRIDE`), `certctl.sh deploy` ERR trap noise, `core.sh` `validate_conf()` `routing/` symlink, `scripts/lib/i18n.sh` exact-lookup ordering, and added `.gitattributes` enforcing LF for shell/TSV/unit files. |
| 1.59 | Fixed the 1.58 blank-page regression caused by loading Vite's code-split ES module entry without `type="module"` in `render_spa_html()`; split shared code into `shared-[hash].js` via Rolldown `codeSplitting.groups` so lazy page chunks never re-import `./app.js` (without `?v=<hash>`) and double-mount Vue. |
| 1.60 | Added built-in Streamable HTTP MCP API (`POST /mcp`, 50 tools including full server/client routing via `client_routing.json`), backup/restore modal, add-node modal, lightweight per-node traffic tracking, hidden empty pending UI, unified `SettingsPage` card heights (MCP details in modal), read-only cluster member nodes on `NodesPage` (version badge hidden, `< 1.60` members report outdated version cleanly), hidden zero `异常` pill on `ClusterPage`, and one-click remote cluster member upgrade (`POST /api/cluster/upgrade` + `POST /cluster/upgrade`). |
| 1.61 | Cluster member nodes on `NodesPage` now support copying node configs and one-click import/removal into this server's client subscription (`client_routing.json` `cluster_nodes`, auto-deduped `<member>-<node>` naming, auto-refreshing credentials on sync, `POST /cluster/client-nodes/{add,remove}`, MCP tools `add_cluster_node_to_client` / `remove_cluster_node_from_client`, and `core.sh` `render_client()` support); fixed stale `cluster.json` version blocking upgraded peers plus full-stack audit fixes across backend backup/concurrency/traffic/IPv6, shell certs/update, and frontend modals/themes (Dark/Glass/Christmas). |
| 1.62 | Imported cluster client nodes now auto-prune when a member leaves the cluster (`_drop_links` / `bad_token`) or deletes a node on an online peer (`fetch_cluster_member_nodes` / `cluster_watch_once`), while preserving offline peers and pending-delete drafts; backup export & restore now exclude HTTPS certificates (`certs/*` skipped on legacy archive restore so existing server certs stay intact); added privacy-first server-side daily anonymous heartbeat via TelemetryDeck Ingest API v3 (monthly-rotating SHA-256 hash, zero PII/frontend beacons, Settings toggle + `CLASHGATE_NO_TELEMETRY=1`/`DO_NOT_TRACK=1` opt-out, balanced 5×2 Settings grid). |
| 1.63 | Cluster SSO quick-open: a member asks this panel (`/api/cluster/sso`, link-authenticated) for a single-use token (`cluster_issue_sso_token`: short TTL, at most 64 outstanding) and opens `/cluster-login?token=`, which creates a session bound to that member (`cluster_peer`); `session()` drops it as soon as the member is gone from `cluster.json`, and an existing password session is kept. SSH one-click deploy (`cg_deploy.py`, cluster page): the system `ssh` client (password through `SSH_ASKPASS`, key through a 0600 temp file, `sudo -n` for non-root), optional Cloudflare A / AAAA records, the non-interactive installer, optional copy of this panel's config (`build_deploy_config_bundle`), then pairing into the cluster; the certificate mode is recommended per target (`deploy_recommended_cert`). Home page server info card (`host_info`) and status-rail polish. The cluster-wide password sync added here was reverted in 1.64. |
| 1.64 | Cluster config sync (cluster page): `/cluster/sync-config` sends `build_cluster_sync_bundle()` to the chosen members, each confirmed with that member's own panel password (checked on the member, rate-limited like logins); the member applies it with `apply_cluster_sync_bundle()`, which keeps its certificates, IP / domain, panel port, node name, cluster links and imported cluster client nodes, moves conflicting node ports (reported back) and rolls everything back if `mihomo -t` or the reload fails; the login password hash is replaced only after a successful apply, and other sessions are revoked. Changing the panel password changes only this panel again. Status rail: the pending card is gone (three fixed columns; a banner below when drafts exist). Server info card trimmed (empty IPv4 / IPv6 rows hidden). |
| 1.65 | Bug fixes. i18n: about 65 messages from 1.60-1.64 (backup, SSH deploy, config sync, member upgrade, MCP toggle, `重载失败：{}`) had no `TABLE` entry and showed in Chinese on en / ru / fa panels; added, plus `请求体过大（超过 {}MB 限制）` (the 16 MB routes) and the deploy auto-join failure with its password note; new guard test `test_user_messages_are_translated`. Backups never carry the cluster identity: `cluster.json`, `listeners.cluster.yaml` and `proxies.cluster.yaml` are not exported and are skipped when an older archive has them (`_BACKUP_MACHINE_FILES`); cluster entries are stripped from the exported `config.yaml` / `custom_config.yaml` and imported member nodes from `client_routing.json` (`_export_bytes`); on restore the target keeps its node name and imported cluster client nodes, a custom config gets the target's cluster entries (`custom_conf_with_cluster`) and routing files lose references to members the target does not have (`_sanitize_routing_yaml_for_target`) (`_for_this_machine`). SSH deploy checks host keys: `StrictHostKeyChecking=accept-new` with `/etc/clashgate/ssh_known_hosts` (trust on first use); a changed key stops with the `ssh-keygen -R` command to run after a reinstall. Two stale tests fixed (the cluster job handler moved to `cg_http_cluster.py`; the IP-certificate retry is `5 * 3600`, below the 6 h timer minus its 30 min jitter). This guide restored (deleted in 1.63) with the note at the top. |
| 1.66 | Historical separate enrollment and related-project card. The separate enrollment has been removed. |
| 1.67 | Historical directory and mediated quick-open. Retired. |
| 1.68 | Restored Add an existing panel and introduced direct mixed membership with AnyTLS exits. |
| 1.69 | Removed residual bridge handlers and UI, fixed mixed enrollment cleanup and ticket revocation, restricted node conversion to compatible options and skipped mixed configuration targets. Test branch only. |
| 1.70 | Added NaiveProxy with UoT and Sudoku v2 on Mihomo v1.19.36. Fixed certificate path rewriting during sync. |
| 1.71 | Added transport choices, Sudoku v2 HTTPMask and generated defaults, live outbound latency checks, YAML formatting and enhanced node import. |
| 1.72 | Removed the duplicate latency card and endpoint. Renamed the manual proxy card to Outbound nodes. |
| 1.73 | Added bidirectional NaiveProxy support (`https` / `quic` + `udp-over-tcp`) to mixed SingGate/ClashGate cluster inventory (`panel/cg_cluster_nodes.py`), paired with SingGate `v0.45-test.5`. |

| 1.74 | Synced SingGate peer machine names, added green-status SingGate badges, hid incompatible cluster nodes with concise placeholders, and allowed SingGate peers to trigger remote upgrade. |
| 1.75 | Stopped generating cross-product AnyTLS listeners (`cg-cluster-anytls`) and `|Cluster` proxy outbounds for `singgate` peers in `panel/cg_cluster.py`, preserving native ClashGate ↔ ClashGate VLESS Enc mesh (paired with SingGate `v0.45-test.7`). |
| 1.76 | Concurrent leave notifications and manual reconciliation of orphaned native relays and imports. |
| 1.77 | Distinguish revoked links and rollback from voluntary departure during rejoin. |
| 1.78 | Verify and sync panel address changes while keeping nodes, subscriptions and cluster trust. Align desktop controls, certificate retries and MCP validation with SingGate. |
| 1.79 | Detect manual certificate identities, sync external files, switch HTTPS addresses in the panel and align cluster entry with SingGate. Test channel only. |

Next version: **1.76**.

---

## 9. Deferred / do not

- Keep certificate previews and confirmations consistent with SingGate, including the panel port. Show port conflicts on remote installation failure only.

- Keep offline peers until an explicit removal or revocation. Reconcile orphaned native relays on Check, including after the final peer leaves.

- **Maintenance mode & no cross-product AnyTLS relays (owner decision, 1.75):** ClashGate is now in maintenance mode while primary feature development focuses on SingGate. Do NOT generate AnyTLS listeners or `|Cluster` outbounds for `singgate` peers (`ClashGate ↔ ClashGate` keeps native VLESS Enc mesh; `SingGate ↔ SingGate` keeps native AnyTLS mesh; cross-product pairing remains panel-management-only for SSO open panel, remote upgrade, and node inventory).
- **Testing pace:** for ordinary iterations, run only the checks relevant to the change. Before publishing a Release, verify the build and the main user flow; do not repeat the full suite without a specific reason.


- **Keep `handoff/README.md`** (owner decision, 1.65): see the note at the top. A cleanup must not remove it.
- **The cluster belongs to the machine, not to its configuration** (owner decision, 1.65): backups and cluster config sync never carry `cluster.json`, the cluster fragments, the node name or the imported cluster client nodes. Restoring or syncing onto another server must not give it this server's identity or links.
- **SSH deploy verifies host keys** (1.65, trust on first use through `/etc/clashgate/ssh_known_hosts`). Do not go back to `StrictHostKeyChecking=no` / `UserKnownHostsFile=/dev/null`.
- **The telemetry endpoint path `com.clsahgate` is correct as written** (owner: it matches the TelemetryDeck app). Do not "fix" the spelling.
- **Changing the panel password changes only this panel** (owner decision, 1.64). It reaches members only through cluster config sync, confirmed with each member's own password.
- **Lists show states as header counts, not a pill on every row** (owner decision, 1.56): inbound nodes show their state by the protocol tag's flowing border; cluster members are tagged only when something is wrong. Do not add a per-row 运行中 / 待应用 / 双向互联 label back. Count badges are neutral, not status colours.
- **Keep the 关于 changelog short and current.** On every version bump add one line at the top of `CHANGELOG` in `panel/web/src/pages/AboutPage.vue` (tests check that it starts with `VERSION`) and keep at most 8 entries.
- **Shadowsocks keeps `aes-256-gcm` as its default** (owner: it is for old clients). New bare (no TLS) nodes should be VLESS Encryption, not SS. No 0-RTT defaults on new protocols.
- **VLESS XHTTP stays in the custom server mode, as plain fields.** Do not add CDN wizards, hints or auto-filled CDN settings (owner: advanced users set it up themselves).
- **Hysteria2 obfuscation stays off by default** (Salamander drops the HTTP/3 cover); it is an option in custom server mode.
- **Buttons use the shared classes** (`cg-btn-primary`, `cg-btn-sm cg-btn-secondary` / `cg-btn-danger`); a busy button shows `CgSpinner` next to its 「…中…」 text (tests check this).
- **Default mode and custom mode never mix** (owner decision, 1.47): the default mode is for beginners and must stay stable. Do not carry nodes, outbounds or settings from the custom config into the default mode, or the other way round.
- **The certificate timer runs every 6 hours for ARI and short-lived (~6-day) IP certificates** (do not make it hourly); domain certificates keep `min(n, 3)` days failure back-off while IP certificates retry every 6 hours.
- **Changing only the Cloudflare API Token never requests a certificate.** Let's Encrypt allows few certificates per week; the token is checked against Cloudflare and saved, renewals use it.
- **Cluster member outbounds always end in `|Cluster`** (owner decision, 1.49) and nothing else may. On leaving, only remove the departed names from custom proxy-groups' `proxies`: never add DIRECT, never edit rules, say what still refers to them. Default mode needs nothing (include-all).
- **Cluster entries are never shown in the custom-server editor** (owner decision, 1.50): cluster.json owns them; saving puts the current ones back. Do not add a way to edit them by hand.
- **The background cluster check stays light** (owner: many VPS): about hourly, status calls only, never new links; it gives way to the user's cluster jobs.
- **Never fall back to a temporary or self-signed certificate** (owner decision, 1.48). The three certificate setups are: no certificate (no-cert mode), a certificate the script requests (port / DNS API), or the user's own (manual). If a certificate cannot be had, stop and say why.
- **Do not restart the core to apply a config.** Use `reload_core` (hot reload, waits for the ports). Restart only for a new binary or new certificates.
- **One cluster inbound per panel.** Do not go back to an inbound per link; a new member is a user in `cg-cluster-in`. Key rotation is not built in (owner: not needed); if it is ever added, rotate the shared keys and send every member its new node with `/api/cluster/node`.
- **Do not write one-JSON-object-per-line entries into config.yaml or its fragments.** Use `dump_yaml_proxies` / `dump_yaml_map`; tests compare parsed entries (`_section_items`, `_conf_cluster_entries`), not text.
- **Do not block the page for routine cluster actions.** Only the first add shows the overlay; 检查 / 重试 / 移除 / 退出 run in the background behind their button.
- **Do not reload a core in the middle of a cluster add / 检查.** Exchange every link first (staged, `defer=1`), then apply once per panel (`/api/cluster/apply`); a new cluster step that changes links must run inside `cluster_batch`.
- **AI config assistant:** deferred. Do not build it unless the owner explicitly asks.
- **Cluster: no multi-hop relays.** A cluster member is an exit only: every cluster inbound keeps `proxy: DIRECT` (`cluster_listeners`), so traffic from another panel leaves directly and A -> B -> A cannot loop (Mihomo's loopback detector only catches a core dialing itself). Do not remove it, and do not add chained relays (A -> B -> C); the owner decided they are not needed.
- **The root `README.md` / `README.en.md` must not mention the historical test repository or any other internal repository name.** Compatibility logic for older installs from that repository exists in the code; do not delete it, but do not put it in user docs.
- Do not add features, options, subcommands, or extra scope on your own. Do not do work that was not requested.
- Do not rewrite user docs to “explain the design”; keep them short. This handoff guide is for agents; do not copy its process notes into the README.
- This repository is public: do not put private server addresses, domains, passwords, accounts, or internal tooling details in the repo.


### Mixed cluster behavior and verification in 1.69

- Treat membership as a direct link. The old keyed bridge and its directory did not create direct exits between all members. Do not restore those routes, endpoints, stored sessions or configuration instructions.
- The existing cluster protocol uses hello and join with a reverse origin check. Reserve the AnyTLS port in memory until the join commits. Keep one listener with separate per-member credentials. Never replace a live mixed link on a duplicate join. Roll back a failed attempt with its own link key. One-time introduction tickets depend on a current sponsor.
- Member removal broadcasts forget and asks the target to leave all links. Leaving disconnects only the departing machine. Online checks reconcile stale links. Keep signed-in password sessions intact during quick-open and revoke membership-bound sessions when their link disappears. SSH deployment still needs SSH credentials.
- Config sync verifies the destination password per selected ClashGate member and includes the source password. Preserve certificate and cluster identity. Skip SingGate targets before requiring passwords or sending any bundle. Never send mixed upgrades. Incompatible nodes are marked and cannot be imported or copied. Keep unavailable snapshots distinct from confirmed deletions. Refresh compatible imported nodes from the authenticated source.
- `panel/cg_cluster_nodes.py` is the common node conversion boundary. Keep the standard-library module in deployments and rebuild the tracked Vue assets for UI changes. Check `tests/test_cluster_nodes.py`, the relevant cluster, version and SSO cases in `tests/test_panel.py`, the guard and i18n checks.
- The paired SingGate test `TestExistingPanelClashGateInterop` accepts `CLASHGATE_FIXTURE_REPO`, `SINGGATE_TEST_CORE` and `MIHOMO_TEST_CORE`. It uses loopback HTTPS with a trusted test certificate. The OS reload hooks and public addressing are replaced. Both directions of joining, introductions, one-time SSO, mixed sync exclusion and removal were checked. Separately, real sing-box 1.14.10 and Mihomo 1.19.35 carried TCP payloads in both directions through the rendered AnyTLS exits with local certificates and test inputs.
- The ClashGate native four-panel scenario also passed with real Mihomo traffic. The local runner used one loopback address with distinct ports, local geo files and explicit proxy routing for the test target. Public ACME, cloud firewalls, live deployments and cross-core UDP remain unverified.

### Protocol defaults in 1.70

- New Sudoku nodes default to v2. Keep existing v1 nodes on v1 during rotation. Only custom mode offers v1 creation. A v2 listener stores a private key and user credentials. Preserve the matching client record during custom edits and sync. Never copy a v2 listener key into a subscription.
- NaiveProxy uses the panel certificate, HTTPS and UDP over TCP. The listener also accepts QUIC. Test both protocols with Mihomo v1.19.36 or later.

### 1.71 on test

- Both add-node forms offer Sudoku v2 only. Keep existing v1 records, manual YAML and backend compatibility. No migration or version gate. Show transport and HTTPMask directly. Custom mode adds editable fields without a disclosure. Generate valid values for blank fields, never invent a fallback destination. The built-in Sudoku HTTPMask listener serves HTTP over TCP. Disable it for QUIC-only mode. NaiveProxy listens on TCP for HTTPS or UDP for QUIC.
- Live delay measurements use the local controller and a fixed HTTPS 204 endpoint. Never use draft credentials. Pass keep-fixed=true on group tests. Keep probe network calls and YAML processing outside LOCK.
- YAML formatting edits only the browser buffer. Use fixed yq expressions with stdin and file/environment operators disabled. Keep JSON-lines compatibility. The owner requested a single combined 1.71 release and skipped tests for this iteration.

### 1.72 on test

- Keep latency testing in the existing dashboard. The ClashGate server outbounds page should not duplicate it or call a separate delay API. Label the manual proxy card “Outbound nodes” and retain “Server outbounds” for the page.
