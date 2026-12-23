# Richy in Rex (optional)

Run the Richy agent, browse handoffs and receive attention notes in Rex. This
integration uses the same workspace and chat launcher as Richy Terminal.
It was tested with Rex Server 1.1.0-preview.3. Use a Rex client that supports
server-rendered blocks.

## Set up

On the machine running the Rex server, run:

```sh
./richy setup --presentation rex --rex-session Richy
rex config check
rex config reload
```

Setup adds `require("richy.presentation")` to your Rex config and installs the
module and block plugin alongside it. It keeps existing config lines and saves
changed files as `*.before-rex-*`. The install records this checkout and the
session label. Run it again if you move the checkout or change the label.
If you installed an earlier experimental version directly in `init.lua`,
back up that file and remove its old Richy section before running setup.

| Shortcut | Action |
|---|---|
| **Ctrl+Alt+R** | Show the Richy session; open its Agent tab if needed. |
| **Ctrl+Alt+O** | Open the latest handoff in a split beside the focused pane. |

Switching sessions requires the Rex client's **Remote control** setting for
this host. In a handoff, press **n** or **p** to browse records, **r** to return
to the latest, and **q** to close the pane. Scroll with the arrow keys.

`./richy attention question --message "Which database?"` (or `done`) shows
a floating note over the configured session's active tab. Press any key to
dismiss it and return focus to the previous pane. If Rex can't show the
note, Richy sends the normal Richy Terminal signal. For a single invocation,
set `RICHY_PRESENTATION=terminal` or set `RICHY_PRESENTATION=rex` and
`RICHY_REX_SESSION` to the desired session label.

To send attention to Richy Terminal again, run `./richy setup --presentation
terminal`. To remove the Rex actions and shortcuts as well, remove the
`require("richy.presentation")` line from your Rex config and run `rex config
reload`.

## Test

Run `python3 presentation/rex/test_rex.py` with `rex` on PATH. The test starts
a private Rex server, installs the plugin in a temporary home, and uses synthetic
handoffs to check rendering, navigation, attention delivery and focus restoration.
