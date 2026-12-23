-- Richy handoff and attention blocks, rendered by the Rex server.
--
-- Contract notes (Rex 1.1 preview):
--   init.lua: rex.plugin{ name = "richy", module = "richy.plugin" } loads this
--   file as a supervised subprocess. rex.action in the SERVER config registers
--   CLI actions; rex.action here does not. The server watches this file and
--   restarts the plugin on change (server.plugin_restart forces it).
--
--   rex.block_type{ name, title, description, create, draw, methods, key }:
--   the name is creator (>= 2 labels) + flavor. Declaring draw gives the
--   flavor ui = [terminal], which Rex Rune renders like any terminal block.
--   create(self) receives options; draw(self, frame) renders. key(self, ev)
--   receives { key = "r", text = "r" } for printable keys, { key = "down" }
--   for arrows. methods are callable as rex -s SESSION do <creator>.<method>
--   or rex block call -b BLOCK <method>. Any state change in create, draw,
--   methods or key auto-redraws the pane.
--
--   Rendering is a 1-based grid: frame:print(x, y, runs...) drops x = 0 and
--   y = 0 silently; frame:hints owns row 1, so content starts at y = 2.
--   frame:fill/list/text_view/hints/print/print_right/cut_top(n) (top-n
--   slice)/cut_bottom(n) (all but bottom n) are the other frame methods.
--   rex.tui exposes field, style and text_view constructors; a style is
--   callable: st("text") -> styled run; styles take bold, italic, underline,
--   strikethrough, fg and bg with color names such as bright_red.
--   rex.text.wrap(text, width) returns a table of lines; truncate keeps the
--   head.
--
--   rex.exec.start{ words... } runs a command only inside create, methods or
--   key callbacks; h:wait() yields (never inside pcall) and returns a table
--   with .ok and .stdout. rex.every timers are pure Lua: rex.call, rex.exec
--   and os.execute all refuse to run there. Refresh runs from a key or from
--   the block's refresh method.
--
--   rex.call(method, args) returns result, err - a failed call gives nil and
--   a message, it does not raise. Session-scoped methods need
--   rex.call("session.attach", { session_id = ... }) first, else 409 "stream
--   is not attached to session". rex.invoke(name, args) runs ACTIONS, not
--   API methods. The plugin env's rex.session table is empty; the
--   rex.session.* sugar (new_window, new_split, ...) exists in the config
--   and script envs. Self-close attaches and describes the block; a floating
--   note closes its whole layer, while a tiled pane detaches/closes the block
--   and closes the window only if it became empty. Creators thread session_id
--   through options.
--   rex api ls truncates: help.all lists every method (new_split/new_block/
--   new_layer only appear there).

local unpack_fn = table.unpack or unpack

-- ------------------------------------------------------------- styles --
local st_title = rex.tui.style { bold = true }
local st_head = rex.tui.style { fg = "bright_red", bold = true }
local st_dim = rex.tui.style { fg = "bright_black" }
local st_code = rex.tui.style { fg = "cyan" }
local st_bold = rex.tui.style { bold = true }
local st_ok = rex.tui.style { fg = "bright_green", bold = true }
local st_ask = rex.tui.style { fg = "bright_yellow", bold = true }

-- -------------------------------------------------------- md rendering --
local function each_wrap(line, width)
  local out = {}
  if line == "" then out[1] = "" return out end
  local ok, res = pcall(rex.text.wrap, line, width)
  if not ok or res == nil or res == "" then
    out[1] = line
  elseif type(res) == "table" then
    for _, l in ipairs(res) do out[#out + 1] = l end
  else
    for l in string.gmatch(res .. "\n", "(.-)\n") do out[#out + 1] = l end
  end
  return out
end

local function md_runs(line)
  local runs, pos = {}, 1
  while pos <= #line do
    local s = string.find(line, "**", pos, true)
    if not s then
      runs[#runs + 1] = string.sub(line, pos)
      break
    end
    if s > pos then runs[#runs + 1] = string.sub(line, pos, s - 1) end
    local e = string.find(line, "**", s + 2, true)
    if not e then
      runs[#runs + 1] = string.sub(line, s)
      break
    end
    runs[#runs + 1] = st_bold(string.sub(line, s + 2, e - 1))
    pos = e + 2
  end
  return runs
end

local function md_rows(body, width)
  local rows = {}
  local in_fence = false
  for line in string.gmatch(body .. "\n", "(.-)\n") do
    if string.match(line, "^```") then in_fence = not in_fence end
    local is_head = string.match(line, "^#+%s")
    local is_list = string.match(line, "^%s*[-*]%s") or string.match(line, "^%s*%d+[).]%s")
    local st
    if is_head then st = st_head
    elseif in_fence or string.match(line, "^```") then st = st_code
    elseif is_list then st = st_dim end
    if st then
      for _, wl in ipairs(each_wrap(line, width)) do
        rows[#rows + 1] = { st(wl) }
      end
    else
      for _, wl in ipairs(each_wrap(line, width)) do
        if wl == "" then rows[#rows + 1] = {}
        else rows[#rows + 1] = md_runs(wl) end
      end
    end
  end
  return rows
end

-- ---------------------------------------------------------- handoff data --
local function read_record(self, name, where)
  local f = io.open(self.options.records_dir .. "/" .. name, "r")
  if not f then
    self.state.err = "Cannot read " .. name
    self.state.body = nil
    self.state.rows = nil
    return false
  end
  local body = f:read("*a")
  f:close()
  self.state.record = name
  self.state.body = body
  self.state.rows = nil
  self.state.fetched = os.date("%H:%M:%S") .. " (" .. where .. ")"
  self.state.err = nil
  return true
end

local function read_newest(self, where)
  local records_dir = self.options and self.options.records_dir
  if type(records_dir) ~= "string" then
    self.state.err = "Reopen this pane using the Show Richy Handoff action."
    return false
  end
  local h = rex.exec.start { "ls", "-1", records_dir }
  local res = h:wait()
  local out = type(res) == "table" and type(res.stdout) == "string" and res.stdout
    or type(res) == "string" and res
  local records = {}
  if out then
    for line in string.gmatch(out, "[^\n]+") do
      if string.match(line, "^[^/]*%.md$") then records[#records + 1] = line end
    end
  end
  table.sort(records, function(a, b) return a > b end)
  self.state.records = records
  if #records == 0 then
    self.state.err = "No handoff records yet. Save one with ./richy checkpoint."
    self.state.body = nil
    self.state.rows = nil
    self.state.record_idx = nil
    return false
  end
  self.state.record_idx = 1
  return read_record(self, records[1], where)
end

local function goto_record(self, idx, where)
  local recs = self.state.records or {}
  idx = math.max(1, math.min(#recs, idx))
  if recs[idx] then
    self.state.record_idx = idx
    return read_record(self, recs[idx], where)
  end
  return false
end

-- Close a floating notification as one layer, or close a tiled pane without
-- touching siblings. The session id arrives through options from the creator
-- (bind or action); blocks do not know their own session otherwise.
local function close_floating_layer(sid, block)
  local layer_id = block and block.layer_id
  local window_id = block and block.window_id
  if type(layer_id) ~= "string" or type(window_id) ~= "string" then return false end
  local view = rex.call("session.view", { session_id = sid })
  if view == nil then return false end
  for _, window in ipairs(view.windows or {}) do
    if window.window_id == window_id then
      for _, layer in ipairs(window.layers or {}) do
        if layer.layer_id == layer_id and layer.kind == "floating" then
          local _, err = rex.call("session.close_layer", {
            session_id = sid,
            layer_id = layer_id,
          })
          return err == nil
        end
      end
    end
  end
  return false
end

local function close_self(self)
  local sid = self.options and self.options.session_id
  if type(sid) ~= "string" then return false end
  -- Session-scoped calls need the plugin's stream attached to the session.
  local _, aerr = rex.call("session.attach", { session_id = sid })
  if aerr ~= nil then return false end
  local d = rex.call("session.describe_block", { session_id = sid, block_id = self.id })
  if d and d.block and close_floating_layer(sid, d.block) then return true end
  local wid = d and d.block and d.block.window_id
  rex.call("session.detach_block", { session_id = sid, block_id = self.id })
  rex.call("block.close", { session_id = sid, block_id = self.id })
  if type(wid) == "string" then
    local v = rex.call("session.view", { session_id = sid })
    for _, w in ipairs((v and v.windows) or {}) do
      if w.window_id == wid then
        local n = 0
        for _, l in ipairs(w.layers or {}) do n = n + #(l.blocks or {}) end
        if n == 0 then
          rex.call("session.close_window", { session_id = sid, window_id = wid })
        end
        break
      end
    end
  end
  return true
end

-- --------------------------------------------------- block: status.handoff --
local function frame_size(frame)
  local s = tostring(frame)
  local w, h = string.match(s, "%((%d+)x(%d+)")
  return tonumber(w) or 80, tonumber(h) or 24
end

rex.block_type {
  name = "richy.status.handoff",
  title = "Richy Handoff",
  description = "The latest Richy handoff record, rendered by the Rex server.",
  create = function(self)
    read_newest(self, "create")
  end,
  methods = {
    refresh = function(self)
      return { ok = read_newest(self, "refresh") }
    end,
  },
  key = function(self, ev)
    if not ev or not ev.key then return end
    if ev.key == "q" then
      if not close_self(self) then
        self.state.err = "no session id in options - close with Ctrl+Shift+W"
        self.state.rows = nil
      end
      return
    end
    local rows_n = #(self.state.rows or {})
    local h = self.state.h or 24
    local page = math.max(1, h - 3)
    local scroll = self.state.scroll or 0
    local maxscroll = math.max(0, rows_n - page)
    if ev.key == "r" then
      read_newest(self, "key r")
    elseif ev.key == "n" then
      goto_record(self, (self.state.record_idx or 1) + 1, "record " .. ((self.state.record_idx or 1) + 1))
    elseif ev.key == "p" then
      goto_record(self, (self.state.record_idx or 1) - 1, "record " .. ((self.state.record_idx or 1) - 1))
    elseif ev.key == "down" or ev.key == "j" then
      self.state.scroll = math.min(maxscroll, scroll + 1)
    elseif ev.key == "up" or ev.key == "k" then
      self.state.scroll = math.max(0, scroll - 1)
    elseif ev.key == "page_down" then
      self.state.scroll = math.min(maxscroll, scroll + page)
    elseif ev.key == "page_up" then
      self.state.scroll = math.max(0, scroll - page)
    elseif ev.key == "g" or ev.key == "home" then
      self.state.scroll = 0
    elseif ev.key == "shift+g" or ev.key == "end" then
      self.state.scroll = maxscroll
    end
  end,
  draw = function(self, frame)
    local w, h = frame_size(frame)
    self.state.h = h
    if self.state.render_w ~= w or self.state.rows == nil then
      self.state.render_w = w
      self.state.rows = md_rows(self.state.body
        or ("Richy Handoff\n\n" .. (self.state.err or "waiting for the reader to land")), w)
      self.state.scroll = 0
    end
    frame:fill()
    -- 1-based grid: hints own row 1, title row 2, meta row 3, body rows 4..h.
    frame:hints {
      { key = "r", label = "latest" },
      { key = "n/p", label = "record" },
      { key = "↑↓ j/k g/G", label = "scroll" },
      { key = "q", label = "close" },
    }
    frame:print(1, 2, st_title("Richy Handoff"))
    local meta = "record " .. tostring(self.state.record_idx or 1)
      .. "/" .. tostring(#(self.state.records or {}))
      .. "  line " .. tostring((self.state.scroll or 0) + 1)
      .. "/" .. tostring(#self.state.rows)
      .. "  fetched " .. (self.state.fetched or "-")
    frame:print(1, 3, st_dim(rex.text.truncate(meta, w)))
    local scroll = self.state.scroll or 0
    local rows = self.state.rows
    for i = 1, (h - 3) do
      local row = rows[scroll + i]
      if row and #row > 0 then
        frame:print(1, i + 3, unpack_fn(row))
      end
    end
  end,
}

-- ------------------------------------------------- block: attention.note --
-- The attention action opens this block as a floating layer.
rex.block_type {
  name = "richy.attention.note",
  title = "Richy Attention",
  description = "A question or done signal from an agent, rendered by the Rex server.",
  create = function(self)
    self.state.kind = (self.options and self.options.kind) or "done"
    self.state.message = (self.options and self.options.message) or ""
    self.state.at = os.date("%H:%M:%S")
  end,
  key = function(self, ev)
    if not ev or not ev.key then return end
    -- Any key closes the note outright; visual dismiss only if the creator
    -- did not thread a session id through options.
    if not close_self(self) then
      self.state.dismissed = true
    end
  end,
  draw = function(self, frame)
    local w, h = frame_size(frame)
    frame:fill()
    frame:hints { { key = "any key", label = "dismiss" } }
    local done = self.state.kind ~= "question"
    if self.state.dismissed then
      frame:print(1, 2, st_dim("dismissed " .. os.date("%H:%M:%S")))
    else
      frame:print(1, 2, done and st_ok("✓  DONE") or st_ask("?  QUESTION"))
      frame:print(1, 3, st_dim("raised " .. (self.state.at or "?")))
    end
    local rows = md_rows(self.state.message or "", w)
    for i = 1, math.max(0, h - 3) do
      local row = rows[i]
      if row and #row > 0 then
        frame:print(1, i + 3, unpack_fn(row))
      end
    end
  end,
}
