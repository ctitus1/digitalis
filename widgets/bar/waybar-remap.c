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
// reads a theme again only when its name or size changes (which crashed waybar: apply_cursor
// in lib/digitalis/looks.py). So after a mode switch the hand on the mode tab kept the colours of the mode the bar
// had started in, beside a pointer that was right everywhere else. Here those two types come back
// as the named cursors "pointer" and "default": the same shapes, which Hyprland draws from the theme
// it has now. Every other type, and a name GTK can't make a cursor of, goes to the real function.
//
// And it keeps GTK's tooltips off the bar: every module says "tooltip": false (a panel drops from
// the bar instead: widgets/quick), but the tray can't be told: waybar gives each icon its app's
// tooltip text (modules/sni/item.cpp, with no option), so the bar's only tooltips were the tray's.
// A tooltip set through gtkmm here is refused; GTK's own calls inside itself don't come this way.
//
// And it tells a module's scroll command what scrolled: DIGITALIS_SCROLL in the command's
// environment is "wheel" for a mouse wheel's notch, "smooth" for a touchpad or a trackpoint.
// Waybar hands its on-scroll commands nothing about the event, and it sees a wheel's notch as
// smooth scrolling too (GTK 3 drops the notch's own up/down event for a window that takes smooth
// scrolling, as waybar's modules do), so smooth-scrolling-threshold is the same for both: a
// notch is 1.5, a touchpad swipe is dozens of small steps. widgets/bar/ws.sh steps a workspace
// a notch, and one a swipe. Waybar asks for the event's source device itself, just before it
// starts the command (AModule::getScrollDir, for reverse-mouse-scrolling), on the same thread.
// Which swipe a command comes from is DIGITALIS_SCROLL_GESTURE: a touchpad's (or a trackpoint's)
// stream of scrolls ends with a stop event when the fingers lift (wl_pointer.axis_stop, which GTK
// hands on as a scroll of nothing with is_stop set), and the first scroll after a stop starts the
// next gesture: its own id (this waybar's pid and a count). A second swipe straight after the first
// is a new id however soon it comes, and the commands of one swipe, however long, share theirs.
// Nothing on Wayland scrolls on after the fingers lift (no inertia: libinput and Hyprland send none),
// so the stop is the end of what the hand did. But the stop goes to the surface under the pointer
// then, and that may no longer be the bar: a swipe that lands on a GTK 4 window (Ghostty) has the
// pointer handed to that window by widgets/thaw's pulse, 10-16 ms in, and the rest of the swipe and
// its stop go there. With no stop seen, the next swipe kept the old id and every command of it was
// let be. So a scroll that comes GESTURE_GAP_MS after the one before starts a gesture too, stop or
// none: a hand resting mid-swipe (fingers down, still) that long has ended one stroke anyway.
//
// And it keeps the bar's GTK theme. Each mode selects a GTK theme of its own, and IRIDIUM another
// every 15 degrees; GTK 3 parses a theme whole each time the name changes (296 KB), 19-24 ms of the
// bar's main loop every 5 s while IRIDIUM glides (r6-bar), and it can't be told not to from outside:
// GTK_THEME only overrides the name, and every change of the setting still reloads it
// (settings_update_theme), and settings.ini loses to the desktop's settings. An application setting
// wins over the desktop's (settings_update_xsetting), as our GTK 4 panels use (widgets/common/env.py
// panel_theme). So when `digitalis bar` names a theme in DIGITALIS_GTK_THEME (Digitalis-panels: Yaru
// with every colour a mode moves written as a name, palette/gtktheme.py), the bar sets it once, as
// waybar adds its style. The bar's colours sheet defines those names for the mode (waybar.css,
// {{gtk3_panels}}), so what the theme draws, the tray's menus, follows every switch and every
// IRIDIUM degree, in the bar's own reload. Without the variable (a GTK theme of your own) the bar
// follows the desktop's theme as any app does.

#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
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
typedef struct _GdkEvent GdkEvent;
typedef struct _GdkDevice GdkDevice;
enum { GDK_SCROLL = 31, GDK_SOURCE_MOUSE = 0 };  // GdkEventType, GdkInputSource
static GdkDevice *(*real_source_device)(const GdkEvent *);
static int (*event_type)(const GdkEvent *);
static int (*device_source)(GdkDevice *);
static int (*is_scroll_stop)(const GdkEvent *);
// DIGITALIS_SCROLL_GESTURE=<pid>.<count>, in place: put into the environment once, then only its
// digits change (always as many), so no gesture allocates and the table never moves
#define GESTURE "DIGITALIS_SCROLL_GESTURE="
#define GESTURE_GAP_MS 500
static char gesture[sizeof GESTURE + 22] = GESTURE "0000000000.0000000000";
// the theme to keep (DIGITALIS_GTK_THEME, read and taken out of the environment at load), and GTK's
// and GObject's calls to set it
typedef struct _GdkScreen GdkScreen;
typedef struct _GtkStyleProvider GtkStyleProvider;
static char theme[128];
static void (*real_add_provider)(GdkScreen *, GtkStyleProvider *, unsigned);
static void *(*settings_for_screen)(GdkScreen *);
static void (*object_set)(void *, const char *, ...);

__attribute__((constructor)) static void init(void) {
    real_get_version = (uint32_t (*)(struct wl_proxy *))dlsym(RTLD_NEXT, "wl_proxy_get_version");
    get_class = (const char *(*)(struct wl_proxy *))dlsym(RTLD_DEFAULT, "wl_proxy_get_class");
    real_cursor_new = (GdkCursor *(*)(int))dlsym(RTLD_NEXT, "gdk_cursor_new");
    real_cursor_new_for_display = (GdkCursor *(*)(GdkDisplay *, int))dlsym(RTLD_NEXT, "gdk_cursor_new_for_display");
    cursor_from_name = (GdkCursor *(*)(GdkDisplay *, const char *))dlsym(RTLD_DEFAULT, "gdk_cursor_new_from_name");
    default_display = (GdkDisplay *(*)(void))dlsym(RTLD_DEFAULT, "gdk_display_get_default");
    real_source_device = (GdkDevice *(*)(const GdkEvent *))dlsym(RTLD_NEXT, "gdk_event_get_source_device");
    event_type = (int (*)(const GdkEvent *))dlsym(RTLD_DEFAULT, "gdk_event_get_event_type");
    device_source = (int (*)(GdkDevice *))dlsym(RTLD_DEFAULT, "gdk_device_get_source");
    is_scroll_stop = (int (*)(const GdkEvent *))dlsym(RTLD_DEFAULT, "gdk_event_is_scroll_stop_event");
    real_add_provider = (void (*)(GdkScreen *, GtkStyleProvider *, unsigned))dlsym(RTLD_NEXT, "gtk_style_context_add_provider_for_screen");
    settings_for_screen = (void *(*)(GdkScreen *))dlsym(RTLD_DEFAULT, "gtk_settings_get_for_screen");
    object_set = (void (*)(void *, const char *, ...))dlsym(RTLD_DEFAULT, "g_object_set");
    // set now, before waybar starts its threads: later it is only ever overwritten, so the
    // environment's table is never moved under a thread reading it
    setenv("DIGITALIS_SCROLL", "", 0);
    if (is_scroll_stop)
        putenv(gesture);
    const char *run = getenv("XDG_RUNTIME_DIR");
    snprintf(flag, sizeof flag, "%s/digitalis/bar-remap", run ? run : "/nonexistent");

    // the theme to keep is the bar's alone: what it starts (an app from a module's click) follows the desktop's
    const char *keep_theme = getenv("DIGITALIS_GTK_THEME");
    if (keep_theme) {
        snprintf(theme, sizeof theme, "%s", keep_theme);
        unsetenv("DIGITALIS_GTK_THEME");
    }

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

// no tooltips (see the top): what gtkmm's set_tooltip_markup / set_tooltip_text call
typedef struct _GtkWidget GtkWidget;

void gtk_widget_set_tooltip_markup(GtkWidget *widget, const char *markup) {
    (void)widget;
    (void)markup;
}

void gtk_widget_set_tooltip_text(GtkWidget *widget, const char *text) {
    (void)widget;
    (void)text;
}

// what scrolled, and which gesture (see the top): GTK's own calls, for every kind of event, come
// this way too, and more than once for one event, so only a scroll's is looked at, a gesture starts
// only on the first scroll after a stop (or a pause: GESTURE_GAP_MS), and the environment is
// written only when something changed
GdkDevice *gdk_event_get_source_device(const GdkEvent *event) {
    static const char *last = "";
    static int ended = 1;
    static unsigned count;
    static long long at = -GESTURE_GAP_MS - 1;      // the last scroll of the gesture, ms (monotonic)
    GdkDevice *d = real_source_device ? real_source_device(event) : NULL;
    if (d && event && event_type && device_source && event_type(event) == GDK_SCROLL) {
        int wheel = device_source(d) == GDK_SOURCE_MOUSE;
        const char *now = wheel ? "wheel" : "smooth";
        if (strcmp(now, last) != 0) {
            setenv("DIGITALIS_SCROLL", now, 1);
            last = now;
        }
        if (!wheel && is_scroll_stop) {
            if (is_scroll_stop(event)) {
                ended = 1;
            } else {
                struct timespec ts;
                clock_gettime(CLOCK_MONOTONIC, &ts);
                long long ms = ts.tv_sec * 1000LL + ts.tv_nsec / 1000000;
                if (ended || ms - at > GESTURE_GAP_MS) {
                    ended = 0;
                    char id[23];
                    snprintf(id, sizeof id, "%010u.%010u", (unsigned)getpid() % 1000000000u, ++count % 1000000000u);
                    memcpy(gesture + sizeof GESTURE - 1, id, 21);
                }
                at = ms;
            }
        }
    }
    return d;
}

// the theme the bar keeps (see the top): set as waybar first adds its style, on its main thread,
// before any bar is drawn. Waybar adds its style again at each reload: once is enough, the setting
// stays the application's
void gtk_style_context_add_provider_for_screen(GdkScreen *screen, GtkStyleProvider *provider, unsigned priority) {
    static int kept;
    if (!kept && *theme && screen && settings_for_screen && object_set) {
        void *settings = settings_for_screen(screen);
        if (settings)
            object_set(settings, "gtk-theme-name", theme, (char *)NULL);
        kept = 1;
    }
    if (real_add_provider)
        real_add_provider(screen, provider, priority);
}
