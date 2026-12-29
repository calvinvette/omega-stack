-- Retain the previous `nvim -u .devcontainer/neovim-init.lua` entry point.
-- The shared image preinstalls Mason, language servers and the :Omega command.
local shared = '/opt/omega/config/init.lua'
if vim.fn.filereadable(shared) == 1 then
  dofile(shared)
else
  vim.notify('Open the Stack DevContainer for the shared Omega editor configuration.', vim.log.levels.WARN)
end
