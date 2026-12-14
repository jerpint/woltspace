-- Refuse direct runs before loading the plugin or writing any fixture files.
local sandbox = vim.env.WOLTS_TEST_ROOT
local stat = sandbox and vim.uv.fs_lstat(sandbox)
assert(stat and stat.type == 'directory' and stat.mode % 512 == 448
  and vim.fs.basename(sandbox):match('^wolts%-nvim%-')
  and vim.uv.fs_realpath(vim.env.HOME) == sandbox .. '/home'
  and vim.uv.fs_realpath(vim.env.WOLTSPACE_WOLTS_DIR) == sandbox .. '/wolts',
  'private test root required; run pytest nvim/test_plugin.py')
assert(not vim.env.WOLTSPACE_LODGE_KEY and not vim.env.WOLTSPACE_WOLT_SESSION and not vim.env.WOLT_SESSION)
local url = assert(vim.env.WOLTS_TEST_URL, 'run pytest nvim/test_plugin.py')
local root = vim.fn.fnamemodify(debug.getinfo(1, 'S').source:sub(2), ':p:h')
vim.opt.runtimepath:append(root)
local M, notices, commands = require('wolts'), {}, {}
local keydir = vim.env.WOLTSPACE_WOLTS_DIR .. '/.space/run/lodge'
vim.fn.mkdir(keydir, 'p')
vim.fn.writefile({ 'owner-dummy' }, keydir .. '/owner.key')
vim.fn.writefile({ 'wolt-dummy' }, keydir .. '/wolt.key')
vim.env.WOLTSPACE_WOLT_SESSION, vim.env.WOLT_SESSION = '', ''
assert(M.local_key() == 'owner-dummy')
vim.env.WOLT_SESSION = 'test'; assert(M.local_key() == 'wolt-dummy')
vim.env.WOLTSPACE_LODGE_KEY = 'override'; assert(M.local_key() == 'override')
vim.env.WOLTSPACE_LODGE_KEY, vim.env.WOLT_SESSION = nil, nil
vim.notify = function(msg) table.insert(notices, msg) end
local system, jobstart = vim.system, vim.fn.jobstart
local hold, held -- hold = true: keep the next curl result in held() until the test calls it
vim.system = function(cmd, opts, cb)
  assert(not table.concat(cmd, ' '):find('dummy-secret', 1, true))
  if hold and not cmd[#cmd]:find('/api/teams/directory', 1, true) then
    hold = false
    return system(cmd, opts, function(r) held = function() cb(r) end end)
  end
  return system(cmd, opts, cb)
end
vim.fn.jobstart = function(cmd, opts)
  table.insert(commands, cmd)
  return jobstart({ '/bin/cat' }, opts) -- real terminal, no real tmux or model
end
local function wait(pred) assert(vim.wait(5000, pred, 10), vim.inspect(notices)) end
local target = 'live'
vim.ui.select = function(items, opts, cb)
  if opts.prompt == 'wolt' then return cb(items[1]) end
  for _, item in ipairs(items) do if item.name == target or (target == 'fresh' and item.new) then return cb(item) end end
  error('missing picker target')
end
local function setup(path, relative, keys)
  M.setup { keys = keys == true, lodges = { { name = 'home', url = url .. path, key = function() return 'dummy-secret' end, relative_paths = relative } } }
end
local function pick(path, relative)
  setup(path, relative)
  M.pick()
  wait(function() return vim.b.wolt_session == 'home/' .. target end)
end
-- switch with nothing open: straight to the wolt picker
local pick_real, picked = M.pick, 0
M.pick = function() picked = picked + 1 end
setup ''
M.switch()
wait(function() return picked == 1 end)
M.pick = pick_real
-- the switch picker's lines; choose = index to pick, cmd = go through :Wolts switch
local function switch_list(choose, cmd)
  local select, shown = vim.ui.select, nil
  vim.ui.select = function(items, opts, cb)
    shown = vim.tbl_map(opts.format_item, items)
    cb(choose and items[choose] or nil)
  end
  if cmd then vim.cmd 'Wolts switch' else M.switch() end
  vim.ui.select = select
  assert(shown, 'switch returned before opening the picker')
  return shown
end
local function wolt_wins()
  local wins = {}
  for _, w in ipairs(vim.api.nvim_tabpage_list_wins(0)) do
    if vim.b[vim.api.nvim_win_get_buf(w)].wolt_session then table.insert(wins, w) end
  end
  return wins
end
local function line(slug, current) return 'home    alpha  ' .. slug .. (current and '  (current)' or '') end
local home = vim.env.HOME
vim.fn.mkdir(home .. '/project/.git', 'p')
vim.fn.writefile({ 'one', 'two' }, home .. '/project/sample.lua')
vim.fn.writefile({ 'location' }, home .. '/.curlrc') -- must not override redirect refusal
pick('')
assert(commands[1][1] == 'env' and commands[1][#commands[1]] == 'live')
M.toggle(); M.toggle()
M.zoom(); assert(#vim.api.nvim_list_tabpages() == 2); M.zoom()
local function ask(expected)
  vim.cmd.edit(home .. '/project/sample.lua')
  M.ask(1, 2)
  assert(vim.api.nvim_buf_get_lines(0, 0, 1, false)[1] == expected)
  vim.api.nvim_buf_set_lines(0, 0, -1, false, { expected, '', 'quotes " and \\ and é' })
  vim.fn.maparg('<C-s>', 'n', false, true).callback()
end
ask('@~/project/sample.lua#L1-2')
wait(function() return notices[#notices] == 'sent to alpha' end)
target = 'rest'
pick ''
assert(commands[#commands][#commands[#commands]] == 'rest')
-- open sessions, last used first, current marked, then the wolt picker
local list = { line('fresh', true), line 'rest', line 'live', '+ pick another wolt...' }
-- Stub the process boundary, leaving the real api() and its curl config in use.
do
  local original_system, now = vim.system, vim.uv.now
  local elapsed = 0
  vim.uv.now = function() return now() + elapsed end
  local text = 'send this team question'
  local team = { team_id = 7, name = 'alpha\n100%\27[31m', members = { { wolt = 'wolt-a' }, { wolt = 'wolt-b' } } }
  local directory = { teams = { team, { team_id = 8, name = 'beta', members = { { wolt = 'wolt-a' } } } } }
  local status, response, directory_status =
    200, { queued = 1, members = {
      { wolt = 'wolt-a', queued = true },
      { wolt = 'wolt-b', queued = false, reason = 'pending' },
    } }, 200
  local posts, gets, reply_directory = {}, 0, nil
  vim.system = function(cmd, opts, cb)
    local path = cmd[#cmd]
    if not path:find('/api/teams/', 1, true) then return original_system(cmd, opts, cb) end
    assert(cmd[1] == 'curl' and cmd[2] == '-q')
    assert(vim.tbl_contains(cmd, '--config') and not vim.tbl_contains(cmd, '-L'))
    assert(not table.concat(cmd, ' '):find(text, 1, true))
    assert(opts.stdin:find('dummy-secret', 1, true))
    local code, payload
    if path:sub(-10) == '/directory' then
      assert(vim.tbl_contains(cmd, 'GET'))
      gets = gets + 1
      reply_directory = function()
        local value = directory_status == 200 and directory or { error = 'unsupported' }
        cb { code = 0, stdout = vim.json.encode(value) .. '\n' .. directory_status }
      end
      return
    else
      assert(path:sub(-8) == '/message' and vim.tbl_contains(cmd, 'POST'))
      local body = vim.json.decode(vim.json.decode(assert(opts.stdin:match 'data%-binary = (.-)\n')))
      assert(body.team_id == 7 and body.text == text)
      assert(#body.submission_id == 32 and body.submission_id:match '^[0-9a-f]+$')
      for _, previous in ipairs(posts) do
        assert(body.submission_id ~= previous)
      end
      table.insert(posts, body.submission_id)
      code, payload = status, response
    end
    cb { code = 0, stdout = vim.json.encode(payload) .. '\n' .. code, stderr = 'private stderr' }
  end
  target = 'fresh'
  pick ''
  assert(commands[#commands][#commands[#commands]] == 'fresh')
  wait(function() return reply_directory ~= nil end) -- becoming current prefetched teams
  local original_buf, original_wins = vim.api.nvim_get_current_buf(), wolt_wins()
  local count = #notices
  assert(vim.deep_equal(switch_list(nil, true), list))
  wait(function() return reply_directory ~= nil end)
  assert(vim.deep_equal(switch_list(), list) and gets == 1) -- hung request stays in flight
  local function resolve_directory()
    local processed = false
    reply_directory()
    reply_directory = nil
    vim.schedule(function() processed = true end)
    wait(function() return processed end)
  end
  resolve_directory()
  local shown = switch_list(4)
  assert(shown[1] == list[1] and shown[3] == list[3])
  assert(shown[4] == 'team  alpha 100% [31m  (2 members: wolt-a, wolt-b)')
  assert(shown[5] == 'team  beta  (1 member: wolt-a)')
  local function submit()
    vim.api.nvim_buf_set_lines(0, 0, -1, false, { text })
    local before = #posts
    vim.fn.maparg('<C-s>', 'n', false, true).callback()
    assert(#posts == before + 1)
    wait(function() return vim.api.nvim_get_current_buf() == original_buf end)
    assert(vim.deep_equal(wolt_wins(), original_wins))
  end
  assert(vim.inspect(vim.api.nvim_win_get_config(0).title):find('alpha 100%', 1, true))
  submit()
  wait(function() return notices[#notices] == 'sent to 1 of 2; wolt-b: pending' end)
  local expected = {
    { 409, 'too_many_members', 'HTTP 409: too_many_members (limit 8)' },
    { 409, 'none_queued', 'HTTP 409: none_queued' },
    { 404, nil, 'HTTP 404' },
    { 403, nil, 'HTTP 403' },
  }
  for _, row in ipairs(expected) do
    status, response = row[1], { reason = row[2], limit = 8, error = 'private body' }
    switch_list(4)
    submit()
    wait(function() return notices[#notices] == row[3] end)
  end
  switch_list(4)
  vim.fn.maparg('q', 'n', false, true).callback()
  assert(#posts == 5 and vim.api.nvim_get_current_buf() == original_buf)
  assert(gets == 1) -- no refresh while the cache is fresh
  elapsed = elapsed + 16000
  assert(vim.deep_equal(switch_list(), shown))
  wait(function() return reply_directory ~= nil end)
  assert(vim.deep_equal(switch_list(), shown) and gets == 2)
  directory_status = 503
  resolve_directory()
  assert(vim.deep_equal(switch_list(), shown)) -- keep teams after a transient failure
  elapsed = elapsed + 16000
  switch_list()
  wait(function() return reply_directory ~= nil end)
  directory_status = 404
  resolve_directory()
  assert(vim.deep_equal(switch_list(), list) and #notices == count + 5 and gets == 3)
  vim.system, vim.uv.now = original_system, now
end
-- switch to the first one opened: it is current and the one wolt split shows it
switch_list(3)
wait(function() return vim.b.wolt_session == 'home/live' end)
assert(#wolt_wins() == 1 and vim.api.nvim_win_get_buf(wolt_wins()[1]) == vim.fn.bufnr 'wolt://home/live')
assert(vim.deep_equal(switch_list(), { line('live', true), line('fresh'), line('rest'), '+ pick another wolt...' }))
-- :b to another wolt buffer makes it current
vim.cmd.buffer(vim.fn.bufnr 'wolt://home/rest')
assert(switch_list()[1] == line('rest', true))
-- a resting session is woken before it is shown
switch_list(2)
wait(function() return vim.b.wolt_session == 'home/live' end)
local woken = #notices
switch_list(2)
wait(function() return #notices > woken and notices[woken + 1] == 'waking rest on home ...' and vim.b.wolt_session == 'home/rest' end)
-- moving to other wolt buffers while the wake is pending still shows the one chosen
hold = true; switch_list(2)
wait(function() return held ~= nil end)
vim.cmd.buffer(vim.fn.bufnr 'wolt://home/live'); vim.cmd.buffer(vim.fn.bufnr 'wolt://home/rest')
held(); held = nil
wait(function() return vim.b.wolt_session == 'home/live' end)
assert(switch_list()[1] == line('live', true))
-- a session that exits leaves the list
local rest_buf = vim.fn.bufnr 'wolt://home/rest'
vim.fn.jobstop(vim.b[rest_buf].terminal_job_id)
wait(function() return not vim.api.nvim_buf_is_valid(rest_buf) end)
assert(not vim.tbl_contains(switch_list(), line('rest')) and not vim.tbl_contains(switch_list(), line('rest', true)))
-- Alt+w: normal mode everywhere, terminal mode only in wolt buffers
vim.keymap.set('n', '<M-k>', '<Nop>') -- a map of the user's own
target = 'rest'; setup('', false, true); M.pick()
wait(function() return vim.b.wolt_session == 'home/rest' end)
assert(vim.fn.maparg('<M-w>', 'n') ~= '' and vim.fn.maparg('<leader>Wo', 'n') ~= '')
assert(vim.fn.maparg('<M-w>', 't', false, true).buffer == 1)
assert(vim.api.nvim_buf_call(vim.api.nvim_create_buf(false, true), function() return vim.fn.maparg('<M-w>', 't') end) == '')
-- window keys: Alt+h/j/k/l from any window (your own map wins), Alt+= / Alt++ / Alt+- resize the wolt split
assert(vim.fn.maparg('<M-k>', 'n') == '<Nop>')
for _, k in ipairs { '<M-h>', '<M-j>', '<M-l>', '<M-=>', '<M-+>', '<M-->' } do assert(vim.fn.maparg(k, 'n') ~= '', k) end
assert(vim.fn.maparg('<M-=>', 't', false, true).buffer == 1)
local wolt_w = wolt_wins()[1]
local width = vim.api.nvim_win_get_width(wolt_w)
vim.fn.maparg('<M-=>', 'n', false, true).callback(); assert(vim.api.nvim_win_get_width(wolt_w) == width + 10)
M.resize(-10); assert(vim.api.nvim_win_get_width(wolt_w) == width)
M.resize(-1000); assert(vim.api.nvim_win_get_width(wolt_w) == 20)
-- keys = false: a wolt buffer gets no Alt+w or Alt+G either, and global <leader>WA / <M-G> stay unmapped
assert(vim.api.nvim_buf_call(vim.fn.bufnr 'wolt://home/live', function() return vim.fn.maparg('<M-w>', 't') end) == '')
assert(vim.api.nvim_buf_call(vim.fn.bufnr 'wolt://home/live', function() return vim.fn.maparg('<M-G>', 't') end) == '')
target = 'live'; pick('/drop', true); ask('@sample.lua#L1-2')
wait(function() return notices[#notices]:find('delivery not confirmed', 1, true) end)
assert(vim.fn.getreg('"'):find('quotes', 1, true))
for _, path in ipairs { '/deny', '/redirect' } do
  local before = #notices
  setup(path); M.pick()
  wait(function() return #notices > before and notices[#notices] == 'no lodge answered' end)
end
M.setup { keys = false, lodges = { { name = 'public', url = url .. '/public' } } }; M.pick()
wait(function() return commands[#commands][#commands[#commands]] == 'live' and vim.bo.buftype == 'terminal' end)
-- Sites: the same wolt list, then the picked wolt's site through vim.ui.open (stubbed: no browser)
local opened, open_error = {}, nil
vim.ui.open = function(u)
  table.insert(opened, u)
  if open_error then return nil, open_error end
  return { wait = function() end }
end
local function lodge(path, extra)
  return vim.tbl_extend('force', { name = 'home', url = url .. path, key = function() return 'dummy-secret' end }, extra or {})
end
-- run the site picker on lodges: how = function that starts it (default M.site),
-- choose = wolt name to pick (nil cancels), before = runs on the picked entry first.
-- Returns the lines shown (nil: no list) and the URLs opened.
local function site(lodges, choose, how, before)
  M.setup { keys = true, lodges = lodges }
  local select, shown, closed, count, seen = vim.ui.select, nil, false, #opened, #notices
  vim.ui.select = function(items, opts, cb)
    assert(opts.prompt == 'wolt site', opts.prompt)
    shown = vim.tbl_map(opts.format_item, items)
    local item = vim.iter(items):find(function(e) return e.wolt.name == choose end)
    if item and before then before(item) end
    cb(item)
    vim.schedule(function() closed = true end) -- after the picker's own scheduled restore
  end
  local start = how or M.site
  start()
  wait(function() return closed or (#notices > seen and notices[#notices] == 'no wolt site to open') end)
  vim.ui.select = select
  return shown, vim.list_slice(opened, count + 1)
end
local function errors_since(n) return table.concat(vim.list_slice(notices, n + 1), '\n') end
-- the wolt list pick shows, with its order and lines
local function pick_lines(lodges)
  M.setup { keys = false, lodges = lodges }
  local select, shown = vim.ui.select, nil
  vim.ui.select = function(items, opts, cb)
    shown = vim.tbl_map(opts.format_item, items)
    cb(nil)
  end
  M.pick()
  wait(function() return shown ~= nil end)
  vim.ui.select = select
  return shown
end
-- a wolt is current and typed into (a wolt terminal made with the keys on)
local rest = vim.fn.bufnr 'wolt://home/rest'
assert(vim.b[rest].wolt_session == 'home/rest')
vim.cmd.buffer(rest)
local wolt_win = vim.api.nvim_get_current_win()
local current = switch_list()
assert(current[1] == line('rest', true), vim.inspect(current))
local function unchanged()
  assert(vim.deep_equal(switch_list(), current), vim.inspect(switch_list()))
  assert(vim.api.nvim_get_current_win() == wolt_win and vim.api.nvim_get_current_buf() == rest)
end
local lines, urls = site { lodge '' }
assert(vim.deep_equal(lines, pick_lines { lodge '' }), vim.inspect(lines))
assert(#urls == 0) -- cancel opens nothing
unchanged()
lines, urls = site({ lodge '' }, 'alpha')
assert(vim.deep_equal(urls, { url .. '/wolt/alpha/site/' }), vim.inspect(urls))
unchanged()
-- a picker that leaves the cursor in another window: it still goes back
local other
_, urls = site({ lodge '' }, 'alpha', nil, function()
  vim.cmd 'new'
  other = vim.api.nvim_get_current_win()
end)
assert(#urls == 1 and other ~= wolt_win)
unchanged()
vim.api.nvim_win_close(other, true)
-- the same from :Wolts site, <leader>Ws and Alt+g (normal mode)
for _, how in ipairs {
  function() vim.cmd 'Wolts site' end,
  function() vim.fn.maparg('<leader>Ws', 'n', false, true).callback() end,
  function() vim.fn.maparg('<M-g>', 'n', false, true).callback() end,
} do
  _, urls = site({ lodge '' }, 'alpha', how)
  assert(vim.deep_equal(urls, { url .. '/wolt/alpha/site/' }), vim.inspect(urls))
  unchanged()
end
assert(vim.fn.maparg('<leader>Ws', 'n', false, true).desc == 'Wolts: open a wolt [S]ite in the browser')
assert(vim.tbl_contains(vim.fn.getcompletion('Wolts ', 'cmdline'), 'site'))
-- Alt+g typed in a wolt terminal, in terminal mode: a child Neovim runs the main loop that
-- a -l script does not, so the keys go through the real mapping (same env, stubs, server)
local child = jobstart({ vim.v.progpath, '--embed', '--headless', '-u', 'NONE', '-i', 'NONE' }, { rpc = true })
local function remote(code, ...) return vim.rpcrequest(child, 'nvim_exec_lua', code, { ... }) end
-- nvim_get_mode answers even when the child waits for a key (an error message): fail, do not hang
local function mode()
  local m = vim.rpcrequest(child, 'nvim_get_mode')
  assert(not m.blocking, 'child Neovim is blocked in mode ' .. m.mode)
  return m.mode
end
remote(
  [[
  local root, url = ...
  vim.opt.runtimepath:append(root)
  local M = require 'wolts'
  _G.t = { opened = {}, prompts = {}, notices = {} }
  vim.notify = function(msg) table.insert(t.notices, msg) end
  local jobstart = vim.fn.jobstart
  vim.fn.jobstart = function(_, opts) return jobstart({ '/bin/cat' }, opts) end -- no real tmux
  vim.ui.open = function(u) table.insert(t.opened, u) return { wait = function() end } end
  vim.ui.select = function(items, opts, cb)
    table.insert(t.prompts, opts.prompt)
    for _, item in ipairs(items) do
      if item.name == 'live' or (item.wolt and item.wolt.name == 'alpha') or (item.app and item.app.name == 'alpha-app') then return cb(item) end
    end
    cb(nil)
  end
  t.state = function()
    local select, shown = vim.ui.select, nil
    vim.ui.select = function(items, opts, cb) shown = vim.tbl_map(opts.format_item, items) cb(nil) end
    M.switch()
    vim.ui.select = select
    assert(shown, "switch returned before opening the picker")
    return { win = vim.api.nvim_get_current_win(), buf = vim.api.nvim_get_current_buf(), session = vim.b.wolt_session, open = shown }
  end
  M.setup { keys = true, lodges = { { name = 'home', url = url, key = function() return 'dummy-secret' end } } }
  M.pick()
]],
  root,
  url
)
wait(function() return mode() == 't' and remote 'return vim.b.wolt_session' == 'home/live' end)
local before = remote 'return t.state()'
assert(before.session == 'home/live' and before.open[1]:find('(current)', 1, true), vim.inspect(before))
vim.rpcrequest(child, 'nvim_input', '<M-g>')
wait(function() return mode() == 't' and #remote 'return t.opened' == 1 end)
assert(vim.deep_equal(remote 'return t.opened', { url .. '/wolt/alpha/site/' }))
assert(vim.deep_equal(remote 'return t.prompts', { 'wolt', ' alpha on home', 'wolt site' }), vim.inspect(remote 'return t.prompts'))
assert(vim.deep_equal(remote 'return t.state()', before))
vim.rpcrequest(child, 'nvim_input', '<M-G>')
wait(function() return mode() == 't' and #remote 'return t.opened' == 2 end)
assert(vim.deep_equal(remote 'return t.opened', { url .. '/wolt/alpha/site/', url .. '/app/alpha-app/' }))
assert(vim.deep_equal(remote 'return t.prompts', { 'wolt', ' alpha on home', 'wolt site', 'lodge app' }), vim.inspect(remote 'return t.prompts'))
assert(vim.deep_equal(remote 'return t.state()', before))
vim.fn.jobstop(child)
-- keys = false in a fresh child: <leader>WA and <M-G> remain unmapped in normal mode
local child_nokeys = jobstart({ vim.v.progpath, '--embed', '--headless', '-u', 'NONE', '-i', 'NONE' }, { rpc = true })
local nokeys_maps = vim.rpcrequest(child_nokeys, 'nvim_exec_lua', [[
  vim.opt.runtimepath:append(...)
  require('wolts').setup { keys = false }
  return { wa = vim.fn.maparg('<leader>WA', 'n'), mg = vim.fn.maparg('<M-G>', 'n') }
]], { root })
assert(nokeys_maps.wa == '' and nokeys_maps.mg == '', vim.inspect(nokeys_maps))
vim.fn.jobstop(child_nokeys)
-- Alt+g and Alt+G only in wolt terminals; <M-g> and <M-G> in normal mode are global
assert(vim.fn.maparg('<M-g>', 't', false, true).buffer == 1)
assert(vim.api.nvim_buf_call(vim.api.nvim_create_buf(false, true), function() return vim.fn.maparg('<M-g>', 't') end) == '')
assert(vim.fn.maparg('<M-g>', 'n') ~= '')
assert(vim.fn.maparg('<M-G>', 't', false, true).buffer == 1)
assert(vim.api.nvim_buf_call(vim.api.nvim_create_buf(false, true), function() return vim.fn.maparg('<M-G>', 't') end) == '')
assert(vim.fn.maparg('<M-G>', 'n') ~= '')
-- trailing slashes: the same URL
_, urls = site({ lodge '//' }, 'alpha')
assert(vim.deep_equal(urls, { url .. '/wolt/alpha/site/' }), vim.inspect(urls))
-- names that are not plain names are refused: nothing opened
for _, bad in ipairs { 'a/b', '..', 'a b', 'a;b' } do
  local n = #notices
  lines, urls = site({ lodge '/names' }, bad)
  assert(#lines == 5 and #urls == 0, bad)
  assert(errors_since(n):find('not a plain name', 1, true), bad)
end
-- a lodge in a container: no sites unless site = true (strictly), checked again when opening
for _, container in ipairs { true, 'woltspace-box' } do
  for _, flag in ipairs { vim.NIL, false, 'true', 1 } do
    local n = #notices
    lines, urls = site({ lodge('', { container = container, site = flag ~= vim.NIL and flag or nil }) }, 'alpha')
    assert(lines == nil and #urls == 0 and notices[#notices] == 'no wolt site to open', errors_since(n))
  end
  _, urls = site({ lodge('', { container = container, site = true }) }, 'alpha')
  assert(vim.deep_equal(urls, { url .. '/wolt/alpha/site/' }), vim.inspect(urls))
  local n = #notices
  _, urls = site({ lodge('', { container = container, site = true }) }, 'alpha', nil, function(e) e.lodge.site = nil end)
  assert(#urls == 0 and errors_since(n):find('sites are off', 1, true), errors_since(n))
end
-- among other lodges, only the container lodge's wolts are left out
lines = site { lodge '', lodge('/names', { name = 'box', container = true }) }
assert(vim.deep_equal(lines, pick_lines { lodge '' }), vim.inspect(lines))
-- other schemes, user:password@, query or fragment in the lodge url: refused when opening
for _, bad in ipairs {
  'ftp://127.0.0.1',
  'file:///etc',
  'javascript:alert(1)',
  'http://user:password@127.0.0.1',
  url .. '?key=dummy-secret',
  url .. '#x',
  'http://',
} do
  local n = #notices
  _, urls = site({ lodge '' }, 'alpha', nil, function(e) e.lodge.url = bad end)
  assert(#urls == 0 and errors_since(n):find('refused the lodge url', 1, true), bad .. ': ' .. errors_since(n))
end
-- a lodge url with user:password@ that does answer: listed, but not opened
local n = #notices
_, urls = site({ lodge('', { url = url:gsub('^http://', 'http://user:password@') }) }, 'alpha')
assert(#urls == 0 and errors_since(n):find('refused the lodge url', 1, true), errors_since(n))
-- vim.ui.open failing: shown as an error, no crash
open_error, n = 'no handler for this url', #notices
_, urls = site({ lodge '' }, 'alpha')
assert(#urls == 1 and errors_since(n):find('could not open ' .. url .. '/wolt/alpha/site/: no handler for this url', 1, true), errors_since(n))
vim.ui.open, open_error = function() error 'boom' end, nil
n = #notices
_, urls = site({ lodge '' }, 'alpha')
assert(errors_since(n):find('could not open', 1, true) and errors_since(n):find('boom', 1, true), errors_since(n))
-- Apps: separate dropdown, sort order, formatting, strict opt-in & URL safety
vim.ui.open = function(u)
  table.insert(opened, u)
  if open_error then return nil, open_error end
  return { wait = function() end }
end
local function app(lodges, choose, how, before)
  M.setup { keys = true, lodges = lodges }
  local select, shown, closed, count, seen = vim.ui.select, nil, false, #opened, #notices
  vim.ui.select = function(items, opts, cb)
    assert(opts.prompt == 'lodge app', opts.prompt)
    shown = vim.tbl_map(opts.format_item, items)
    local item = vim.iter(items):find(function(e) return e.app.name == choose end)
    if item and before then before(item) end
    cb(item)
    vim.schedule(function() closed = true end)
  end
  local start = how or M.app
  start()
  wait(function() return closed or (#notices > seen and notices[#notices] == 'no lodge app to open') end)
  vim.ui.select = select
  return shown, vim.list_slice(opened, count + 1)
end
-- sort order (lodge -> running -> name), formatting, plain() sanitization, description -> keeper fallback, cancel
lines, urls = app { lodge '' }
assert(vim.deep_equal(lines, {
  ('home    %-24s ● running  keeper-a'):format 'gamma-app',
  ('home  🚀 %-24s alpha tool'):format 'alpha-app',
  ('home  📦 %-24s beta 100%% [31m'):format 'beta-app',
}), vim.inspect(lines))
assert(#urls == 0)
unchanged()
-- two lodges: lodge 1 rows strictly precede lodge 2 rows even when lodge 2 has a running app
lines, urls = app { lodge('', { name = 'home' }), lodge('', { name = 'box' }) }
assert(vim.deep_equal(lines, {
  ('home    %-24s ● running  keeper-a'):format 'gamma-app',
  ('home  🚀 %-24s alpha tool'):format 'alpha-app',
  ('home  📦 %-24s beta 100%% [31m'):format 'beta-app',
  ('box     %-24s ● running  keeper-a'):format 'gamma-app',
  ('box   🚀 %-24s alpha tool'):format 'alpha-app',
  ('box   📦 %-24s beta 100%% [31m'):format 'beta-app',
}), vim.inspect(lines))
assert(#urls == 0)
unchanged()
-- picking opens <lodge url>/app/<name>/ (ignoring untrusted url/tunnel_url)
_, urls = app({ lodge '' }, 'alpha-app')
assert(vim.deep_equal(urls, { url .. '/app/alpha-app/' }), vim.inspect(urls))
unchanged()
-- cursor restored even if picker moved windows
local app_other
_, urls = app({ lodge '' }, 'beta-app', nil, function()
  vim.cmd 'new'
  app_other = vim.api.nvim_get_current_win()
end)
assert(vim.deep_equal(urls, { url .. '/app/beta-app/' }) and app_other ~= wolt_win)
unchanged()
vim.api.nvim_win_close(app_other, true)
-- :Wolts app, <leader>WA, <M-G> (normal mode), completion & desc
for _, how in ipairs {
  function() vim.cmd 'Wolts app' end,
  function() vim.fn.maparg('<leader>WA', 'n', false, true).callback() end,
  function() vim.fn.maparg('<M-G>', 'n', false, true).callback() end,
} do
  _, urls = app({ lodge '' }, 'alpha-app', how)
  assert(vim.deep_equal(urls, { url .. '/app/alpha-app/' }), vim.inspect(urls))
  unchanged()
end
assert(vim.fn.maparg('<leader>WA', 'n', false, true).desc == 'Wolts: open a lodge [A]pp in the browser')
assert(vim.tbl_contains(vim.fn.getcompletion('Wolts ', 'cmdline'), 'app'))
-- trailing slashes normalized
_, urls = app({ lodge '//' }, 'alpha-app')
assert(vim.deep_equal(urls, { url .. '/app/alpha-app/' }), vim.inspect(urls))
-- bad app names refused
for _, bad in ipairs { '-bad', '_bad', 'a/b', '..', 'a b', 'a;b' } do
  local m = #notices
  lines, urls = app({ lodge '/names' }, bad)
  assert(#lines == 7 and #urls == 0, bad)
  assert(errors_since(m):find('not a plain name', 1, true), bad)
end
-- container strict opt-in: nil, false, 'true', 1, and site = true without apps = true all refused
for _, container in ipairs { true, 'woltspace-box' } do
  for _, extra in ipairs {
    { container = container },
    { container = container, apps = false },
    { container = container, apps = 'true' },
    { container = container, apps = 1 },
    { container = container, site = true },
  } do
    local m = #notices
    lines, urls = app({ lodge('', extra) }, 'alpha-app')
    assert(lines == nil and #urls == 0 and notices[#notices] == 'no lodge app to open', errors_since(m))
  end
  _, urls = app({ lodge('', { container = container, apps = true }) }, 'alpha-app')
  assert(vim.deep_equal(urls, { url .. '/app/alpha-app/' }), vim.inspect(urls))
  local m = #notices
  _, urls = app({ lodge('', { container = container, apps = true }) }, 'alpha-app', nil, function(e) e.lodge.apps = nil end)
  assert(#urls == 0 and errors_since(m):find('apps are off', 1, true), errors_since(m))
end
-- partial lodge error warns while still showing healthy lodge's apps
n = #notices
lines, urls = app({ lodge '/deny', lodge('', { name = 'box' }) }, 'alpha-app')
assert(#lines == 3 and vim.deep_equal(urls, { url .. '/app/alpha-app/' }), vim.inspect(lines))
assert(errors_since(n):find('HTTP 401', 1, true), errors_since(n))
-- empty /apps list shows 'no lodge app to open'
n = #notices
lines, urls = app({ lodge '/empty' }, 'alpha-app')
assert(lines == nil and #urls == 0 and notices[#notices] == 'no lodge app to open', errors_since(n))
-- bad lodge URLs refused
for _, bad in ipairs {
  'ftp://127.0.0.1',
  'file:///etc',
  'javascript:alert(1)',
  'http://user:password@127.0.0.1',
  url .. '?key=dummy-secret',
  url .. '#x',
  'http://',
} do
  local m = #notices
  _, urls = app({ lodge '' }, 'alpha-app', nil, function(e) e.lodge.url = bad end)
  assert(#urls == 0 and errors_since(m):find('refused the lodge url for an app', 1, true), bad .. ': ' .. errors_since(m))
end
-- vim.ui.open error/throw handled cleanly
open_error, n = 'no handler for this url', #notices
_, urls = app({ lodge '' }, 'alpha-app')
assert(#urls == 1 and errors_since(n):find('could not open ' .. url .. '/app/alpha-app/: no handler for this url', 1, true), errors_since(n))
vim.ui.open, open_error = function() error 'boom' end, nil
n = #notices
_, urls = app({ lodge '' }, 'alpha-app')
assert(errors_since(n):find('could not open', 1, true) and errors_since(n):find('boom', 1, true), errors_since(n))
-- the lodge key never reaches a URL that was opened
assert(#opened > 0)
for _, u in ipairs(opened) do
  assert(not u:find('dummy-secret', 1, true) and not u:find('@', 1, true), u)
end
assert(not table.concat(notices, '\n'):find('dummy-secret', 1, true))
vim.fn.delete(home .. '/.curlrc')
vim.cmd 'qa!'
