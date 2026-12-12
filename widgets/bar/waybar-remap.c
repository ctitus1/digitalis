// DIGITALIS · waybar-remap: lets `digitalis peek` (Super+Z) put the bar back behind a fullscreen
// window where it can be seen, instantly, with the same bar.
//
// Loaded into waybar alone (LD_PRELOAD from `digitalis bar`, which builds it with the system's C
// compiler into ~/.cache/digitalis/waybar-remap.so; without one the bar runs without it).
//
// Why: peek moves the bar between its own layer and the overlay layer (waybar's SIGUSR1, its two
// modes). gtk-layer-shell asks Hyprland to move the surface it has (layer-shell set_layer, since
// protocol version 2), and Hyprland makes a layer that moves under a fullscreen window invisible and
// never shows it again there: behind a fullscreen terminal's glass, where the bar showed blurred
// before the peek, it was gone. A surface that is newly mapped is shown. gtk-layer-shell maps the
// same window afresh (gtk_widget_hide + gtk_widget_show: same widgets, nothing reloads) for a
// compositor too old for set_layer, which it tells by the layer surface's protocol version.
//
// So while $XDG_RUNTIME_DIR/digitalis/bar-remap exists (peek makes it for that one step), the version
// of a layer surface reads 1 and gtk-layer-shell remaps instead of moving. At any other time, and for
// every other object, this hands back the real version: it changes nothing.
//
// It also keeps the hand over the bar's modules in the colour mode's colours. Waybar asks for its
// hand, and for the arrow when the pointer leaves a module, by X cursor type (Gdk::HAND2 and
// Gdk::ARROW in AModule.cpp; gdkmm's Gdk::Cursor::create calls gdk_cursor_new). GTK 3 hands a cursor
// to the compositor by name (cursor-shape-v1) only when it has one of the CSS names; "hand2" and
// "arrow" have none, so GTK drew them itself from the theme files it read the first time, and it
// reads a theme again only when its name or size changes (which crashed waybar: bin/digitalis
// apply_cursor). So after a mode switch the hand on the mode tab kept the colours of the mode the bar
// had started in, beside a pointer that was right everywhere else. Here those two types come back
// as the named cursors "pointer" and "default": the same shapes, which Hyprland draws from the theme
// it has now. Every other type, and a name GTK can't make a cursor of, goes to the real function.

#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

struct wl_proxy;

// looked up at load time, not linked: no undefined symbols, so it loads anywhere
static uint32_t (*real_get_version)(struct wl_proxy *);
static const char *(*get_class)(struct wl_proxy *);
static char flag[512];

// GDK's, declared here so that nothing of GTK is needed to build this
typedef struct _GdkCursor GdkCursor;
typedef struct _GdkDisplay GdkDisplay;
enum { GDK_ARROW = 2, GDK_HAND2 = 60 };         // GdkCursorType
static GdkCursor *(*real_cursor_new)(int);
static GdkCursor *(*real_cursor_new_for_display)(GdkDisplay *, int);
static GdkCursor *(*cursor_from_name)(GdkDisplay *, const char *);
static GdkDisplay *(*default_display)(void);

__attribute__((constructor)) static void init(void) {
    real_get_version = (uint32_t (*)(struct wl_proxy *))dlsym(RTLD_NEXT, "wl_proxy_get_version");
    get_class = (const char *(*)(struct wl_proxy *))dlsym(RTLD_DEFAULT, "wl_proxy_get_class");
    real_cursor_new = (GdkCursor *(*)(int))dlsym(RTLD_NEXT, "gdk_cursor_new");
    real_cursor_new_for_display = (GdkCursor *(*)(GdkDisplay *, int))dlsym(RTLD_NEXT, "gdk_cursor_new_for_display");
    cursor_from_name = (GdkCursor *(*)(GdkDisplay *, const char *))dlsym(RTLD_DEFAULT, "gdk_cursor_new_from_name");
    default_display = (GdkDisplay *(*)(void))dlsym(RTLD_DEFAULT, "gdk_display_get_default");
    const char *run = getenv("XDG_RUNTIME_DIR");
    snprintf(flag, sizeof flag, "%s/digitalis/bar-remap", run ? run : "/nonexistent");

    // waybar only: what it starts (its modules' scripts) doesn't inherit this
    const char *pre = getenv("LD_PRELOAD");
    if (pre) {
        char keep[4096] = "";
        char *copy = strdup(pre), *save = NULL;
        for (char *tok = copy ? strtok_r(copy, " :", &save) : NULL; tok; tok = strtok_r(NULL, " :", &save)) {
            if (strstr(tok, "waybar-remap.so"))
                continue;
            if (strlen(keep) + strlen(tok) + 2 < sizeof keep) {
                if (*keep)
                    strcat(keep, " ");
                strcat(keep, tok);
            }
        }
        free(copy);
        if (*keep)
            setenv("LD_PRELOAD", keep, 1);
        else
            unsetenv("LD_PRELOAD");
    }
}

uint32_t wl_proxy_get_version(struct wl_proxy *proxy) {
    uint32_t v = real_get_version ? real_get_version(proxy) : 0;
    if (v >= 2 && proxy && get_class) {
        const char *cls = get_class(proxy);
        if (cls && strcmp(cls, "zwlr_layer_surface_v1") == 0 && access(flag, F_OK) == 0)
            return 1;
    }
    return v;
}

// the hand and the arrow by name, or NULL for any other type (and where it can't be done)
static GdkCursor *named(GdkDisplay *display, int type) {
    const char *name = type == GDK_HAND2 ? "pointer" : type == GDK_ARROW ? "default" : NULL;
    return name && display && cursor_from_name ? cursor_from_name(display, name) : NULL;
}

GdkCursor *gdk_cursor_new(int type) {
    GdkCursor *c = named(default_display ? default_display() : NULL, type);
    return c ? c : real_cursor_new ? real_cursor_new(type) : NULL;
}

GdkCursor *gdk_cursor_new_for_display(GdkDisplay *display, int type) {
    GdkCursor *c = named(display, type);
    return c ? c : real_cursor_new_for_display ? real_cursor_new_for_display(display, type) : NULL;
}
