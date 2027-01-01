#include "desktop.h"
#include "launcher.h"
#ifdef PRISM_SCENE_HOST_BACKEND
#include "ui_shell.h"
#include "prism_scene_host.h"
#include "scene_host_port.h"
#include "aster_audio_qos.h"
#endif
#ifdef CONFIG_PRISM_EXTERNAL_THEME_POC
#include "ui_shell.h"
#include "prism_theme_layout.h"
#endif
#ifdef CONFIG_PRISM_STORYBOOK_POC
extern bool prism_scene_engine_preview_renderer(int mode);
extern void prism_scene_engine_preview_damage(uint32_t *mode, uint32_t *rects, uint32_t *pixels,
                                               uint32_t *full, uint32_t *updates);
extern bool prism_scene_engine_preview_minute(int minute);
extern bool prism_scene_engine_preview_state(int weather, int playing, int motion);
extern bool prism_scene_engine_preview_budget(int mib);
extern bool prism_scene_engine_preview_actor(int slot, int variant);
extern void prism_scene_engine_preview_actors(uint32_t *counts, uint32_t *active, uint32_t *phases);
extern bool prism_scene_engine_select(const char *id);
extern void prism_scene_engine_preview_cache(uint32_t *limit, uint32_t *resident,
                                          uint32_t *peak, uint32_t *schema);
#endif
#include "ui_lvgl.h"
#if defined(PRISM_FAIRY_EXPERIMENT)
#include "ui_shell.h"
#include "prism_fairy_diag.h"
#include <inttypes.h>
#endif
#include <lvgl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#ifdef _WIN32
#include <io.h>
#include <fcntl.h>
#endif
void desktop_event(const char *kind, const char *value)
{
    char body[768];
    int n = snprintf(body, sizeof(body), "%s\t%s", kind, value);
    if (n < 0 || n >= (int)sizeof(body))
        return;
    uint32_t header[] = {0x4d495341, 2, (uint32_t)n};
    fwrite(header, 1, sizeof(header), stdout);
    fwrite(body, 1, n, stdout);
    fflush(stdout);
}

#if defined(PRISM_FAIRY_EXPERIMENT)
static void fairy_stats(void){
    prism_fairy_diag_t d;
    prism_fairy_diag(&d);
    char b[1024];
    snprintf(b,sizeof(b),
        "{\"ready\":%d,\"night\":%d,\"playing\":%d,\"pending\":%d,"
        "\"bytes\":%" PRIu32 ",\"live\":%" PRIu32 ",\"peak\":%" PRIu32 ","
        "\"allocs\":%" PRIu32 ",\"frees\":%" PRIu32 ","
        "\"mounts\":%" PRIu32 ",\"unmounts\":%" PRIu32 ",\"errors\":%" PRIu32 ","
        "\"reads\":%" PRIu32 ",\"read_bytes\":%" PRIu32 ",\"max_read\":%" PRIu32 ","
        "\"cancels\":%" PRIu32 ",\"pack_live\":%" PRIu32 ",\"pack_opens\":%" PRIu32 ",\"pack_closes\":%" PRIu32 ",\"pack_seeks\":%" PRIu32 ",\"legacy_opens\":%" PRIu32 ",\"presented\":[%" PRIu32 ",%" PRIu32 "],"
        "\"state\":[%d,%d],\"frame\":[%d,%d],\"shown_state\":[%d,%d],"
        "\"shown_frame\":[%d,%d],\"paused\":[%d,%d]}",
        d.ready,d.night,d.playing,d.pending,d.bytes,d.live,d.peak,d.allocs,d.frees,
        d.mounts,d.unmounts,d.errors,d.reads,d.read_bytes,d.max_read,d.cancels,d.pack_live,d.pack_opens,d.pack_closes,d.pack_seek.count,d.open.count,
        d.presented[0],d.presented[1],d.state[0],d.state[1],d.frame[0],d.frame[1],
        d.shown_state[0],d.shown_state[1],d.shown_frame[0],d.shown_frame[1],d.paused[0],d.paused[1]);
    desktop_event("fairy_stats",b);
}
#endif

int main(int argc, char **argv)
{
    if (argc != 4)
        return 2;
    unsigned w = atoi(argv[1]), h = atoi(argv[2]);
    if (w < 240 || w > 2048 || h < 240 || h > 2048)
        return 2;
#ifdef _WIN32
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stdin), _O_BINARY);
#endif
    desktop_init(w, h, argv[3]);
    char line[4096];
#if defined(CONFIG_PRISM_EXTERNAL_THEME_POC) || defined(PRISM_FAIRY_EXPERIMENT) || defined(PRISM_SCENE_HOST_BACKEND)
    bool foreground = false;
#endif
    while (fgets(line, sizeof(line), stdin)) {
        line[strcspn(line, "\r\n")] = 0;
        if (line[0] == 'T') {
            unsigned dt = 16;
            if (sscanf(line + 1, "%u", &dt) != 1 || dt > 100)
                continue;
            desktop_ms += dt;
            lv_tick_inc(dt);
            desktop_frame();
            desktop_audio_tick(dt);
            uint32_t ack[] = {0x4d495341, 4, 0};
            fwrite(ack, 1, sizeof(ack), stdout);
            fflush(stdout);
        } else if (line[0] == 'P') {
            int a, x, y, s;
            if (sscanf(line + 1, "%d%d%d%d", &a, &x, &y, &s) == 4 && a >= 1 && a <= 3 && x >= 0 &&
                x < (int)w && y >= 0 && y < (int)h && s >= 0 && s < 5)
                desktop_touch(a, x, y, s);
        } else if (line[0] == 'C')
            desktop_catalog_clear();
        else if (line[0] == 'A') {
            char *fields[5], *p = line + 2;
            int valid = 1;
            for (int i = 0; i < 5; i++) {
                fields[i] = p;
                char *tab = strchr(p, '\t');
                if (i < 4 && !tab) {
                    valid = 0;
                    break;
                }
                if (tab) {
                    *tab = 0;
                    p = tab + 1;
                }
            }
            if (valid)
                desktop_catalog_add(fields[0], fields[1], fields[2], fields[3], fields[4]);
        } else if (line[0] == 'R') {
#if defined(CONFIG_PRISM_EXTERNAL_THEME_POC) || defined(PRISM_FAIRY_EXPERIMENT) || defined(PRISM_SCENE_HOST_BACKEND)
            foreground = false;
#endif
            desktop_home();
        } else if (line[0] == 'H') {
#if defined(CONFIG_PRISM_EXTERNAL_THEME_POC) || defined(PRISM_FAIRY_EXPERIMENT) || defined(PRISM_SCENE_HOST_BACKEND)
            foreground = true;
#endif
            desktop_app();
#ifdef PRISM_FAIRY_EXPERIMENT
        } else if (!strncmp(line, "FA ", 3)
#ifndef CONFIG_PRISM_STORYBOOK_POC
                   || !strncmp(line, "F ", 2)
#endif
                   ) {
            const char *id = line + (line[1] == 'A' ? 3 : 2);
            if (!strcmp(id, "?")) desktop_event("theme", aster_ui_shell_theme_id());
            else if (!strcmp(id, "stats")) fairy_stats();
            else if (!strcmp(id, "day")) desktop_fairy_test_hour(12);
            else if (!strcmp(id, "night")) desktop_fairy_test_hour(23);
            else if (!strcmp(id, "clock-real")) desktop_fairy_test_hour(-1);
            else if (foreground || (strcmp(id, "fairy") && strcmp(id, "flux")) ||
                     !aster_ui_shell_theme_request_id(id)) desktop_event("theme_error", id);
#endif
#ifdef CONFIG_PRISM_EXTERNAL_THEME_POC
#ifdef CONFIG_PRISM_STORYBOOK_POC
        } else if (strncmp(line, "F ", 2) == 0) {
            if (!foreground && prism_scene_engine_select(line + 2))
                desktop_event("scene_select", "accepted");
            else
                desktop_event("scene_select", "rejected");
        } else if (strncmp(line, "G ", 2) == 0) {
            int mib;
            char extra;
            if (strcmp(line + 2, "?") == 0) {
                uint32_t limit, resident, peak, schema;
                char stats[128];
                prism_scene_engine_preview_cache(&limit, &resident, &peak, &schema);
                snprintf(stats, sizeof(stats), "schema=%u limit=%u resident=%u peak=%u",
                         (unsigned)schema, (unsigned)limit, (unsigned)resident, (unsigned)peak);
                desktop_event("scene_cache", stats);
            } else if (sscanf(line + 2, "%d %c", &mib, &extra) == 1 &&
                       prism_scene_engine_preview_budget(mib))
                desktop_event("scene_budget", "accepted");
            else
                desktop_event("scene_budget", "rejected");
        } else if (strncmp(line, "K ", 2) == 0) {
            int mode;
            char extra;
            if (strcmp(line + 2, "?") == 0) {
                uint32_t mode_out, rects, pixels, full, updates;
                char stats[160];
                prism_scene_engine_preview_damage(&mode_out, &rects, &pixels, &full, &updates);
                snprintf(stats, sizeof(stats), "renderer=%u rects=%u pixels=%u full=%u updates=%u",
                         (unsigned)mode_out, (unsigned)rects, (unsigned)pixels,
                         (unsigned)full, (unsigned)updates);
                desktop_event("scene_damage", stats);
            } else if (!foreground && sscanf(line + 2, "%d %c", &mode, &extra) == 1 &&
                       prism_scene_engine_preview_renderer(mode))
                desktop_event("scene_renderer", "accepted");
            else
                desktop_event("scene_renderer", "rejected");
        } else if (strncmp(line, "V ", 2) == 0) {
            int slot, variant;
            char extra;
            if (strcmp(line + 2, "?") == 0) {
                uint32_t counts[2], active[2], phases[2];
                char stats[160];
                prism_scene_engine_preview_actors(counts, active, phases);
                snprintf(stats, sizeof(stats),
                         "person=%u pet=%u person_active=%u pet_active=%u person_phase=%u pet_phase=%u",
                         (unsigned)counts[0], (unsigned)counts[1], (unsigned)active[0],
                         (unsigned)active[1], (unsigned)phases[0], (unsigned)phases[1]);
                desktop_event("scene_actors", stats);
            } else if (!foreground && sscanf(line + 2, "%d %d %c", &slot, &variant, &extra) == 2 &&
                       prism_scene_engine_preview_actor(slot, variant))
                desktop_event("scene_actor", "accepted");
            else
                desktop_event("scene_actor", "rejected");
        } else if (strncmp(line, "J ", 2) == 0) {
            int weather, playing, motion;
            char extra;
            if (sscanf(line + 2, "%d %d %d %c", &weather, &playing, &motion, &extra) == 3 &&
                prism_scene_engine_preview_state(weather, playing, motion))
                desktop_event("scene_state", "accepted");
            else
                desktop_event("scene_state", "rejected");
        } else if (strncmp(line, "D ", 2) == 0) {
            int minute;
            char extra;
            if (sscanf(line + 2, "%d %c", &minute, &extra) == 1 &&
                prism_scene_engine_preview_minute(minute))
                desktop_event("scene_time", "accepted");
            else
                desktop_event("scene_time", "rejected");
#endif
#endif
#ifdef PRISM_SCENE_HOST_BACKEND
        } else if (!strncmp(line,"SR ",3)) {
            int a,b,c; char extra;
            if (!strcmp(line+3,"?")) {
                prism_scene_host_stats_t d; aster_audio_qos_snapshot_t q; char stats[736];
                prism_scene_host_stats(&d); aster_audio_qos_snapshot(&q);
                snprintf(stats,sizeof(stats),"ready=%u worker=%u phase=%u live=%u peak=%u frames=%u period=%u person=%u pet=%u person_active=%u pet_active=%u pending=%u rollback=%u qos=%u pcm=%u defer=%u waits=%u person_action=%u pet_action=%u person_starts=%u pet_starts=%u action_fallbacks=%u weather=%u particles=%u env_updates=%u env_skips=%u motion_active=%u motion_ms=%u motion_sprite=%u person_dx=%d person_angle=%d",
                    (unsigned)d.ready,(unsigned)d.worker,(unsigned)d.phase,(unsigned)d.live,
                    (unsigned)d.peak,(unsigned)d.frames,(unsigned)d.period,(unsigned)d.counts[0],
                    (unsigned)d.counts[1],(unsigned)d.active[0],(unsigned)d.active[1],(unsigned)d.pending,
                    (unsigned)d.rollback,(unsigned)q.mode,(unsigned)q.percent,(unsigned)q.anim_defers,(unsigned)q.load_waits,(unsigned)d.action[0],(unsigned)d.action[1],
                    (unsigned)d.action_starts[0],(unsigned)d.action_starts[1],(unsigned)d.action_fallbacks,
                    (unsigned)d.weather,(unsigned)d.particles,(unsigned)d.env_updates,(unsigned)d.env_skips,
                    (unsigned)d.motion_active,(unsigned)d.motion_ms,(unsigned)d.motion_sprite,(int)d.person_dx,(int)d.person_angle);
                desktop_event("scene_runtime_stats",stats);
            } else {
                bool ok=false;
                if (sscanf(line+3,"pressure %d %d %c",&a,&b,&extra)==2)
                    ok=scene_host_watermarks(a,b);
                else if (sscanf(line+3,"delay %d %c",&a,&extra)==1)
                    ok=scene_host_delay(a);
                else if (sscanf(line+3,"weather_info %d %d %d %c",&a,&b,&c,&extra)==3)
                    ok=prism_scene_host_weather_info(a,b,c);
                else if (sscanf(line+3,"weather %d %c",&a,&extra)==1)
                    ok=prism_scene_host_weather(a);
                else if (sscanf(line+3,"playing %d %c",&a,&extra)==1)
                    ok=prism_scene_host_playing(a);
                desktop_event("scene_runtime",ok?"accepted":"rejected");
            }
        } else if (!strncmp(line,"D ",2)) {
            int minute; char extra;
            desktop_event("scene_time",sscanf(line+2,"%d %c",&minute,&extra)==1 &&
                prism_scene_host_minute(minute)?"accepted":"rejected");
        } else if (!strncmp(line,"V ",2)) {
            if (!strcmp(line+2,"?")) {
                prism_scene_host_stats_t d; char stats[160]; prism_scene_host_stats(&d);
                snprintf(stats,sizeof(stats),"person=%u pet=%u person_active=%u pet_active=%u",
                    (unsigned)d.counts[0],(unsigned)d.counts[1],(unsigned)d.active[0],(unsigned)d.active[1]);
                desktop_event("scene_actors",stats);
            } else {
                unsigned slot,variant; char extra;
                desktop_event("scene_actor",!foreground && sscanf(line+2,"%u %u %c",&slot,&variant,&extra)==2 &&
                    prism_scene_host_actor(slot,variant)?"accepted":"rejected");
            }
#endif
#if defined(CONFIG_PRISM_EXTERNAL_THEME_POC) || defined(PRISM_SCENE_HOST_BACKEND)
        } else if (strncmp(line, "M ", 2) == 0) {
            const char *id = line + 2;
            if (strcmp(id, "?") == 0)
                desktop_event("theme", aster_ui_shell_theme_id());
            else if (!foreground && (strcmp(id, "flux") == 0
#ifdef PRISM_FAIRY_EXPERIMENT
                                    || strcmp(id, "fairy") == 0
#endif
#if defined(CONFIG_PRISM_STORYBOOK_POC) || defined(PRISM_SCENE_HOST_BACKEND)
                                    || strcmp(id, "prism.scene") == 0
#elif defined(CONFIG_PRISM_EXTERNAL_THEME_POC)
                                    || strcmp(id, PRISM_LAYOUT_THEME_ID) == 0
#endif
                                    ) &&
                     aster_ui_shell_theme_request_id(id))
                desktop_event("theme_request", "queued");
            else
                desktop_event("theme_request", "rejected");
#endif
        } else if (line[0] == 'B') {
            unsigned size = 0;
            if (sscanf(line + 1, "%u", &size) != 1 || size != (size_t)w * h * 2)
                return 3;
            uint8_t *data = malloc(size);
            if (!data)
                return 4;
            if (fread(data, 1, size, stdin) != size) {
                free(data);
                return 3;
            }
            desktop_app_pixels(data, size);
            free(data);
        } else if (strchr("LEUVXYZW", line[0]))
            desktop_audio_command(line);
        else if (strchr("ISK", line[0]))
            desktop_setup_command(line);
        else if (line[0] == 'N') {
            int d = atoi(line + 1);
            aster_launcher_step_page(d);

        } else if (line[0] == 'Q')
            break;
    }
#ifdef PRISM_SCENE_HOST_BACKEND
    aster_launcher_hide();
    prism_scene_host_shutdown();
#endif
    return 0;
}



