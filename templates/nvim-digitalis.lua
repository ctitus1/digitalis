-- DIGITALIS generated, mode {{mode}}.  :colorscheme digitalis
-- One hue: syntax has the accent scale and the graphite scale, and weight and lightness tell the
-- categories apart. Only errors and warnings have another hue. To change it, put a copy of templates/nvim-digitalis.lua in ~/.config/digitalis/templates.
vim.cmd("hi clear")
vim.g.colors_name = "digitalis"
vim.o.termguicolors = true
vim.o.background = "dark"
local c = {
  bg = "{{bg}}", bg_alt = "{{bg_alt}}", surface = "{{surface}}", overlay = "{{overlay}}", active = "{{active}}",
  border = "{{border}}", border_strong = "{{border_strong}}",
  fg = "{{fg}}", fg_dim = "{{fg_dim}}", muted = "{{muted}}", faint = "{{faint}}",
  line = "{{primary}}", fill = "{{primary_fill}}", on = "{{on_primary}}", accent = "{{primary_text}}", hi = "{{primary_hi}}",
  soft = "{{primary_soft}}", sel = "{{selection}}",
  warn = "{{warn}}", error = "{{error}}", warn_soft = "{{warn_soft}}", error_soft = "{{error_soft}}",
}
local function hl(g, o) vim.api.nvim_set_hl(0, g, o) end
-- The terminals are glass: graphite at 60% over the blurred wallpaper. They draw a cell that names
-- its own background solid, so in a terminal this names none and the terminal's shows. A GUI keeps
-- bg.
--
-- Tildes after the end of a buffer can't be hidden by drawing them in bg, which is a dark mark on
-- glass. So they are blanked, unless you chose your own.
local glass = not (vim.g.neovide or vim.fn.has("gui_running") == 1)
local ground = glass and "NONE" or c.bg
if glass and vim.opt.fillchars:get().eob == nil then vim.opt.fillchars:append({ eob = " " }) end
local function link(to, groups) for _, g in ipairs(groups) do hl(g, { link = to }) end end

-- the editor
hl("Normal", { fg = c.fg, bg = ground })
hl("NormalNC", { fg = c.fg, bg = ground })
hl("NormalFloat", { fg = c.fg, bg = c.surface })
hl("FloatBorder", { fg = c.border_strong, bg = c.surface })
hl("FloatTitle", { fg = c.accent, bg = c.surface, bold = true })
hl("CursorLine", { bg = c.bg_alt })
hl("CursorColumn", { bg = c.bg_alt })
hl("ColorColumn", { bg = c.bg_alt })
hl("CursorLineNr", { fg = c.accent, bold = true })
hl("LineNr", { fg = c.fg_dim })
hl("SignColumn", { fg = c.fg_dim, bg = ground })
hl("FoldColumn", { fg = c.fg_dim, bg = ground })
hl("Folded", { fg = c.fg_dim, bg = c.surface })
-- Selected text is body text on the selection, as in the terminals. Otherwise every syntax colour,
-- also that of comments, would need its own contrast on that ground.
hl("Visual", { fg = c.fg, bg = c.sel })
hl("VisualNOS", { fg = c.fg, bg = c.sel })
hl("Search", { fg = c.fg, bg = c.soft })
hl("CurSearch", { fg = c.on, bg = c.fill })
hl("IncSearch", { fg = c.on, bg = c.fill })
hl("Substitute", { fg = c.on, bg = c.fill })
hl("MatchParen", { fg = c.hi, bg = c.sel, bold = true })
hl("StatusLine", { fg = c.fg, bg = c.overlay })
hl("StatusLineNC", { fg = c.fg_dim, bg = c.bg_alt })
hl("WinBar", { fg = c.fg, bg = ground, bold = true })
hl("WinBarNC", { fg = c.fg_dim, bg = ground })
hl("WinSeparator", { fg = c.border })
hl("VertSplit", { fg = c.border })
hl("TabLine", { fg = c.fg_dim, bg = c.surface })
hl("TabLineFill", { bg = c.bg_alt })
hl("TabLineSel", { fg = c.on, bg = c.fill, bold = true })
hl("Pmenu", { fg = c.fg, bg = c.surface })
hl("PmenuSel", { fg = c.fg, bg = c.soft })
hl("PmenuSbar", { bg = c.overlay })
hl("PmenuThumb", { bg = c.border_strong })
hl("WildMenu", { fg = c.fg, bg = c.soft })
hl("QuickFixLine", { bg = c.soft })
hl("NonText", { fg = c.faint })
hl("Whitespace", { fg = c.faint })
hl("SpecialKey", { fg = c.muted })
hl("EndOfBuffer", { fg = c.bg })
hl("Conceal", { fg = c.muted })
hl("Directory", { fg = c.accent })
hl("Title", { fg = c.accent, bold = true })
hl("ModeMsg", { fg = c.fg, bold = true })
hl("MoreMsg", { fg = c.accent })
hl("Question", { fg = c.accent })
hl("ErrorMsg", { fg = c.error })
hl("WarningMsg", { fg = c.warn })
hl("SpellBad", { undercurl = true, sp = c.error })
hl("SpellCap", { undercurl = true, sp = c.warn })
hl("SpellRare", { undercurl = true, sp = c.accent })
hl("SpellLocal", { undercurl = true, sp = c.fg_dim })

-- Syntax: keywords in the accent, values (strings, numbers, constants, types) in primary_hi, its
-- palest tint, names in graphite. The fill is too dark for strings: Lc 59 to 65 as text, 52 if
-- selected.
hl("Comment", { fg = c.fg_dim, italic = true })
hl("String", { fg = c.hi })
hl("Character", { fg = c.hi })
hl("Number", { fg = c.hi })
hl("Boolean", { fg = c.hi })
hl("Float", { fg = c.hi })
hl("Constant", { fg = c.hi })
hl("Identifier", { fg = c.fg })
hl("Function", { fg = c.fg, bold = true })
hl("Statement", { fg = c.accent })
hl("Keyword", { fg = c.accent })
hl("Conditional", { fg = c.accent })
hl("Repeat", { fg = c.accent })
hl("Exception", { fg = c.accent })
hl("Operator", { fg = c.fg_dim })
hl("Delimiter", { fg = c.fg_dim })
hl("Type", { fg = c.hi })
hl("PreProc", { fg = c.accent })
hl("Special", { fg = c.accent })
hl("Underlined", { fg = c.accent, underline = true })
hl("Todo", { fg = c.accent, bold = true })
hl("Error", { fg = c.error })

-- diagnostics: errors and warnings in the status hues, the rest in the mode's
hl("DiagnosticError", { fg = c.error })
hl("DiagnosticWarn", { fg = c.warn })
hl("DiagnosticInfo", { fg = c.accent })
hl("DiagnosticHint", { fg = c.fg_dim })
hl("DiagnosticOk", { fg = c.accent })
hl("DiagnosticUnderlineError", { undercurl = true, sp = c.error })
hl("DiagnosticUnderlineWarn", { undercurl = true, sp = c.warn })
hl("DiagnosticUnderlineInfo", { undercurl = true, sp = c.accent })
hl("DiagnosticUnderlineHint", { undercurl = true, sp = c.fg_dim })
hl("DiagnosticUnnecessary", { fg = c.fg_dim })

-- diffs: added lines on the accent's soft ground, removed on the error's, changed on the warning's
hl("DiffAdd", { bg = c.soft })
hl("DiffDelete", { fg = c.error, bg = c.error_soft })
hl("DiffChange", { bg = c.warn_soft })
hl("DiffText", { fg = c.fg, bg = c.sel, bold = true })
hl("Added", { fg = c.accent })
hl("Changed", { fg = c.warn })
hl("Removed", { fg = c.error })

-- the names of tree-sitter, LSP and common plugins follow the groups above
link("Identifier", { "@variable", "@property", "@variable.member" })
link("Function", { "@function", "@function.call", "@method", "@constructor" })
link("Keyword", { "@keyword", "@keyword.function", "@keyword.return", "@tag" })
link("Type", { "@type", "@type.builtin", "@lsp.type.class", "@lsp.type.interface" })
link("Constant", { "@constant", "@constant.builtin", "@variable.builtin" })
link("Delimiter", { "@punctuation", "@punctuation.bracket", "@punctuation.delimiter", "@tag.delimiter" })
link("Comment", { "@comment", "@lsp.type.comment" })
link("Todo", { "@comment.todo", "@comment.note" })
link("WarningMsg", { "@comment.warning" })
link("ErrorMsg", { "@comment.error" })
link("Title", { "@markup.heading", "markdownH1", "markdownH2", "markdownH3" })
link("Underlined", { "@markup.link.url", "@string.special.url" })
link("Added", { "GitSignsAdd", "GitGutterAdd", "diffAdded", "@diff.plus" })
link("Changed", { "GitSignsChange", "GitGutterChange", "diffChanged", "@diff.delta" })
link("Removed", { "GitSignsDelete", "GitGutterDelete", "diffRemoved", "@diff.minus" })
link("NormalFloat", { "TelescopeNormal", "WhichKeyFloat", "LazyNormal", "MasonNormal" })
link("FloatBorder", { "TelescopeBorder", "WhichKeyBorder", "LspInfoBorder" })
link("PmenuSel", { "TelescopeSelection", "CmpItemAbbrMatchFuzzy" })
link("Search", { "TelescopeMatching", "LspReferenceText", "LspReferenceRead", "LspReferenceWrite" })
link("Directory", { "NvimTreeFolderName", "NvimTreeOpenedFolderName", "NeoTreeDirectoryName", "netrwDir" })
link("Keyword", { "CmpItemAbbrMatch", "CmpItemKind", "WhichKey" })
link("Comment", { "CmpItemAbbrDeprecated", "NvimTreeGitIgnored", "NeoTreeDimText", "LspInlayHint", "LspCodeLens" })
link("WinSeparator", { "NvimTreeWinSeparator", "NeoTreeWinSeparator", "IblIndent", "IndentBlanklineChar" })

-- the terminal inside the editor has the same sixteen colours as the others
for i, hex in ipairs({ "{{c0}}", "{{c1}}", "{{c2}}", "{{c3}}", "{{c4}}", "{{c5}}", "{{c6}}", "{{c7}}",
                       "{{c8}}", "{{c9}}", "{{c10}}", "{{c11}}", "{{c12}}", "{{c13}}", "{{c14}}", "{{c15}}" }) do
  vim.g["terminal_color_" .. (i - 1)] = hex
end

-- `digitalis theme` sends SIGUSR1 after it writes this file: running editors apply it again
vim.api.nvim_create_autocmd("Signal", {
  group = vim.api.nvim_create_augroup("digitalis_reload", { clear = true }),
  pattern = "SIGUSR1",
  callback = function()
    if vim.g.colors_name == "digitalis" then
      vim.schedule(function() vim.cmd.colorscheme("digitalis") end)
    end
  end,
})
