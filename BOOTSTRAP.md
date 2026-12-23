# Pinned bootstrap

`bootstrap.sh` installs one exact Git commit into a new directory, refuses to
replace existing paths, and verifies `HEAD` against the full commit ID before
running interactive first-time setup. It installs the checkout as your user.
If Git or Python is missing, it offers the Omarchy package command (which
may ask for administrator authentication) or prints manual package steps.
The optional tmux install comes after core setup.

The remote URL and release checksum are intentionally unset until the
distribution target is chosen. Do not pipe an unpinned URL into a shell. At
release time, publish the bootstrap SHA-256 through a trusted release channel,
then use this one-line template:

```bash
tmp=$(mktemp -d) &&
trap 'rm -rf -- "$tmp"' EXIT &&
curl --disable --proto '=https' --proto-redir '=https' -fSL -o "$tmp/bootstrap.sh" "$BOOTSTRAP_URL" &&
printf '%s  %s\n' "$BOOTSTRAP_SHA256" "$tmp/bootstrap.sh" | sha256sum -c - &&
bash "$tmp/bootstrap.sh" --repo "$REPOSITORY_URL" --commit "$FULL_COMMIT"
```

The script itself must come from an immutable, reviewed release. Its Git source
commit is checked again after cloning. The checkout starts at the pinned
commit with a detached `HEAD`. If core setup is declined or fails, the verified
checkout stays in place so you can retry with `./richy setup`.

For unattended cloning, pass `--yes --no-setup` and run `./richy setup` later
in a terminal. `--yes` opts into the bootstrap package and destination
actions; it does not skip first-run provider choices or the optional tmux
prompt. `--dest` defaults to
`~/Projects/Richy-Omarchy`.

Until the release values exist, use the manual Git installation steps in
[README.md](README.md#first-time-setup).
