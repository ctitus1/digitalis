#!/bin/sh
# DIGITALIS · the user's default web browser (Super+B): the one xdg-settings names, else the first
# of a few common ones that is installed.
app=$(xdg-settings get default-web-browser 2>/dev/null)
if [ -n "$app" ] && command -v gtk-launch >/dev/null; then
    gtk-launch "${app%.desktop}" "$@" 2>/dev/null && exit 0
fi
for b in firefox brave-browser google-chrome chromium epiphany; do
    command -v "$b" >/dev/null && exec "$b" "$@"
done
exec xdg-open "${1:-about:blank}"
