-- Only the login window opens quietly. Clicking it still gives it focus.
o.window("^org[.]richy[.]Terminal[.]Startup$", {
  workspace = "1 silent",
  float = true,
  border_size = 0,
  no_initial_focus = true,
  focus_on_activate = false,
})

-- Apply full width after Omarchy places the window on its floating workspace.
hl.on("window.open", function(window)
  if window.class == "org.richy.Terminal.Startup" then
    hl.dispatch(hl.dsp.window.fullscreen({ window = window, mode = "maximized", action = "set" }))
  end
end)
o.exec_on_start("systemctl --user start richy-terminal.service")
