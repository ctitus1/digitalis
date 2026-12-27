# DIGITALIS generated, mode {{mode}}. To change it, put a copy of templates/fzf.sh in ~/.config/digitalis/templates
# The current line looks like a menu's selected row (templates/menu.css). Matched letters are accent
# text on every line. No gutter, because fzf draws a half block in the current line's colour down
# every other line.
export FZF_DEFAULT_OPTS="--color=bg+:{{primary_soft}},bg:-1,spinner:{{primary_text}},hl:{{primary_text}},fg:{{fg_dim}},header:{{fg_dim}},info:{{fg_dim}},pointer:{{primary}},marker:{{primary_text}},fg+:{{fg}},prompt:{{primary_text}},hl+:{{primary_text}},border:{{border}} --border=rounded --prompt='› ' --pointer='▍' --gutter=' ' --highlight-line --marker='◆ ' --layout=reverse --height=50%"
export BAT_THEME="ansi"
# zsh's syntax highlighting in the mode's own colours (ANSI green and magenta were the same in every mode,
# so an orange shell showed green commands and magenta paths). In Ghostty and kitty (DIGITALIS_SLOTS,
# set in .zshrc) the accent is a palette slot, so commands and listings already printed change colour
# with the mode: see templates/ghostty.
_dg_text='{{primary_text}}' _dg_error='{{error}}' _dg_fg='{{fg}}' _dg_dim='{{fg_dim}}'
_dg_a='38;2;{{primary_text|ansi}}' _dg_h='38;2;{{primary_hi|ansi}}' _dg_f='38;2;{{fg|ansi}}'
_dg_d='38;2;{{fg_dim|ansi}}' _dg_w='38;2;{{warn|ansi}}' _dg_e='38;2;{{error|ansi}}'
if [ -n "$DIGITALIS_SLOTS" ]; then
  _dg_text=18 _dg_error=20 _dg_fg=15 _dg_dim=7
  _dg_a='38;5;18' _dg_h='38;5;21' _dg_f='38;5;15' _dg_d='38;5;7' _dg_w='38;5;19' _dg_e='38;5;20'
fi
# eza: folders, links and executables in the accent, names in the text's colour, the columns beside
# them in grey. Git's signs mark new, changed and gone files.
_dg_eza="di=${_dg_a}:mp=${_dg_a}:ln=${_dg_a}:ex=${_dg_h}:lp=${_dg_d}:sp=${_dg_f}:bO=4;${_dg_e}:cc=${_dg_w}:su=${_dg_w}:sf=${_dg_w}"
_dg_eza="${_dg_eza}:ga=${_dg_a}:gv=${_dg_a}:gm=${_dg_w}:gt=${_dg_w}:gd=${_dg_e}:gc=${_dg_e}"
for _dg_k in ux ue gx tx; do _dg_eza="${_dg_eza}:${_dg_k}=${_dg_a}"; done
for _dg_k in so pi bd cd sn uR un gR im vi mu lo cr do co bu sc; do _dg_eza="${_dg_eza}:${_dg_k}=${_dg_f}"; done
for _dg_k in ur uw gr gw tr tw xa sb df ds uu gu gn lc lm da in bl hd xx oc gi tm cm; do _dg_eza="${_dg_eza}:${_dg_k}=${_dg_d}"; done
export EZA_COLORS="$_dg_eza"
unset _dg_eza _dg_k _dg_a _dg_h _dg_f _dg_d _dg_w _dg_e
if [ -n "$ZSH_VERSION" ]; then
  typeset -gA ZSH_HIGHLIGHT_STYLES
  # Whatever isn't named here keeps the plugin's own green, blue, yellow, cyan or magenta.
  for _dg_k in command builtin alias function suffix-alias global-alias autodirectory arg0 reserved-word globbing history-expansion \
      command-substitution-delimiter process-substitution-delimiter back-quoted-argument-delimiter \
      rc-quote dollar-double-quoted-argument back-double-quoted-argument back-dollar-quoted-argument; do
    ZSH_HIGHLIGHT_STYLES[$_dg_k]="fg=$_dg_text"
  done
  for _dg_k in single-quoted-argument double-quoted-argument dollar-quoted-argument comment; do ZSH_HIGHLIGHT_STYLES[$_dg_k]="fg=$_dg_dim"; done
  ZSH_HIGHLIGHT_STYLES[precommand]="fg=$_dg_text,underline"
  ZSH_HIGHLIGHT_STYLES[unknown-token]="fg=$_dg_error"
  ZSH_HIGHLIGHT_STYLES[path]="fg=$_dg_fg,underline"
  ZSH_HIGHLIGHT_STYLES[redirection]="fg=$_dg_fg"
  # Tab's list shows folders and programs as eza prints them, after LS_COLORS. In zsh's own list,
  # folders are red, which marks an error here. The chosen one has the menus' ground.
  _dg_ls=(${(s.:.)LS_COLORS} ${(M)${(s.:.)EZA_COLORS}:#(di|ln|ex)=*} "ma=48;2;{{primary_soft|ansi}};38;2;{{fg|ansi}}")
  [ -n "$DIGITALIS_SLOTS" ] && _dg_ls[-1]="ma=48;5;236;38;5;15"
  zstyle ':completion:*' list-colors $_dg_ls
  unset _dg_ls _dg_k
fi
unset _dg_text _dg_error _dg_fg _dg_dim
