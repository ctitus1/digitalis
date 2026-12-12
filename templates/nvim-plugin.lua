-- DIGITALIS generated. Edit templates/nvim-plugin.lua in the repo.
-- Use the Digitalis colours (colors/digitalis.lua, rendered beside this for every mode) unless your
-- own config has already chosen a colorscheme: plugin files load after init.lua, so a choice made
-- there stands. Remove this file, or set vim.g.digitalis_colorscheme = false, to opt out.
if vim.g.colors_name == nil and vim.g.digitalis_colorscheme ~= false then
  pcall(vim.cmd.colorscheme, "digitalis")
end
