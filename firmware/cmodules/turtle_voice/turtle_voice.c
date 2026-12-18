// turtle_voice: offline voice commands with esp-sr. The wake word ("Hey Nova") gates MultiNet
// command recognition; results are queued as command ids for Python to poll.
//
// Two FreeRTOS tasks: feed reads the PDM mic (shared capture helper) into the audio front end,
// detect fetches from it, runs MultiNet after a wake word and queues ids. The models are loaded
// only if the model partition's commit record (see scripts/model_record.py) matches its contents.
#include <string.h>

#include "py/runtime.h"
#include "py/mpthread.h"
#include "esp_crc.h"
#include "esp_heap_caps.h"
#include "esp_log.h"
#include "esp_partition.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/queue.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"

#include "esp_afe_config.h"
#include "esp_afe_sr_models.h"
#include "esp_mn_iface.h"
#include "esp_mn_models.h"
#include "esp_mn_speech_commands.h"
#include "model_path.h"

#include "mic_capture.h"

#define TAG "turtle_voice"
#define RATE 16000
#define MODEL_LABEL "model"
#define RECORD_SIZE 4096
#define PAUSE_POLL_MS 100
#define RECORD_MAGIC 0x5253544bu  // "KTSR", little endian
#define EVENT_WAKE 0
#define COMMAND_WINDOW_MS 6000
#define TASK_CORE 1
#define TASK_PRIORITY 1

typedef struct {
    uint32_t magic;
    uint32_t length;
    uint32_t crc32;
} model_record_t;

typedef struct {
    uint32_t wakes, commands, timeouts, dropped;
    uint64_t feed_us, detect_us;
} stats_t;

static srmodel_list_t *models;
static const esp_afe_sr_iface_t *afe;
static esp_afe_sr_data_t *afe_data;
static const esp_mn_iface_t *mn;
static model_iface_data_t *mn_data;
static QueueHandle_t events;
static volatile bool stop_requested;
static volatile bool muted;
static volatile bool paused;
static int tasks_alive;
static bool running;
static stats_t stats;
static const char *state = "off";

static void fail(const char *why) {
    state = why;
    mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s"), why);
}

// Checks the commit record in the model partition's last sector against the model bytes.
static const char *model_check(void) {
    const esp_partition_t *part = esp_partition_find_first(ESP_PARTITION_TYPE_DATA, ESP_PARTITION_SUBTYPE_ANY, MODEL_LABEL);
    if (part == NULL || part->size <= RECORD_SIZE) {
        return "no model partition";
    }
    model_record_t rec;
    if (esp_partition_read(part, part->size - RECORD_SIZE, &rec, sizeof(rec)) != ESP_OK) {
        return "model partition unreadable";
    }
    if (rec.magic != RECORD_MAGIC) {
        return "no model installed";
    }
    if (rec.length == 0 || rec.length > part->size - RECORD_SIZE) {
        return "model record invalid";
    }
    uint8_t *buf = heap_caps_malloc(RECORD_SIZE, MALLOC_CAP_INTERNAL);
    if (buf == NULL) {
        return "out of memory";
    }
    uint32_t crc = 0;
    const char *result = NULL;
    for (uint32_t off = 0; off < rec.length && result == NULL; off += RECORD_SIZE) {
        size_t n = rec.length - off < RECORD_SIZE ? rec.length - off : RECORD_SIZE;
        if (esp_partition_read(part, off, buf, n) != ESP_OK) {
            result = "model partition unreadable";
        }
        crc = esp_crc32_le(crc, buf, n);
    }
    free(buf);
    if (result == NULL && crc != rec.crc32) {
        result = "model CRC mismatch";
    }
    return result;
}

// Removes the PDM mic's DC offset (the S3 has no hardware high-pass filter in PDM RX).
static void remove_dc(int16_t *s, int n, int32_t *dc) {
    for (int i = 0; i < n; i++) {
        *dc += ((int32_t)s[i] * 256 - *dc) >> 8;
        s[i] -= (int16_t)(*dc >> 8);
    }
}

static void feed_task(void *arg) {
    int samples = afe->get_feed_chunksize(afe_data) * afe->get_feed_channel_num(afe_data);
    size_t bytes = samples * sizeof(int16_t);
    int16_t *buf = heap_caps_malloc(bytes, MALLOC_CAP_INTERNAL);
    int32_t dc = 0;
    while (!stop_requested && buf != NULL) {
        if (paused) {
            vTaskDelay(pdMS_TO_TICKS(PAUSE_POLL_MS));
            continue;
        }
        size_t have = 0;
        while (have < bytes && !stop_requested) {
            size_t got = 0;
            mic_capture_read(MIC_OWNER_VOICE, (uint8_t *)buf + have, bytes - have, &got, 100);
            have += got;
        }
        if (have < bytes) {
            break;
        }
        int64_t t0 = esp_timer_get_time();
        if (muted) {
            memset(buf, 0, bytes);
        } else {
            remove_dc(buf, samples, &dc);
        }
        if (afe->feed(afe_data, buf) < 0) {
            stats.dropped++;
        }
        stats.feed_us += esp_timer_get_time() - t0;
    }
    free(buf);
    __atomic_fetch_sub(&tasks_alive, 1, __ATOMIC_SEQ_CST);
    vTaskDelete(NULL);
}

static void queue_event(int id) {
    if (xQueueSend(events, &id, 0) != pdTRUE) {
        stats.dropped++;
    }
}

static void detect_task(void *arg) {
    bool listening = false;
    TickType_t deadline = 0;
    while (!stop_requested) {
        if (paused) {
            if (listening) {
                listening = false;
                mn->clean(mn_data);
                afe->enable_wakenet(afe_data);
            }
            vTaskDelay(pdMS_TO_TICKS(PAUSE_POLL_MS));
            continue;
        }
        afe_fetch_result_t *res = afe->fetch_with_delay(afe_data, pdMS_TO_TICKS(200));
        if (res == NULL || res->ret_value != ESP_OK) {
            continue;
        }
        int64_t t0 = esp_timer_get_time();
        if (!listening) {
            if (res->wakeup_state == WAKENET_DETECTED) {
                stats.wakes++;
                queue_event(EVENT_WAKE);
                mn->clean(mn_data);
                afe->disable_wakenet(afe_data);
                listening = true;
                deadline = xTaskGetTickCount() + pdMS_TO_TICKS(COMMAND_WINDOW_MS);
            }
        } else {
            esp_mn_state_t st = mn->detect(mn_data, res->data);
            if (st == ESP_MN_STATE_DETECTED) {
                esp_mn_results_t *r = mn->get_results(mn_data);
                if (r->num > 0) {
                    stats.commands++;
                    queue_event(r->command_id[0]);
                }
            }
            if (st != ESP_MN_STATE_DETECTING || (int32_t)(xTaskGetTickCount() - deadline) > 0) {
                if (st != ESP_MN_STATE_DETECTED) {
                    stats.timeouts++;
                }
                listening = false;
                mn->clean(mn_data);
                afe->enable_wakenet(afe_data);
            }
        }
        stats.detect_us += esp_timer_get_time() - t0;
    }
    __atomic_fetch_sub(&tasks_alive, 1, __ATOMIC_SEQ_CST);
    vTaskDelete(NULL);
}

static void release(void) {
    if (mn_data != NULL) {
        esp_mn_commands_free();
        mn->destroy(mn_data);
        mn_data = NULL;
    }
    if (afe_data != NULL) {
        afe->destroy(afe_data);
        afe_data = NULL;
    }
    if (models != NULL) {
        esp_srmodel_deinit(models);
        models = NULL;
    }
    mic_capture_close(MIC_OWNER_VOICE);
    if (events != NULL) {
        vQueueDelete(events);
        events = NULL;
    }
}

static void add_commands(mp_obj_t commands) {
    size_t n;
    mp_obj_t *items;
    mp_obj_get_array(commands, &n, &items);
    for (size_t i = 0; i < n; i++) {
        mp_obj_t *pair;
        mp_obj_get_array_fixed_n(items[i], 2, &pair);
        const char *text = mp_obj_str_get_str(pair[1]);
        if (esp_mn_commands_add(mp_obj_get_int(pair[0]), text) != ESP_OK) {
            release();
            mp_raise_msg_varg(&mp_type_ValueError, MP_ERROR_TEXT("bad command: %s"), text);
        }
    }
    esp_mn_error_t *bad = esp_mn_commands_update();
    if (bad != NULL) {
        release();
        mp_raise_ValueError(MP_ERROR_TEXT("commands rejected by MultiNet"));
    }
}

// init(commands): commands is a sequence of (id, "plain english text"), ids >= 1.
// OSError (and stats()["state"]) says why when the model is missing or invalid.
static mp_obj_t turtle_voice_init(mp_obj_t commands) {
    if (running) {
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("already running"));
    }
    const char *why = model_check();
    if (why != NULL) {
        fail(why);
    }
    models = esp_srmodel_init(MODEL_LABEL);
    if (models == NULL) {
        fail("model load failed");
    }

    afe_config_t *cfg = afe_config_init("M", models, AFE_TYPE_SR, AFE_MODE_LOW_COST);
    if (cfg == NULL || cfg->wakenet_model_name == NULL) {
        afe_config_free(cfg);
        release();
        fail("no wake word model");
    }
    cfg->wakenet_init = true;
    cfg->memory_alloc_mode = AFE_MEMORY_ALLOC_MORE_PSRAM;
    cfg->afe_perferred_core = TASK_CORE;
    cfg->afe_perferred_priority = TASK_PRIORITY;
    cfg = afe_config_check(cfg);
    afe = esp_afe_handle_from_config(cfg);
    afe_data = afe->create_from_config(cfg);
    afe_config_free(cfg);

    char *name = esp_srmodel_filter(models, ESP_MN_PREFIX, ESP_MN_ENGLISH);
    if (afe_data == NULL || name == NULL) {
        release();
        fail(afe_data == NULL ? "audio front end failed" : "no command model");
    }
    mn = esp_mn_handle_from_name(name);
    mn_data = mn->create(name, COMMAND_WINDOW_MS);
    if (mn_data == NULL || mn->get_samp_chunksize(mn_data) != afe->get_fetch_chunksize(afe_data)) {
        release();
        fail("command model failed");
    }
    esp_mn_commands_alloc(mn, mn_data);
    add_commands(commands);

    esp_err_t err = mic_capture_open(MIC_OWNER_VOICE, RATE, true, false, false);
    if (err != ESP_OK) {
        release();
        fail(err == ESP_ERR_INVALID_STATE ? "mic busy" : "mic open failed");
    }
    events = xQueueCreate(8, sizeof(int));
    memset(&stats, 0, sizeof(stats));
    stop_requested = false;
    muted = false;
    paused = false;
    tasks_alive = 2;
    if (events == NULL
        || xTaskCreatePinnedToCore(feed_task, "voice_feed", 4096, NULL, TASK_PRIORITY, NULL, TASK_CORE) != pdPASS
        || xTaskCreatePinnedToCore(detect_task, "voice_detect", 8192, NULL, TASK_PRIORITY, NULL, TASK_CORE) != pdPASS) {
        stop_requested = true;
        vTaskDelay(pdMS_TO_TICKS(400));
        release();
        fail("task start failed");
    }
    running = true;
    state = "running";
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_voice_init_obj, turtle_voice_init);

// deinit(): stop both tasks and release the models, mic and queue (before rewriting the model).
static mp_obj_t turtle_voice_deinit(void) {
    if (running) {
        stop_requested = true;
        MP_THREAD_GIL_EXIT();
        for (int i = 0; i < 100 && __atomic_load_n(&tasks_alive, __ATOMIC_SEQ_CST) > 0; i++) {
            vTaskDelay(pdMS_TO_TICKS(20));
        }
        MP_THREAD_GIL_ENTER();
        if (tasks_alive > 0) {
            mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("voice tasks did not stop"));
        }
        running = false;
        release();
        state = "off";
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_voice_deinit_obj, turtle_voice_deinit);

// poll(): next event (0 = wake word heard, >0 = command id), or None. Never blocks.
static mp_obj_t turtle_voice_poll(void) {
    int id;
    if (!running || xQueueReceive(events, &id, 0) != pdTRUE) {
        return mp_const_none;
    }
    return mp_obj_new_int(id);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_voice_poll_obj, turtle_voice_poll);

// mute(on): while on, the front end hears silence (the buzzer is playing).
static mp_obj_t turtle_voice_mute(mp_obj_t on) {
    muted = mp_obj_is_true(on);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_voice_mute_obj, turtle_voice_mute);

// pause(on): while on, both tasks sleep (no mic reads, no wake word detection) with the
// models still loaded, so resuming is instant. Saves most of the recogniser's CPU and power.
static mp_obj_t turtle_voice_pause(mp_obj_t on) {
    paused = mp_obj_is_true(on);
    if (running) {
        state = paused ? "paused" : "running";
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_voice_pause_obj, turtle_voice_pause);

static mp_obj_t turtle_voice_stats(void) {
    mp_obj_t d = mp_obj_new_dict(7);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_state), mp_obj_new_str(state, strlen(state)));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_wakes), mp_obj_new_int_from_uint(stats.wakes));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_commands), mp_obj_new_int_from_uint(stats.commands));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_timeouts), mp_obj_new_int_from_uint(stats.timeouts));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_dropped), mp_obj_new_int_from_uint(stats.dropped));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_feed_ms), mp_obj_new_int_from_uint(stats.feed_us / 1000));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_detect_ms), mp_obj_new_int_from_uint(stats.detect_us / 1000));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_voice_stats_obj, turtle_voice_stats);

static const mp_rom_map_elem_t turtle_voice_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_turtle_voice) },
    { MP_ROM_QSTR(MP_QSTR_init), MP_ROM_PTR(&turtle_voice_init_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&turtle_voice_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR_poll), MP_ROM_PTR(&turtle_voice_poll_obj) },
    { MP_ROM_QSTR(MP_QSTR_mute), MP_ROM_PTR(&turtle_voice_mute_obj) },
    { MP_ROM_QSTR(MP_QSTR_pause), MP_ROM_PTR(&turtle_voice_pause_obj) },
    { MP_ROM_QSTR(MP_QSTR_stats), MP_ROM_PTR(&turtle_voice_stats_obj) },
};
static MP_DEFINE_CONST_DICT(turtle_voice_globals, turtle_voice_globals_table);

const mp_obj_module_t turtle_voice_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&turtle_voice_globals,
};
MP_REGISTER_MODULE(MP_QSTR_turtle_voice, turtle_voice_module);
