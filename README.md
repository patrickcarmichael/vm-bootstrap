# vm-bootstrap

One-shot, idempotent bootstrap for fresh VPS / VM deploys. Debian/Ubuntu first; Fedora/Arch best-effort.

## First boot (as root)

```bash
curl -fsSL https://raw.githubusercontent.com/patrickcarmichael/vm-bootstrap/main/bootstrap.sh -o bootstrap.sh
TS_AUTHKEY=tskey-auth-… CF_TUNNEL_TOKEN=… HOSTNAME_NEW=my-vm bash bootstrap.sh
```

Creates user `patrick` (NOPASSWD sudo, SSH keys from `github.com/patrickcarmichael.keys`), then re-runs itself as that user.

Pin to a known-good release instead of `main` for anything automated:

```bash
curl -fsSL https://raw.githubusercontent.com/patrickcarmichael/vm-bootstrap/v2/bootstrap.sh
```

### Moshi pairing

The pairing token lives in 1Password, never in this repo. From your Mac, `bootstrap-remote.sh`
reads it with `op` and runs bootstrap on the new host, passing the token over ssh stdin:

```bash
./bootstrap-remote.sh root@host HOSTNAME_NEW=my-vm TS_AUTHKEY=…
```

It reads `op://exe-fleet/Moshi pairing token/credential` (override with `MOSHI_TOKEN_REF`). Without
`op` or the item, bootstrap still runs and leaves moshi-hook unpaired with a todo. Running
`bootstrap.sh` directly still works with `MOSHI_TOKEN=… bash bootstrap.sh`. Re-runs skip pairing
when `moshi-hook status` already shows the host paired.

### On exe.dev: secrets from 1Password Connect

On an exe.dev VM attached to the fleet's `onepassword` integration, bootstrap reads
its secrets from the **Agent** vault itself, so nothing depends on a laptop being
online. Each is an API Credential item with the secret in the field `credential`;
a missing item is skipped with a line in `~/bootstrap-todo.md`:

| Item | Used for |
|---|---|
| Tailscale fleet auth key | `tailscale up --auth-key=file:… --hostname exe-<host> --ssh` (key passed as a 0600 file, never in argv) |
| GitHub fleet token | `gh auth login --with-token` + `gh auth setup-git` for github.com |
| Moshi pairing token | `moshi-hook pair` |

## Re-run later (as patrick)

```bash
bash ~/bootstrap.sh
```

Safe to repeat -- every step is guarded.

## What it does

| Area | Details |
|---|---|
| System | user + sudo, GitHub SSH keys, sshd keys-only (port 22 stays public), unattended upgrades, hostname/timezone, swapfile, ufw (22/tcp, mosh UDP, tailscale0) |
| Base | curl git build-essential tmux mosh zsh unzip jq htop vim … |
| mise | herdr atuin gh zoxide fzf ripgrep fd bat eza starship lazygit delta yq uv node@lts micro |
| Agents | Claude Code (native installer), `@openai/codex` via mise (`WITH_AGENTS=1`) |
| Net | Tailscale (`TS_AUTHKEY` → `tailscale up --ssh`; on exe.dev the key comes from 1Password and the node is named `exe-<host>`), cloudflared (`CF_TUNNEL_TOKEN` → systemd service), optional wrangler |
| Remote | [rex server](https://www.superlogical.com/rex/docs/linux/installation) (`rex server install`, starts at boot; `WITH_REX=0` skips); `gh` logged in to github.com from a token + `gh auth setup-git` (`WITH_GH_LOGIN=0` skips) |
| Shell | mise/atuin/zoxide/starship wired into `.bashrc` + `.zshrc`, `chsh` → zsh, git + delta config, `micro` as `$EDITOR` |
| Mobile | tmux tuned for Moshi/Blink: `C-a` prefix, mouse, Alt-arrow panes, Alt-number windows, auto-attach session `main` on ssh/mosh (`NO_TMUX=1` to skip), tpm + resurrect/continuum; `moshi-hook` (installed, agent hooks written, its own lingering user service; `MOSHI_TOKEN` pairs it once, `WITH_MOSHI=0` skips) |
| Keys | `ssh-import-id gh:<user>` for authorized_keys; generates the host's own `~/.ssh/id_ed25519` (never shared between hosts; `WITH_SSH_GITHUB=1` adds it to GitHub) |
| Todo | writes `~/bootstrap-todo.md` with the remaining manual steps (logins, pairing, key upload) + a tmux cheat sheet |
| Log | `~/bootstrap-<timestamp>.log` |

## Env toggles

| Var | Default | |
|---|---|---|
| `BOOTSTRAP_USER` | `patrick` | user to create / run as |
| `GITHUB_USER` | `patrickcarmichael` | source of `authorized_keys` |
| `WITH_TAILSCALE` / `WITH_CLOUDFLARED` / `WITH_HERDR` / `WITH_AGENTS` / `WITH_ZSH` / `WITH_UFW` / `WITH_SWAP` | `1` | |
| `WITH_DOCKER` / `WITH_WRANGLER` | `0` | |
| `SWAP_GB` | `2` | skipped if swap already exists |
| `HOSTNAME_NEW` | -- | `hostnamectl set-hostname` |
| `TZ_NEW` | `America/New_York` | |
| `GIT_NAME` / `GIT_EMAIL` | -- | or `gh auth setup-git` later |
| `DOTFILES_REPO` | -- | e.g. `github.com/you/dotfiles`, runs its `install.sh` |
| `TS_AUTHKEY` | -- | non-interactive tailnet join (exe.dev: read from 1Password item `TS_AUTHKEY_ITEM`, default "Tailscale fleet auth key") |
| `TS_HOSTNAME` | exe.dev: `exe-<host>` | tailnet node name |
| `WITH_REX` / `WITH_GH_LOGIN` | `1` | rex server; gh login to github.com |
| `GH_LOGIN_TOKEN` | -- | token for `gh auth login --with-token` (exe.dev: read from `GH_TOKEN_ITEM`, default "GitHub fleet token") |
| `WITH_SSH_GITHUB` | `0` | add the host's SSH key to GitHub (token needs `admin:public_key`) |
| `CF_TUNNEL_TOKEN` | -- | Zero Trust → Tunnels → token |

## Pinned tool versions

After a clean run, the script copies `~/.config/mise/config.toml` to `~/mise.config.toml.pinned`.
Commit it as `config/mise.config.toml` so the next VM gets identical versions.

## Layout

```
bootstrap.sh                 the script (single file, curl-able)
config/mise.config.toml      pinned mise versions (optional)
.github/workflows/ci.yml     shellcheck + smoke run in Ubuntu/Debian containers
```

## After the first run

See `~/bootstrap-todo.md` on the box — it lists exactly what's still manual. Typically:

```
exec $SHELL -l
gh auth login && gh auth setup-git
atuin register        # or atuin login
claude                # Claude Code login
codex                 # Codex login
sudo tailscale up --ssh         # if TS_AUTHKEY wasn't set
cloudflared tunnel login        # if CF_TUNNEL_TOKEN wasn't set
```

Tighten `PermitRootLogin` to `no` in `/etc/ssh/sshd_config.d/10-bootstrap.conf` once Tailscale SSH is confirmed working.
