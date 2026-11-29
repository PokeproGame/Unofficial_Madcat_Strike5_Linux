/*
 * strike5_eye.c — Module E.Y.E. du Mad Catz S.T.R.I.K.E.5 (0738:1108).
 *
 * Version système du daemon Python (strike5_eye.py), sans dépendance Python,
 * Pillow ni libusb : accès direct usbfs + hidraw, rendu par bitmaps générés
 * dans eye_assets.h (voir gen_assets.py).
 *
 *   gcc -O2 -o strike5-eye strike5_eye.c
 *
 * Licence d'usage : personnel / reverse engineering.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/usbdevice_fs.h>
#include <math.h>
#include <poll.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <time.h>
#include <unistd.h>

#include "eye_assets.h"

#define W 96
#define H 96
#define VID 0x0738
#define PID 0x1108
#define IFACE 2
#define EP_OUT 0x04

#define REQ_OUT 0x91
#define IDX_UPDATE 0x0075
#define IDX_BRIGHTNESS 0x00B8

static const char *MODES[9] = {
    "APP", "VOL", "MIC", "LED", "T10", "T30", "T60", "STOP", "CLOCK"
};
static const int TIMER_SEC[3] = {10, 30, 60};

static int timer_index(const char *m)
{
    if (!strcmp(m, "T10")) return 0;
    if (!strcmp(m, "T30")) return 1;
    if (!strcmp(m, "T60")) return 2;
    return -1;
}

static uint16_t col_white, col_cyan, col_green, col_yellow, col_track;
static uint16_t col_red, col_gblue, col_black;

typedef struct {
    char name[32];
    char cmd[160];
    char icon[24];
} App;

#define MAX_APPS 12
static App apps[MAX_APPS];
static int app_count = 0;

typedef struct {
    int mode;
    int volume, mic, led;
    int app_index;
    double timers[3];
    int timer_running[3];
    double sw_start;      /* epoch monotone si en cours, sinon -1 */
    double sw_elapsed;
    double launch_flash_until;  /* confirmation visuelle après lancement */
} State;

static uint16_t fb[W * H];
static volatile int running = 1;

/* ------------------------------------------------------------------ */
/* Couleurs / dessin                                                    */
/* ------------------------------------------------------------------ */

static inline uint16_t rgb565(int r, int g, int b)
{
    return (uint16_t)(((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3));
}

static void clear_fb(uint16_t c)
{
    for (int i = 0; i < W * H; i++)
        fb[i] = c;
}

static void put_px(int x, int y, uint16_t c)
{
    if (x >= 0 && x < W && y >= 0 && y < H)
        fb[y * W + x] = c;
}

/* Anneau épais. angle 0 = midi, sens horaire. */
static void ring(int rin, int rout, double a0, double a1, uint16_t c)
{
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            double dx = x - (W - 1) / 2.0;
            double dy = (H - 1) / 2.0 - y;
            double r = sqrt(dx * dx + dy * dy);
            if (r < rin || r > rout)
                continue;
            double a = atan2(dx, dy) * 180.0 / M_PI;
            if (a < 0) a += 360.0;
            /* le 9e segment depasse 360° : on boucle l'angle. */
            if ((a >= a0 && a <= a1) || (a1 > 360.0 && a + 360.0 <= a1))
                put_px(x, y, c);
        }
    }
}

static int glyph_index(char ch)
{
    const char *p = strchr(GLYPH_CHARS, ch);
    return p ? (int)(p - GLYPH_CHARS) : -1;
}

static void blit_glyph(int idx, int x, int y, int scale, uint16_t c)
{
    if (idx < 0) return;
    for (int row = 0; row < GLYPH_H; row++) {
        uint16_t w = glyph_bits[idx][row];
        for (int col = 0; col < GLYPH_W; col++) {
            if (!(w & (1u << col))) continue;
            for (int sy = 0; sy < scale; sy++)
                for (int sx = 0; sx < scale; sx++)
                    put_px(x + col * scale + sx, y + row * scale + sy, c);
        }
    }
}

static void text_center(const char *s, int cy, int scale, uint16_t c)
{
    int len = (int)strlen(s);
    int w = len * GLYPH_W * scale;
    int x = (W - w) / 2;
    int y = cy - (GLYPH_H * scale) / 2;
    for (int i = 0; i < len; i++)
        blit_glyph(glyph_index(toupper((unsigned char)s[i])), x + i * GLYPH_W * scale, y, scale, c);
}

static int icon_index(const char *name)
{
    for (int i = 0; i < (int)(sizeof(icon_names) / sizeof(icon_names[0])); i++)
        if (!strcmp(icon_names[i], name)) return i;
    return -1;
}

static void blit_icon(const char *name, int cx, int cy)
{
    int idx = icon_index(name);
    if (idx < 0) return;
    int x0 = cx - ICON_W / 2, y0 = cy - ICON_H / 2;
    for (int y = 0; y < ICON_H; y++)
        for (int x = 0; x < ICON_W; x++)
            put_px(x0 + x, y0 + y, icon_bits[idx][y * ICON_W + x]);
}

/* ------------------------------------------------------------------ */
/* USB                                                                 */
/* ------------------------------------------------------------------ */

static int read_hex_file(const char *path, int *out)
{
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int ok = fscanf(f, "%x", out) == 1;
    fclose(f);
    return ok ? 0 : -1;
}

/* busnum/devnum sont décimaux dans sysfs (contrairement à idVendor/idProduct). */
static int read_dec_file(const char *path, int *out)
{
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int ok = fscanf(f, "%d", out) == 1;
    fclose(f);
    return ok ? 0 : -1;
}

static int find_usb_node(char *node, size_t n)
{
    DIR *d = opendir("/sys/bus/usb/devices");
    if (!d) return -1;
    struct dirent *e;
    while ((e = readdir(d))) {
        if (e->d_name[0] == '.') continue;
        char base[512];
        snprintf(base, sizeof(base), "/sys/bus/usb/devices/%s", e->d_name);
        char p[600];
        int vid, pid, bus, dev;
        snprintf(p, sizeof(p), "%s/idVendor", base);
        if (read_hex_file(p, &vid)) continue;
        snprintf(p, sizeof(p), "%s/idProduct", base);
        if (read_hex_file(p, &pid)) continue;
        if (vid != VID || pid != PID) continue;
        snprintf(p, sizeof(p), "%s/busnum", base);
        if (read_dec_file(p, &bus)) continue;
        snprintf(p, sizeof(p), "%s/devnum", base);
        if (read_dec_file(p, &dev)) continue;
        snprintf(node, n, "/dev/bus/usb/%03d/%03d", bus, dev);
        if (access(node, F_OK)) continue;   /* noeud déjà obsolète */
        closedir(d);
        return 0;
    }
    closedir(d);
    return -1;
}

static int oled_open(void)
{
    char node[128];
    if (find_usb_node(node, sizeof(node))) {
        fprintf(stderr, "clavier 0738:1108 introuvable\n");
        return -1;
    }
    int fd = open(node, O_RDWR);
    if (fd < 0) {
        perror(node);
        return -1;
    }
    unsigned int iface = IFACE;
    if (ioctl(fd, USBDEVFS_CLAIMINTERFACE, &iface) < 0) {
        perror("USBDEVFS_CLAIMINTERFACE");
        close(fd);
        return -1;
    }
    return fd;
}

static int ctrl_out(int fd, uint8_t request, uint16_t value, uint16_t index)
{
    struct usbdevfs_ctrltransfer t;
    memset(&t, 0, sizeof(t));
    t.bRequestType = 0x40;
    t.bRequest = request;
    t.wValue = value;
    t.wIndex = index;
    t.wLength = 0;
    t.timeout = 1000;
    return ioctl(fd, USBDEVFS_CONTROL, &t);
}

static int bulk_out(int fd, uint8_t *data, int len)
{
    struct usbdevfs_bulktransfer t;
    memset(&t, 0, sizeof(t));
    t.ep = EP_OUT;
    t.len = (unsigned int)len;
    t.timeout = 5000;
    t.data = data;
    return ioctl(fd, USBDEVFS_BULK, &t);
}

static int send_frame(int fd)
{
    static uint8_t buf[W * H * 2];
    if (ctrl_out(fd, REQ_OUT, 0x0000, IDX_UPDATE) < 0) return -1;
    for (int y = H - 1; y >= 0; y--)
        memcpy(buf + (H - 1 - y) * W * 2, &fb[y * W], W * 2);
    return bulk_out(fd, buf, W * H * 2);
}

/* ------------------------------------------------------------------ */
/* HID                                                                  */
/* ------------------------------------------------------------------ */

static int open_hids(int *fds)
{
    int n = 0;
    for (int i = 0; i < 16 && n < 8; i++) {
        char path[64], sysp[160], p[220];
        snprintf(path, sizeof(path), "/dev/hidraw%d", i);
        /* le noeud device est une interface HID : VID/PID sont sur le
         * peripherique USB parent (device/../..). */
        snprintf(sysp, sizeof(sysp), "/sys/class/hidraw/hidraw%d/device/../..", i);
        int vid, pid;
        snprintf(p, sizeof(p), "%s/idVendor", sysp);
        if (read_hex_file(p, &vid)) continue;
        snprintf(p, sizeof(p), "%s/idProduct", sysp);
        if (read_hex_file(p, &pid)) continue;
        if (vid != VID || pid != PID) continue;
        int fd = open(path, O_RDONLY | O_NONBLOCK);
        if (fd >= 0) fds[n++] = fd;
    }
    return n;
}

/* ------------------------------------------------------------------ */
/* Configuration / actions                                              */
/* ------------------------------------------------------------------ */

static void apps_default(void)
{
    static const char *def[][3] = {
        {"Lutris", "lutris", "lutris"},
        {"Brave", "brave", "brave"},
        {"Discord", "discord", "discord"},
        {"Thunderbird", "thunderbird", "thunderbird"},
        {"Terminal", "konsole", "terminal"},
        {"Gemini", "gemini-desktop", "gemini"},
        {"Goose", "goose", "goose"},
    };
    app_count = (int)(sizeof(def) / sizeof(def[0]));
    for (int i = 0; i < app_count; i++) {
        snprintf(apps[i].name, sizeof(apps[i].name), "%s", def[i][0]);
        snprintf(apps[i].cmd, sizeof(apps[i].cmd), "%s", def[i][1]);
        snprintf(apps[i].icon, sizeof(apps[i].icon), "%s", def[i][2]);
    }
}

static void apps_load(const char *path)
{
    apps_default();
    FILE *f = fopen(path, "r");
    if (!f) return;
    int n = 0;
    char line[256];
    while (fgets(line, sizeof(line), f) && n < MAX_APPS) {
        char *a = strtok(line, "\t\n");
        char *b = strtok(NULL, "\t\n");
        char *c = strtok(NULL, "\t\n");
        if (!a || !b || !c) continue;
        snprintf(apps[n].name, sizeof(apps[n].name), "%s", a);
        snprintf(apps[n].cmd, sizeof(apps[n].cmd), "%s", b);
        snprintf(apps[n].icon, sizeof(apps[n].icon), "%s", c);
        n++;
    }
    fclose(f);
    if (n > 0) app_count = n;
}

static void run_cmd(const char *cmd)
{
    if (fork() == 0) {
        setsid();
        execl("/bin/sh", "sh", "-c", cmd, (char *)NULL);
        _exit(127);
    }
}

static void apply_audio(State *s, int mic)
{
    char cmd[256];
    const char *target = mic ? "@DEFAULT_AUDIO_SOURCE@" : "@DEFAULT_AUDIO_SINK@";
    if (access("/snap/bin/wpctl", X_OK) == 0 || access("/usr/bin/wpctl", X_OK) == 0)
        snprintf(cmd, sizeof(cmd), "wpctl set-volume %s %d%%", target, mic ? s->mic : s->volume);
    else
        snprintf(cmd, sizeof(cmd), "pactl set-%s-volume %s %d%%",
                 mic ? "source" : "sink", mic ? "@DEFAULT_SOURCE@" : "@DEFAULT_SINK@",
                 mic ? s->mic : s->volume);
    run_cmd(cmd);
}

static void apply_brightness(int fd, State *s)
{
    ctrl_out(fd, REQ_OUT, (uint16_t)(s->led * 63 / 100), IDX_BRIGHTNESS);
}

static double clock_gettime_monotonic(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

static void handle_action(State *s, int fd, const char *action)
{
    const char *m = MODES[s->mode];
    if (!strcmp(action, "next")) {
        s->mode = (s->mode + 1) % 9;
    } else if (!strcmp(action, "prev")) {
        s->mode = (s->mode + 8) % 9;
    } else if (!strcmp(action, "right") || !strcmp(action, "left")) {
        int d = !strcmp(action, "right") ? 5 : -5;
        if (!strcmp(m, "VOL")) {
            s->volume = (s->volume + d < 0) ? 0 : (s->volume + d > 100 ? 100 : s->volume + d);
            apply_audio(s, 0);
        } else if (!strcmp(m, "MIC")) {
            s->mic = (s->mic + d < 0) ? 0 : (s->mic + d > 100 ? 100 : s->mic + d);
            apply_audio(s, 1);
        } else if (!strcmp(m, "LED")) {
            s->led = (s->led + d < 0) ? 0 : (s->led + d > 100 ? 100 : s->led + d);
            apply_brightness(fd, s);
        } else if (!strcmp(m, "APP")) {
            s->app_index = (s->app_index + (d > 0 ? 1 : app_count - 1)) % app_count;
        }
    } else if (!strcmp(action, "up")) {
        if (!strcmp(m, "STOP")) {
            if (s->sw_start < 0) s->sw_start = clock_gettime_monotonic();
            else {
                s->sw_elapsed += clock_gettime_monotonic() - s->sw_start;
                s->sw_start = -1;
            }
        } else if (timer_index(m) >= 0) {
            int t = timer_index(m);
            s->timer_running[t] = !s->timer_running[t];
        } else if (!strcmp(m, "APP")) {
            fprintf(stderr, "Lancement app : %s (%s)\n",
                    apps[s->app_index].name, apps[s->app_index].cmd);
            s->launch_flash_until = clock_gettime_monotonic() + 1.0;
            run_cmd(apps[s->app_index].cmd);
        }
    } else if (!strcmp(action, "down")) {
        if (!strcmp(m, "STOP")) {
            s->sw_start = -1;
            s->sw_elapsed = 0;
        } else if (timer_index(m) >= 0) {
            int t = timer_index(m);
            s->timer_running[t] = 0;
            s->timers[t] = TIMER_SEC[t];
        }
    }
}

/* ------------------------------------------------------------------ */
/* Rendu                                                                */
/* ------------------------------------------------------------------ */

static void render(State *s, time_t now)
{
    clear_fb(col_black);

    /* Cercle extérieur : 9 segments, 35°, pas de 40°, décalage +23°. */
    for (int i = 0; i < 9; i++) {
        double a = 23 + i * 40;
        ring(43, 47, a, a + 35, i == s->mode ? col_green : col_white);
    }

    /* Jauge du second cercle. */
    double gauge = 0;
    uint16_t gcol = col_cyan;
    const char *m = MODES[s->mode];
    if (!strcmp(m, "CLOCK")) {
        struct tm tm;
        localtime_r(&now, &tm);
        gauge = (tm.tm_sec + 1) / 60.0;
    } else if (!strcmp(m, "STOP")) {
        double e = s->sw_elapsed + (s->sw_start >= 0 ? clock_gettime_monotonic() - s->sw_start : 0);
        gauge = fmod(e, 60.0) / 60.0;
    } else if (timer_index(m) >= 0) {
        int t = timer_index(m);
        gauge = s->timers[t] / TIMER_SEC[t];
        gcol = t == 0 ? col_red : (t == 1 ? col_green : col_gblue);
    } else if (!strcmp(m, "VOL") || !strcmp(m, "MIC") || !strcmp(m, "LED")) {
        int v = !strcmp(m, "VOL") ? s->volume : (!strcmp(m, "MIC") ? s->mic : s->led);
        gauge = v / 100.0;
    } else {
        gauge = (s->app_index + 1) / (double)app_count;
        gcol = col_green;
    }
    ring(37, 40, 0, 359.9, col_track);
    if (gauge > 0) ring(37, 40, 0, fmax(0.2, gauge * 360), gcol);

    /* Contenu central. */
    char buf[32];
    if (!strcmp(m, "CLOCK")) {
        struct tm tm;
        localtime_r(&now, &tm);
        snprintf(buf, sizeof(buf), "%02d", tm.tm_hour);
        text_center(buf, 32, 2, col_white);
        snprintf(buf, sizeof(buf), "%02d", tm.tm_min);
        text_center(buf, 66, 2, col_yellow);
    } else if (!strcmp(m, "STOP")) {
        double e = s->sw_elapsed + (s->sw_start >= 0 ? clock_gettime_monotonic() - s->sw_start : 0);
        int sec = (int)e;
        snprintf(buf, sizeof(buf), "%d:%02d", sec / 60, sec % 60);
        text_center(buf, 48, 1, col_white);
    } else if (timer_index(m) >= 0) {
        int t = timer_index(m);
        int sec = (int)ceil(s->timers[t]);
        snprintf(buf, sizeof(buf), "%02d", sec / 60);
        text_center(buf, 32, 2, gcol);
        snprintf(buf, sizeof(buf), "%02d", sec % 60);
        text_center(buf, 66, 2, gcol);
    } else if (!strcmp(m, "VOL") || !strcmp(m, "MIC") || !strcmp(m, "LED")) {
        blit_icon(!strcmp(m, "VOL") ? "volume" : (!strcmp(m, "MIC") ? "mic" : "light"), 48, 28);
        snprintf(buf, sizeof(buf), "%d", !strcmp(m, "VOL") ? s->volume : (!strcmp(m, "MIC") ? s->mic : s->led));
        text_center(buf, 64, 2, col_white);
    } else {
        App *a = &apps[s->app_index % app_count];
        blit_icon(a->icon, 48, 25);
        snprintf(buf, sizeof(buf), "%d/%d", s->app_index + 1, app_count);
        text_center(buf, 47, 1, col_white);
        char name[9];
        snprintf(name, sizeof(name), "%.*s", 8, a->name);
        text_center(name, 64, 1, col_green);
        text_center("OK", 80, 1,
                    clock_gettime_monotonic() < s->launch_flash_until ? col_green : col_cyan);
    }
}

/* ------------------------------------------------------------------ */
/* Boucle                                                               */
/* ------------------------------------------------------------------ */

static void on_stop(int sig) { (void)sig; running = 0; }

static void write_ppm(const char *path)
{
    FILE *f = fopen(path, "wb");
    if (!f) { perror(path); return; }
    fprintf(f, "P6\n%d %d\n255\n", W, H);
    for (int y = 0; y < H; y++) {
        for (int x = 0; x < W; x++) {
            uint16_t v = fb[y * W + x];
            int r = (v >> 11) & 31, g = (v >> 5) & 63, b = v & 31;
            fputc(r * 255 / 31, f);
            fputc(g * 255 / 63, f);
            fputc(b * 255 / 31, f);
        }
    }
    fclose(f);
}

static int check_access(void)
{
    int ok = 1;
    char node[128];
    if (find_usb_node(node, sizeof(node))) {
        printf("OLED   : clavier 0738:1108 introuvable\n");
        ok = 0;
    } else {
        int writable = access(node, W_OK) == 0;
        printf("OLED   %s : %s\n", node, writable ? "OK (écriture)" : "REFUSÉ");
        ok &= writable;
    }
    int found = 0;
    for (int i = 0; i < 16; i++) {
        char path[64], sysp[160], p[220];
        snprintf(path, sizeof(path), "/dev/hidraw%d", i);
        snprintf(sysp, sizeof(sysp), "/sys/class/hidraw/hidraw%d/device/../..", i);
        int vid, pid;
        snprintf(p, sizeof(p), "%s/idVendor", sysp);
        if (read_hex_file(p, &vid)) continue;
        snprintf(p, sizeof(p), "%s/idProduct", sysp);
        if (read_hex_file(p, &pid)) continue;
        if (vid != VID || pid != PID) continue;
        found = 1;
        int readable = access(path, R_OK) == 0;
        printf("Boutons %s : %s\n", path, readable ? "OK (lecture)" : "REFUSÉ");
        ok &= readable;
    }
    if (!found) {
        printf("Boutons : aucun hidraw visible du clavier\n");
        ok = 0;
    }
    printf("Résultat : %s\n", ok ? "OK" : "INCOMPLET — relancer install-eye-c.sh avec sudo");
    return ok ? 0 : 1;
}

int main(int argc, char **argv)
{
    int dry = 0;
    const char *snapshot = NULL;
    const char *initial_mode = NULL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--dry-run")) dry = 1;
        if (!strcmp(argv[i], "--check")) return check_access();
        if (!strcmp(argv[i], "--snapshot") && i + 1 < argc) snapshot = argv[++i];
        if (!strcmp(argv[i], "--mode") && i + 1 < argc) initial_mode = argv[++i];
    }

    col_white = rgb565(240, 240, 245);
    col_cyan = rgb565(0, 210, 255);
    col_green = rgb565(0, 230, 60);
    col_yellow = rgb565(255, 190, 40);
    col_track = rgb565(40, 40, 48);
    col_red = rgb565(255, 60, 60);
    col_gblue = rgb565(60, 120, 255);
    col_black = rgb565(0, 0, 0);

    char app_path[512];
    const char *home = getenv("HOME");
    if (home)
        snprintf(app_path, sizeof(app_path), "%s/.config/strike5-eye/apps.tsv", home);
    else
        snprintf(app_path, sizeof(app_path), "apps.tsv");
    apps_load(app_path);

    State s;
    memset(&s, 0, sizeof(s));
    s.mode = 8;
    if (initial_mode)
        for (int i = 0; i < 9; i++)
            if (!strcmp(initial_mode, MODES[i])) s.mode = i;
    s.volume = s.mic = 50;
    s.led = 100;
    s.sw_start = -1;
    s.launch_flash_until = 0;
    for (int i = 0; i < 3; i++) s.timers[i] = TIMER_SEC[i];

    if (snapshot) {
        render(&s, time(NULL));
        write_ppm(snapshot);
        printf("Snapshot écrit : %s\n", snapshot);
        return 0;
    }

    int fd = oled_open();
    if (fd < 0) return 1;
    if (!dry) apply_brightness(fd, &s);

    int hids[8];
    int nh = open_hids(hids);
    struct pollfd pfds[8];
    uint32_t last[8] = {0};
    for (int i = 0; i < nh; i++) {
        pfds[i].fd = hids[i];
        pfds[i].events = POLLIN;
    }
    fprintf(stderr, "E.Y.E. C demarré : OLED fd=%d, hidraw=%d\n", fd, nh);

    signal(SIGINT, on_stop);
    signal(SIGTERM, on_stop);

    static const char *actions[6] = {"next", "prev", "up", "down", "right", "left"};
    struct timespec prev, now;
    clock_gettime(CLOCK_MONOTONIC, &prev);
    int rc = 0;

    while (running) {
        int r = poll(pfds, (nfds_t)nh, 50);
        if (r > 0) {
            for (int i = 0; i < nh; i++) {
                if (!(pfds[i].revents & POLLIN)) continue;
                uint8_t data[64];
                ssize_t n = read(hids[i], data, sizeof(data));
                if (n >= 5 && data[0] == 2) {
                    uint32_t bits = data[1] | (data[2] << 8) | (data[3] << 16) | ((uint32_t)data[4] << 24);
                    for (int b = 0; b < 6; b++) {
                        int bit = 14 + b;
                        if ((bits & (1u << bit)) && !(last[i] & (1u << bit))) {
                            fprintf(stderr, "Bouton %s (bit %d)\n", actions[b], bit);
                            handle_action(&s, fd, actions[b]);
                        }
                    }
                    last[i] = bits;
                }
            }
        }

        clock_gettime(CLOCK_MONOTONIC, &now);
        double dt = (now.tv_sec - prev.tv_sec) + (now.tv_nsec - prev.tv_nsec) / 1e9;
        prev = now;
        for (int i = 0; i < 3; i++)
            if (s.timer_running[i]) {
                s.timers[i] -= dt;
                if (s.timers[i] <= 0) {
                    s.timers[i] = 0;
                    s.timer_running[i] = 0;
                }
            }

        render(&s, time(NULL));
        if (!dry && send_frame(fd) < 0) {
            fprintf(stderr, "Erreur d'envoi USB : %s\n", strerror(errno));
            rc = 1;   /* systemd doit redémarrer le service après débranchement */
            break;
        }
    }

    for (int i = 0; i < nh; i++) close(hids[i]);
    unsigned int iface = IFACE;
    ioctl(fd, USBDEVFS_RELEASEINTERFACE, &iface);
    close(fd);
    return rc;
}
