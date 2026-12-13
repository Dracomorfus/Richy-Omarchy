-- Keep the Windows desktop full size and open Linux windows as corner tiles
-- on whichever numbered workspace currently holds the VM.
hl.window_rule({
  name = "richyvm-desktop-workspace",
  match = { class = "^xfreerdp$", title = "^Windows VM - Omarchy$" },
  tile = true,
  workspace = "5",
})

local popup_workspaces = {}
local previous_fullscreen = {}
local pending = false

local function is_guest(window)
  return window.class == "xfreerdp" and window.title == "Windows VM - Omarchy"
end

local function popup_rule(id, enabled)
  local name = "richyvm-corner-tiles-" .. id
  if not enabled then
    hl.window_rule({ name = name, enabled = false })
    return
  end

  hl.window_rule({
    name = name,
    enabled = true,
    match = { workspace = tostring(id), class = "negative:^xfreerdp$" },
    float = true,
    suppress_event = "fullscreen fullscreenoutput maximize",
    size = "min(480,monitor_w*0.36) min(320,monitor_h*0.44)",
    move = "(monitor_w-window_w-16) 24",
  })
end

local function update()
  pending = false
  local guests, tiled, active, desired = {}, {}, {}, {}
  for _, window in ipairs(hl.get_windows()) do
    local id = window.workspace and window.workspace.id
    if id and id > 0 and window.mapped and not window.hidden then
      if is_guest(window) then
        guests[#guests + 1] = window
        active[id] = true
      elseif not window.floating then
        tiled[id] = true
      end
    end
  end

  for id in pairs(active) do
    if not popup_workspaces[id] then popup_rule(id, true) end
  end
  for id in pairs(popup_workspaces) do
    if not active[id] then popup_rule(id, false) end
  end
  popup_workspaces = active

  for _, guest in ipairs(guests) do
    -- Also normalize an already-open or late-titled viewer once on discovery.
    if previous_fullscreen[guest.address] == nil and guest.floating then
      hl.dispatch(hl.dsp.window.float({ window = guest, action = "off" }))
    end
    local full = not tiled[guest.workspace.id]
    desired[guest.address] = full
    -- XWayland may reuse the same address after a remap and clear fullscreen.
    if (full and (previous_fullscreen[guest.address] ~= true or guest.fullscreen ~= 2))
      or (not full and previous_fullscreen[guest.address]) then
      -- Leave the FreeRDP client's own fullscreen toolbar off.
      hl.dispatch(hl.dsp.window.fullscreen_state({
        window = guest, internal = full and 2 or 0, client = 0, action = "set",
      }))
    end
  end
  previous_fullscreen = desired
end

-- Let window moves and closes finish before reading the workspace membership.
local function schedule()
  if pending then return end
  pending = true
  hl.timer(update, { timeout = 15, type = "oneshot" })
end

hl.on("window.open", schedule)
hl.on("window.close", schedule)
hl.on("window.destroy", schedule)
hl.on("window.move_to_workspace", schedule)
hl.on("window.title", schedule)
hl.on("window.fullscreen", schedule)
hl.on("config.reloaded", schedule)
schedule()
