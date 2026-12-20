<h1 align="center">ClashGate</h1>

<p align="center"><a href="README.md">中文</a> · <b>English</b></p>

<p align="center">ClashGate · a simple, safe proxy server on the Mihomo core</p>

<p align="center">
  <img alt="Platform: Linux" src="https://img.shields.io/badge/platform-Ubuntu%20%7C%20Debian%20%7C%20Rocky%20%7C%20Alma%20%7C%20Fedora%20%7C%20CentOS-blue" />
  <img alt="Init: systemd" src="https://img.shields.io/badge/init-systemd-blue" />
  <img alt="Version: v1.62" src="https://img.shields.io/badge/version-v1.62-1d6fe0" />
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/license-MIT-green" /></a>
</p>

## What it does

- **One command to a working server**: deploy a Mihomo server on a common Linux VPS; the installer prints a ready-to-use client config.
- **Two install modes**:
  - No-certificate mode: just a server; VLESS Reality nodes are generated for you. The quickest start.
  - Auto-certificate mode: use a domain, or your server's public IP directly (no domain or Cloudflare; ~6-day short-lived Let's Encrypt cert auto-renewed via ARI), plus an HTTPS admin panel and a subscription link.
- **Four ways to get the certificate**: port mode (validated over port 80), IP certificate (public IP validated over port 80), Cloudflare DNS (no port 80 needed), or upload your own. Switch in the panel.
- **Many protocols**: VLESS Reality, VLESS Encryption, Shadowsocks, Hysteria2, Snell v6, AnyTLS, TUIC, TrustTunnel, ShadowQUIC, Mieru and Sudoku, added in a few clicks.
- **Subscription link**: import it into Mihomo / Clash clients; when nodes change, clients just refresh the subscription.
- **Server-side routing**: send different sites through different exits with rules in the panel; advanced users can swap in their own server config.
- **Cluster**: link several ClashGate servers so one subscription link carries the nodes of all of them.
- **Low maintenance**: check for updates in one click or turn on auto-update; core updates and certificate renewals are handled for you, and a runtime dashboard (Zashboard) is included.
- **Multi-language**: the admin panel speaks 中文, English, Русский and فارسی; the installer and command line speak 中文, English and Русский.

## Install

```bash
curl -fsSL https://raw.githubusercontent.com/ClashGate/ClashGate/main/install.sh | bash
```

## Commands

Run `clashgate` for the menu, or use a subcommand:

### Everyday

| Command | Description |
| --- | --- |
| `clashgate status` | Show status |
| `clashgate info` | Show node config |
| `clashgate log` | Show recent logs |
| `clashgate restart` | Check config, restart the core |

### Subscription and panel

| Command | Description |
| --- | --- |
| `clashgate sub` | Show the subscription link |
| `clashgate reset-sub` | New subscription link; old one stops at once |
| `clashgate reset-password` | Reset the panel password (random) |
| `clashgate cert <domain>` | Change the domain and get a new certificate; nodes and the subscription link are regenerated |

Certificate modes only.

### Update and maintenance

| Command | Description |
| --- | --- |
| `clashgate update` | Update core, scripts and panel |
| `clashgate lang zh\|en\|ru` | Switch the CLI language |
| `clashgate install` | Reinstall |
| `clashgate help` | List all subcommands |

### Uninstall

| Command | Description |
| --- | --- |
| `clashgate uninstall` | Uninstall |

## Layout

Everything is under `/etc/clashgate/`:

- `config.yaml`: the server config in use
- `certs/`: `fullchain.pem` and `privkey.pem`
- `client/`: client subscription snippets
- `panel/`: the admin panel

## Anonymous Telemetry

The panel server sends at most one anonymous heartbeat per day to privacy-first analytics service [TelemetryDeck](https://telemetrydeck.com) to measure active installs and version distribution:

- **Sent**: panel version, CPU architecture, Linux distro name, update channel, default language, and a monthly-rotating SHA-256 anonymous hash (cannot correlate the same install across months).
- **Never sent**: IPs, domains, node protocols/counts, traffic, credentials, cluster members, or any browser-side tracking (zero frontend beacons).
- **Opt out anytime**: toggle off in **Settings → Anonymous telemetry**, or set `CLASHGATE_NO_TELEMETRY=1` / `DO_NOT_TRACK=1`.

## Acknowledgements

- [Mihomo](https://github.com/MetaCubeX/mihomo) — proxy core
- [acme.sh](https://github.com/acmesh-official/acme.sh) — certificate issue and deploy
- [Zashboard](https://github.com/Zephyruso/zashboard) — runtime dashboard
- [Vue](https://github.com/vuejs/core) — panel UI
- [Tailwind CSS](https://github.com/tailwindlabs/tailwindcss) — styling
- [Lucide](https://github.com/lucide-icons/lucide) — icons

## License

For learning and research on networking and automation. Obey local law. [MIT License](LICENSE)
