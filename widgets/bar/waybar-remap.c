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
// And it keeps a double click from closing what its first half has opened. Waybar runs on-click for
// each press. DIGITALIS_ONCE is ":" for a press within CLICK_AGAIN_MS of the one before, by the same
// button at the same place, else empty. A command that begins with it does nothing then
// (templates/waybar-config.jsonc). GTK asks for a press's source device before the module has it.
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
//
// And it ends each tray menu with Quit where the app's own menu has none (Ubuntu's update notifier),
// or there would be no way to be rid of the icon. Waybar makes a menu with dbusmenu_gtkmenu_new, from
// the app's name on the session bus, and libdbusmenu puts the app's entries in by position, from the
// first: what is appended here stays behind them. An app may fill or change its menu at any time, so
// whether it has a Quit of its own is looked at each time the menu shows, and after each entry that
// comes. `digitalis close --tray NAME` (lib/digitalis/closing.py) does the quitting. An app that hides
// entries leaves the lines around them, so a line that parts nothing gets the class "spare", which
// waybar-style.css gives no room. CSS alone can't tell: GTK 3 has a menu's nodes in the order they came.
//
// And it shows the tray while an icon in it shows, and only then. Waybar hides the icon of an app with
// nothing to say (its status is "Passive"), but looks at the tray itself only when an icon comes or
// goes, which is before it knows the status: the tray stayed as a gap with a line, and one that was
// hidden stayed so when an icon in it had something to say. (modules/sni/tray.cpp, 0.15)

#define _GNU_SOURCE
#include <dlfcn.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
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
enum { GDK_BUTTON_PRESS = 4, GDK_SCROLL = 31, GDK_SOURCE_MOUSE = 0 };  // GdkEventType, GdkInputSource
static GdkDevice *(*real_source_device)(const GdkEvent *);
static int (*event_type)(const GdkEvent *);
static int (*device_source)(GdkDevice *);
static int (*is_scroll_stop)(const GdkEvent *);
static uint32_t (*event_time)(const GdkEvent *);
static int (*event_button)(const GdkEvent *, unsigned *);
static int (*event_place)(const GdkEvent *, double *, double *);
#define CLICK_AGAIN_MS 400
#define CLICK_REACH 6                             // px
// DIGITALIS_SCROLL_GESTURE=<pid>.<count>, in place: put into the environment once, then only its
// digits change (always as many), so no gesture allocates and the table never moves
#define GESTURE "DIGITALIS_SCROLL_GESTURE="
#define GESTURE_GAP_MS 500
static char gesture[sizeof GESTURE + 22] = GESTURE "0000000000.0000000000";
// the theme to keep (DIGITALIS_GTK_THEME, read and taken out of the environment at load), and GTK's
// and GObject's calls to set it
typedef struct _GtkWidget GtkWidget;
typedef struct _GdkScreen GdkScreen;
typedef struct _GtkStyleProvider GtkStyleProvider;
static char theme[128];
static void (*real_add_provider)(GdkScreen *, GtkStyleProvider *, unsigned);
static void *(*settings_for_screen)(GdkScreen *);
static void (*object_set)(void *, const char *, ...);
// for the Quit in a tray menu: libdbusmenu's, GTK's and GLib's (a GtkWidget is a void * here)
typedef struct _GList { void *data; struct _GList *next, *prev; } GList;
static void *(*real_menu_new)(char *, char *);
static void *(*item_with_label)(const char *);
static void *(*separator_new)(void);
static const char *(*item_label)(void *);
static unsigned long (*item_type)(void), (*separator_type)(void);
static void *(*style_of)(void *);
static void (*class_add)(void *, const char *), (*class_remove)(void *, const char *);
static int (*is_a)(void *, unsigned long);
static void (*menu_append)(void *, void *);
static GList *(*children_of)(void *);
static void (*list_free)(GList *);
static int (*is_visible)(void *);
static unsigned long (*signal_connect)(void *, const char *, void (*)(void), void *, void (*)(void), int);
static void *(*object_get)(void *, const char *);
static void (*object_keep)(void *, const char *, void *, void (*)(void *));
static void (*real_set_visible)(GtkWidget *, int);
static GtkWidget *(*parent_of)(GtkWidget *);
static GtkWidget *(*child_of)(GtkWidget *);
static const char *(*name_of)(GtkWidget *);
static unsigned long (*bin_type)(void);
static void *(*object_ref)(void *);
static void (*object_unref)(void *);
static unsigned (*idle_add)(int, int (*)(void *), void *, void (*)(void *));
static int (*spawn)(const char *, char **, char **, int, void (*)(void *), void *, int *, void **);
enum { G_SPAWN_QUIET = 1 << 3 | 1 << 4 };       // GSpawnFlags: output and errors go to /dev/null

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
    event_time = (uint32_t (*)(const GdkEvent *))dlsym(RTLD_DEFAULT, "gdk_event_get_time");
    event_button = (int (*)(const GdkEvent *, unsigned *))dlsym(RTLD_DEFAULT, "gdk_event_get_button");
    event_place = (int (*)(const GdkEvent *, double *, double *))dlsym(RTLD_DEFAULT, "gdk_event_get_root_coords");
    real_add_provider = (void (*)(GdkScreen *, GtkStyleProvider *, unsigned))dlsym(RTLD_NEXT, "gtk_style_context_add_provider_for_screen");
    settings_for_screen = (void *(*)(GdkScreen *))dlsym(RTLD_DEFAULT, "gtk_settings_get_for_screen");
    object_set = (void (*)(void *, const char *, ...))dlsym(RTLD_DEFAULT, "g_object_set");
    real_menu_new = (void *(*)(char *, char *))dlsym(RTLD_NEXT, "dbusmenu_gtkmenu_new");
    item_with_label = (void *(*)(const char *))dlsym(RTLD_DEFAULT, "gtk_menu_item_new_with_label");
    separator_new = (void *(*)(void))dlsym(RTLD_DEFAULT, "gtk_separator_menu_item_new");
    item_label = (const char *(*)(void *))dlsym(RTLD_DEFAULT, "gtk_menu_item_get_label");
    item_type = (unsigned long (*)(void))dlsym(RTLD_DEFAULT, "gtk_menu_item_get_type");
    separator_type = (unsigned long (*)(void))dlsym(RTLD_DEFAULT, "gtk_separator_menu_item_get_type");
    style_of = (void *(*)(void *))dlsym(RTLD_DEFAULT, "gtk_widget_get_style_context");
    class_add = (void (*)(void *, const char *))dlsym(RTLD_DEFAULT, "gtk_style_context_add_class");
    class_remove = (void (*)(void *, const char *))dlsym(RTLD_DEFAULT, "gtk_style_context_remove_class");
    is_a = (int (*)(void *, unsigned long))dlsym(RTLD_DEFAULT, "g_type_check_instance_is_a");
    menu_append = (void (*)(void *, void *))dlsym(RTLD_DEFAULT, "gtk_menu_shell_append");
    children_of = (GList *(*)(void *))dlsym(RTLD_DEFAULT, "gtk_container_get_children");
    list_free = (void (*)(GList *))dlsym(RTLD_DEFAULT, "g_list_free");
    is_visible = (int (*)(void *))dlsym(RTLD_DEFAULT, "gtk_widget_get_visible");
    signal_connect = (unsigned long (*)(void *, const char *, void (*)(void), void *, void (*)(void), int))dlsym(RTLD_DEFAULT, "g_signal_connect_data");
    object_get = (void *(*)(void *, const char *))dlsym(RTLD_DEFAULT, "g_object_get_data");
    object_keep = (void (*)(void *, const char *, void *, void (*)(void *)))dlsym(RTLD_DEFAULT, "g_object_set_data_full");
    real_set_visible = (void (*)(GtkWidget *, int))dlsym(RTLD_NEXT, "gtk_widget_set_visible");
    parent_of = (GtkWidget *(*)(GtkWidget *))dlsym(RTLD_DEFAULT, "gtk_widget_get_parent");
    child_of = (GtkWidget *(*)(GtkWidget *))dlsym(RTLD_DEFAULT, "gtk_bin_get_child");
    name_of = (const char *(*)(GtkWidget *))dlsym(RTLD_DEFAULT, "gtk_widget_get_name");
    bin_type = (unsigned long (*)(void))dlsym(RTLD_DEFAULT, "gtk_bin_get_type");
    object_ref = (void *(*)(void *))dlsym(RTLD_DEFAULT, "g_object_ref");
    object_unref = (void (*)(void *))dlsym(RTLD_DEFAULT, "g_object_unref");
    idle_add = (unsigned (*)(int, int (*)(void *), void *, void (*)(void *)))dlsym(RTLD_DEFAULT, "g_idle_add_full");
    spawn = (int (*)(const char *, char **, char **, int, void (*)(void *), void *, int *, void **))dlsym(RTLD_DEFAULT, "g_spawn_async");
    // set now, before waybar starts its threads: later it is only ever overwritten, so the
    // environment's table is never moved under a thread reading it
    setenv("DIGITALIS_SCROLL", "", 0);
    setenv("DIGITALIS_ONCE", "", 1);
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

void gtk_widget_set_tooltip_markup(GtkWidget *widget, const char *markup) {
    (void)widget;
    (void)markup;
}

void gtk_widget_set_tooltip_text(GtkWidget *widget, const char *text) {
    (void)widget;
    (void)text;
}

// whether this press is the second of a double click (see the top). It comes this way more than once
static void pressed(const GdkEvent *event) {
    static uint32_t last;
    static unsigned button;
    static double x, y;
    uint32_t at = event_time(event);
    unsigned b = 0;
    double px = 0, py = 0;
    if (at == last && button)
        return;
    event_button(event, &b);
    event_place(event, &px, &py);
    double dx = px - x, dy = py - y;
    int again = b == button && at - last < CLICK_AGAIN_MS && dx * dx + dy * dy <= CLICK_REACH * CLICK_REACH;
    setenv("DIGITALIS_ONCE", again ? ":" : "", 1);
    last = at, button = b, x = px, y = py;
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
    if (event && event_type && event_time && event_button && event_place && event_type(event) == GDK_BUTTON_PRESS)
        pressed(event);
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

// the tray's box, if `w` is that or the event box around it, else NULL. Waybar names the box "tray"
static GtkWidget *tray_box(GtkWidget *w) {
    if (is_a(w, bin_type()))
        w = child_of(w);
    const char *name = w ? name_of(w) : NULL;
    return name && strcmp(name, "tray") == 0 ? w : NULL;
}

// what gtkmm's set_visible calls: for an icon in the tray, and for the tray (see the top)
void gtk_widget_set_visible(GtkWidget *widget, int visible) {
    if (!real_set_visible)
        return;
    if (!widget || !parent_of || !child_of || !name_of || !bin_type || !is_a || !children_of || !list_free || !is_visible) {
        real_set_visible(widget, visible);
        return;
    }
    GtkWidget *up = parent_of(widget), *box = tray_box(widget);
    if (!box) {
        real_set_visible(widget, visible);
        box = up ? tray_box(up) : NULL;
        widget = box ? parent_of(box) : NULL;
        if (!widget)
            return;
    }
    int any = 0;
    GList *icons = children_of(box);
    for (GList *l = icons; l; l = l->next)
        any |= is_visible(l->data);
    list_free(icons);
    real_set_visible(widget, any);
}

// Quit in a tray menu (see the top). A menu has "digitalis-line" and "digitalis-quit", its last two
// entries, and the latter "digitalis-name", the app's name on the bus
static int says_quit(const char *label) {
    char plain[8] = "";
    size_t n = 0;
    for (; label && *label && n < sizeof plain - 1; label++)
        if (*label != '_')                       // it marks the letter to press
            plain[n++] = *label;
    // the word alone, or with the app's name behind it. As tray_quit in lib/digitalis/closing.py
    return (strncasecmp(plain, "quit", 4) == 0 || strncasecmp(plain, "exit", 4) == 0) && !((plain[4] | 32) >= 'a' && (plain[4] | 32) <= 'z');
}

static void tidy(void *menu) {
    void *line = object_get(menu, "digitalis-line"), *quit = object_get(menu, "digitalis-quit");
    int has = 0;
    GList *all = children_of(menu);
    for (GList *l = all; l; l = l->next)
        if (l->data != line && l->data != quit && is_visible(l->data) && is_a(l->data, item_type()))
            has |= says_quit(item_label(l->data));
    real_set_visible(line, !has);
    real_set_visible(quit, !has);
    // a line needs an entry above it since the last line, and one below
    void *open = NULL;
    int entry = 0;
    for (GList *l = all; l; l = l->next) {
        if (!is_visible(l->data))
            continue;
        if (!is_a(l->data, separator_type())) {
            if (open)
                class_remove(style_of(open), "spare");
            open = NULL;
            entry = 1;
            continue;
        }
        class_add(style_of(l->data), "spare");
        if (entry)
            open = l->data;
        entry = 0;
    }
    list_free(all);
}

static void menu_shows(void *menu, void *data) {
    (void)data;
    tidy(menu);
}

static int entries_came(void *menu) {
    object_keep(menu, "digitalis-soon", NULL, NULL);
    tidy(menu);
    return 0;                                    // G_SOURCE_REMOVE
}

// libdbusmenu appends an entry and only then moves it to its place, so look when it is done
static void entry_comes(void *menu, void *entry, int position, void *data) {
    (void)entry;
    (void)position;
    (void)data;
    if (object_get(menu, "digitalis-soon"))
        return;
    object_keep(menu, "digitalis-soon", menu, NULL);
    idle_add(0, entries_came, object_ref(menu), object_unref);        // 0: ahead of the drawing
}

static void quit_clicked(void *item, void *data) {
    (void)data;
    char program[512];
    const char *home = getenv("HOME");
    snprintf(program, sizeof program, "%s/.local/bin/digitalis", home ? home : "");
    char *argv[] = {program, "close", "--tray", object_get(item, "digitalis-name"), NULL};
    spawn(NULL, argv, NULL, G_SPAWN_QUIET, NULL, NULL, NULL, NULL);
}

void *dbusmenu_gtkmenu_new(char *name, char *path) {
    void *menu = real_menu_new ? real_menu_new(name, path) : NULL;
    if (!menu || !name || !item_with_label || !separator_new || !item_label || !item_type || !separator_type || !style_of || !class_add
        || !class_remove || !is_a || !menu_append || !children_of || !list_free
        || !is_visible || !real_set_visible || !signal_connect || !object_get || !object_keep || !object_ref || !object_unref || !idle_add || !spawn)
        return menu;
    void *line = separator_new(), *quit = item_with_label("Quit");
    object_keep(menu, "digitalis-line", object_ref(line), object_unref);
    object_keep(menu, "digitalis-quit", object_ref(quit), object_unref);
    object_keep(quit, "digitalis-name", strdup(name), free);
    menu_append(menu, line);
    menu_append(menu, quit);
    signal_connect(quit, "activate", (void (*)(void))quit_clicked, NULL, NULL, 0);
    signal_connect(menu, "map", (void (*)(void))menu_shows, NULL, NULL, 0);
    signal_connect(menu, "insert", (void (*)(void))entry_comes, NULL, NULL, 0);
    return menu;
}
