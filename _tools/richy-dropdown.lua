-- A separate special workspace keeps Omarchy's default agent out of Richy.
local panel = "special:richy"

-- Match the Quake console's top-centered, half-height panel on each output.
local lastSide, lastBottom
local function fit(monitor)
  if not monitor or not monitor.scale or monitor.scale <= 0 then return end
  local width, height = monitor.width, monitor.height
  if monitor.transform % 2 == 1 then width, height = height, width end
  local r = monitor.reserved
  width = width / monitor.scale - r.left - r.right
  height = height / monitor.scale - r.top - r.bottom
  local tall = math.floor(height / 2)
  local side = math.max(0, math.floor(width / 2 - tall))
  local bottom = math.floor(height - tall)
  if side == lastSide and bottom == lastBottom then return end
  lastSide, lastBottom = side, bottom
  hl.workspace_rule({
    workspace = panel, no_border = true, gaps_in = 0,
    gaps_out = { top = 0, right = side, bottom = bottom, left = side },
  })
end

local function refit()
  local ws = hl.get_workspace(panel)
  fit(ws and ws.visible and ws.monitor or hl.get_active_monitor())
end
refit()
hl.on("monitor.layout_changed", refit)
hl.on("workspace.special_active", function(ws, monitor)
  if ws and ws.name == panel then fit(monitor) end
end)

hl.on("workspace.created", function(ws)
  if ws and ws.name == panel and ws.is_empty then
    hl.exec_cmd('xdg-terminal-exec --app-id=org.richy.Terminal.Dropdown --title=Richy -- "$HOME/.local/share/richy/checkout/_tools/terminal"',
      { workspace = panel .. " silent" })
  end
end)
