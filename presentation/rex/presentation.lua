-- Setup supplies root and session_label before this module is loaded.
rex.plugin {
  name = "richy",
  module = "richy.plugin",
}

-- The Richy agent's home in Rex: a named session ("Richy") whose "Agent" tab
-- is a Rex terminal running the Richy harness directly.
-- ctrl+alt+r selects this session in the client, creating it if needed.
local AGENT = {
  session = session_label,
  window = "Agent",
  block = "agent",
  root = root,
  command = { "./_tools/agent" },
}

local function agent_layout()
  return rex.layout.block {
    flavor = "com.superlogical.terminal.shell",
    label = AGENT.block,
    options = {
      command = AGENT.command,
      cwd = AGENT.root,
      shell = "none",
      exit = { on_completion = false },
      -- Launched for the Rex presentation: `./richy attention` pushes here too.
      env = {
        RICHY_PRESENTATION = "rex",
        RICHY_REX_SESSION = AGENT.session,
      },
    },
  }
end

local function agent_window_in(sid)
  local view, err = rex.call("session.view", { session_id = sid })
  if view == nil then return nil, nil, err end
  for _, w in ipairs(view.windows or {}) do
    for _, layer in ipairs(w.layers or {}) do
      for _, b in ipairs(layer.blocks or {}) do
        if b.label == AGENT.block then return w.window_id, b.block_id end
      end
    end
  end
  return nil
end

local function ensure_agent_session()
  local list, lerr = rex.call("session.list")
  if list == nil then return nil, lerr end
  for _, s in ipairs(list.sessions or {}) do
    if s.label == AGENT.session then
      local wid, bid = agent_window_in(s.session_id)
      if wid then return { session_id = s.session_id, window_id = wid, block_id = bid } end
      -- session exists but its agent terminal is gone: reopen it in a tab
      local w, werr = rex.call("session.new_window", {
        session_id = s.session_id,
        window_label = AGENT.window,
        layout = agent_layout(),
      })
      if w == nil then return nil, werr end
      return { session_id = s.session_id, window_id = w.window_id,
               block_id = w.block_ids and w.block_ids[1] }
    end
  end
  local created, cerr = rex.call("session.create", {
    label = AGENT.session,
    initial_windows = { { window_label = AGENT.window, layout = agent_layout() } },
  })
  if created == nil then return nil, cerr end
  local w = created.initial_windows and created.initial_windows[1] or {}
  return { session_id = created.session_id, window_id = w.window_id,
           block_id = w.block_ids and w.block_ids[1] }
end

rex.action {
  name = "richy_agent_open",
  title = "Open Richy Agent",
  description = "Shows the Richy agent session in Rex, opening its agent terminal if needed.",
  args = { select_client = "boolean?" },
  run = function(ctx, args)
    local res, err = ensure_agent_session()
    if res == nil then error(err or "cannot open the Richy session", 0) end
    if ctx and ctx.client_id and (not args or args.select_client ~= false) then
      rex.client.queue("session.select", {
        session_id = res.session_id,
        window_id = res.window_id,
      })
    end
    return res
  end,
}

rex.bind("ctrl+alt+r", "richy_agent_open")

local function handoff_layout(sid)
  return rex.layout.block {
    flavor = "richy.status.handoff",
    options = { session_id = sid, records_dir = root .. "/03_handoff/records" },
  }
end

rex.bind("ctrl+alt+o", function(ctx)
  local sid = ctx and ctx.session_id
  if type(sid) ~= "string" then return end
  local anchor = ctx and ctx.block_id
  if type(anchor) == "string" then
    -- Split the focused block in place: no context switch, no new tab.
    -- Attach first: session-scoped calls 409 on an unattached stream.
    rex.call("session.attach", { session_id = sid })
    local _, serr = rex.session.new_split {
      session_id = sid,
      anchor_id = anchor,
      layout = handoff_layout(sid),
      direction = "horizontal",
      side = "after",
      ratio = 0.38,
      focus = true,
    }
    if serr == nil then return end
    error(serr, 0)
  end
  rex.session.new_window {
    session_id = sid,
    layout = handoff_layout(sid),
  }
end)

-- Open the latest Richy handoff in a new window, from any chat or shell:
--   rex do richy_handoff_show
rex.action {
  name = "richy_handoff_show",
  title = "Show Richy Handoff",
  description = "Opens the latest Richy handoff record, rendered server-side by the richy plugin.",
  run = function(ctx)
    local sid = ctx and ctx.session_id
    local w, err = rex.session.new_window {
      layout = handoff_layout(sid),
    }
    if err ~= nil then error(err, 0) end
    return { window_id = w.window_id }
  end,
}

-- Rex-native attention signal: a done or question block floating over the
-- active window, so a small notice does not create another tab.
--   rex -s SESSION do richy_attention kind=done message="deploy finished"
local function attention_session_id(ctx, args)
  if ctx and type(ctx.session_id) == "string" then return ctx.session_id end
  local label = args and args.session_label
  if type(label) ~= "string" or label == "" then return nil, "missing session context" end
  local result, err = rex.call("session.list")
  if result == nil then return nil, err end
  for _, session in ipairs(result.sessions or {}) do
    if session.label == label or session.session_id == label then return session.session_id end
  end
  return nil, "session not found: " .. label
end

rex.action {
  name = "richy_attention",
  title = "Richy Attention",
  description = "Shows a done or question signal as a focused floating note.",
  args = { kind = "string?", message = "string?", session_label = "string?" },
  run = function(ctx, args)
    args = args or {}
    local sid, sid_err = attention_session_id(ctx, args)
    if sid == nil then error(sid_err or "Richy attention needs a session context", 0) end
    local layer, err = rex.session.new_layer {
      session_id = sid,
      bounds = { 0.15, 0.22, 0.70, 0.42 },
      layout = rex.layout.block {
        flavor = "richy.attention.note",
        options = {
          kind = args.kind or "done",
          message = args.message or "",
          session_id = sid,
        },
      },
      focus = true,
    }
    if err ~= nil then error(err, 0) end
    return { layer_id = layer.layer_id, block_id = layer.block_ids and layer.block_ids[1] }
  end,
}
