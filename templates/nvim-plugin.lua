-- DIGITALIS generated. To change it, put a copy of templates/nvim-plugin.lua in ~/.config/digitalis/templates.
-- Use the Digitalis colours (colors/digitalis.lua) unless your own config has chosen a colorscheme.
-- Plugin files load after init.lua, so a choice made there stays. To opt out, remove this file or set
-- vim.g.digitalis_colorscheme = false.
if vim.g.colors_name == nil and vim.g.digitalis_colorscheme ~= false then
  pcall(vim.cmd.colorscheme, "digitalis")
end
