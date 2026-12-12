# DIGITALIS generated, mode {{mode}}. Edit templates/fzf.sh
export FZF_DEFAULT_OPTS="--color=bg+:{{selection}},bg:-1,spinner:{{primary_text}},hl:{{primary_text}},fg:{{fg_dim}},header:{{fg_dim}},info:{{fg_dim}},pointer:{{primary}},marker:{{primary_text}},fg+:{{fg}},prompt:{{primary_text}},hl+:{{primary_hi}},border:{{border}} --border=rounded --prompt='› ' --pointer='▍' --marker='◆' --layout=reverse --height=50%"
export BAT_THEME="ansi"
export EZA_COLORS="di=38;2;{{primary_text|ansi}}:ex=38;2;{{primary_hi|ansi}}"
# zsh syntax highlighting in the mode's own colours (ANSI green/magenta were the same in every mode,
# so an orange shell showed green commands and magenta paths). In Ghostty and kitty (DIGITALIS_SLOTS,
# set in .zshrc) the accent is named by its palette slot, so commands and listings already on screen
# change colour with the mode (see templates/ghostty)
_dg_text='{{primary_text}}' _dg_error='{{error}}' _dg_fg='{{fg}}' _dg_dim='{{fg_dim}}'
if [ -n "$DIGITALIS_SLOTS" ]; then
  _dg_text=18 _dg_error=20 _dg_fg=15 _dg_dim=7
  export EZA_COLORS="di=38;5;18:ex=38;5;21"
fi
if [ -n "$ZSH_VERSION" ]; then
  typeset -gA ZSH_HIGHLIGHT_STYLES
  ZSH_HIGHLIGHT_STYLES[command]="fg=$_dg_text"
  ZSH_HIGHLIGHT_STYLES[builtin]="fg=$_dg_text"
  ZSH_HIGHLIGHT_STYLES[alias]="fg=$_dg_text"
  ZSH_HIGHLIGHT_STYLES[function]="fg=$_dg_text"
  ZSH_HIGHLIGHT_STYLES[precommand]="fg=$_dg_text,underline"
  ZSH_HIGHLIGHT_STYLES[unknown-token]="fg=$_dg_error"
  ZSH_HIGHLIGHT_STYLES[path]="fg=$_dg_fg,underline"
  ZSH_HIGHLIGHT_STYLES[single-quoted-argument]="fg=$_dg_dim"
  ZSH_HIGHLIGHT_STYLES[double-quoted-argument]="fg=$_dg_dim"
  ZSH_HIGHLIGHT_STYLES[comment]="fg=$_dg_dim"
fi
unset _dg_text _dg_error _dg_fg _dg_dim
