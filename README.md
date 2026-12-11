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
export BOOTSTRAP_URL=https://raw.githubusercontent.com/patrickcarmichael/vm-bootstrap/v2/bootstrap.sh
curl -fsSL "$BOOTSTRAP_URL" -o bootstrap.sh
bash bootstrap.sh
```

Newer versions use `BOOTSTRAP_URL` to fetch `opc` at the same ref when running
without a checkout. Keep it set on pinned reruns, too.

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

On an exe.dev VM attached to the fleet's `onepassword` integration, bootstrap
reads its secrets from the **Agent** vault with `opc`. The integration injects the
Connect bearer token at the network edge; the token is never stored on the VM.
Each bootstrap secret is an API Credential item with the secret in the field
`credential`; a missing item is skipped with a line in `~/bootstrap-todo.md`:

| Item | Used for |
|---|---|
| Tailscale fleet auth key | `tailscale up --auth-key=file:… --hostname exe-<host> --ssh` (key passed as a 0600 file, never in argv) |
| GitHub fleet token | `gh auth login --with-token` + `gh auth setup-git` for github.com |
| Moshi pairing token | `moshi-hook pair` |

#### Using `opc`

Bootstrap installs the standalone Python 3 helper to `~/.local/bin/opc`. It
uses `OP_CONNECT_URL` (default `https://onepassword.int.exe.xyz`) and
`OP_CONNECT_VAULT` (default `Agent`). Use the integration URL, not a local
Connect port, and don't supply a Connect token on the VM.

| Command | Behavior |
|---|---|
| `opc read ITEM [FIELD]` | Writes the value to stdout. Defaults to `credential` and falls back to a password or concealed field if the requested field isn't found. |
| `opc create ITEM --category password\|api_credential [--field NAME] [--generate LENGTH \| --value-stdin]` | Creates an item and refuses titles already visible to Connect. Use `--generate` (1–64) for server-side generation or `--value-stdin` for an existing value; omit both to leave the field empty. The default field is `password` or `credential`, respectively. |
| `opc upsert ITEM --field NAME --value-stdin` | Sets the named field, adding it if absent, or creates an API Credential item if there is no matching item. |
| `opc check` | Reports `read`, `read-write`, or `unreachable`. It tests write access by creating and deleting only its own `opc-write-check-<host>-<timestamp>` item. There is no delete subcommand. |

For example, create a server-generated password or pipe an already-generated
value directly from its producer (replace `your-secret-generator`):

```bash
opc create "backup password fleet" --category password --generate 64
your-secret-generator | opc upsert "my-vm backup credential" --field credential --value-stdin
```

Exit codes: `0` success, `1` not found, `2` conflict or invalid arguments,
`3` permission denied, `4` unreachable or other Connect failure. Coordinate
writes to shared titles: Connect does not enforce title uniqueness across
concurrent callers. Only `opc read` prints secret values; send its
output straight to the consumer, not to the terminal or an agent transcript.
Bootstrap runs `opc check`: `read` keeps reads working and adds a todo to
upgrade the integration token; `unreachable` adds a connectivity todo.
Individual bootstrap steps that cannot read a required secret skip that setup
and leave their existing manual todos.

Agent guidance is installed to `~/.config/opc/AGENTS-SNIPPET.md`; bootstrap
does not modify `~/AGENTS.md`. Agents may save secrets they generate with
`opc create` or `opc upsert`. Name shared items `<name> fleet` and VM-specific
items `<vm> <name>`. Never echo values into chat or logs, write them to files
other than mode-0600 env files, or delete items.

#### One-time upgrade: allow writes to the Agent vault

This changes access for **every VM attached** to the `onepassword` integration.
An attached VM can use whatever access the token grants, even though it can't
read the token itself. Keep the token scoped to **Agent** and do not broaden the
integration's attachments.

1. From a trusted admin workstation signed in to 1Password CLI, identify the
   existing Connect server (for example, with `op connect server list`).
   Confirm the server already has read and write access to **Agent**. A new
   token inherits the server's permissions for the selected vault when no
   `,r` or `,w` suffix is specified; rotating the token won't broaden the
   server's own access. If the server itself lacks write access, have the
   vault administrator review that grant before proceeding.
2. In Bash on that workstation, replace `CONNECT_SERVER` below with the
   existing server's ID or name. Create a replacement token and pass it on
   stdin to the existing integration, without displaying it or putting it on
   a VM:

   ```bash
   (
     set +x
     token="$(op connect token create 'exe.dev Agent read-write' \
       --server 'CONNECT_SERVER' --vault Agent)" &&
       [ -n "$token" ] &&
       printf '%s\n' "$token" | ssh exe.dev integrations edit onepassword --bearer=-
   )
   ```

3. From an attached VM, run `opc check` using the integration URL and verify
   that it reports `read-write`. Once verified, retire the old token if
   nothing else uses it.

See the [1Password Connect CLI reference](https://www.1password.dev/cli/reference/management-commands/connect#connect-token-create)
and the [exe.dev integration rotation guide](https://exe.dev/deploy/agent-secrets#grant-limit-and-revoke).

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
| `OP_CONNECT_URL` | `https://onepassword.int.exe.xyz` | 1Password Connect integration URL |
| `OP_CONNECT_VAULT` | `Agent` | default vault for `opc` |

## Pinned tool versions

After a clean run, the script copies `~/.config/mise/config.toml` to `~/mise.config.toml.pinned`.
Commit it as `config/mise.config.toml` so the next VM gets identical versions.

## Layout

```
bootstrap.sh                 the bootstrap entry point (curl-able)
opc                          standalone 1Password Connect helper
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
