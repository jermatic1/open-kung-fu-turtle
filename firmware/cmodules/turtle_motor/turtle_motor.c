// turtle_motor: closed-loop position control of four H-bridge DC gear motors
// with potentiometer feedback.
// A 1 kHz esp_timer wakes a task on core 0 that reads the pots and updates
// the LEDC PWM outputs. See README.md.

#include <math.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

#include "py/runtime.h"
#include "py/obj.h"
#include "py/objtuple.h"

#include "driver/ledc.h"
#include "esp_adc/adc_cali.h"
#include "esp_adc/adc_cali_scheme.h"
#include "esp_adc/adc_oneshot.h"
#include "esp_heap_caps.h"
#include "esp_timer.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"

#define NUM_CH 4
#define LOOP_PERIOD_US 1000
#define CONTROL_PRIO 10

// Loop passes per rot_timer count.
#define ROT_TIMER_PERIOD_PASSES 8

#define PV_MAX 3540
#define FB_MIN 1
#define FB_MAX 3549
// The pot wiper leaves its track for about 20 degrees per turn (feedback outside FB_MIN..FB_MAX).
// Errors wrap at PV_REV counts per turn, so a seek takes the short way round, through the gap
// if that is shorter; inside the gap the channel keeps driving the way it was going (or toward the
// nearer gap edge) at the level it had, at least GAP_LEVEL, until feedback returns, and faults
// after GAP_MAX_MS.
#define PV_REV 3460
#define GAP_LEVEL 25
#define GAP_MAX_MS 600
#define PV_KEEP 9000
#define PV_COAST 9001
#define PV_BRAKE 9002
#define RAMP_GAP_US 100000  // set_target() calls further apart than this carry no velocity
#define TRACE_MAX 2000
#define LEVEL_FULL_SCALE 74  // drive level that equals 100 % duty

#define AUX_PERIOD_PASSES 100
enum { AUX_BATTERY, AUX_RAIL, AUX_LIGHT, NUM_AUX };
static const int AUX_PINS[NUM_AUX] = {3, 4, 6};
static adc_channel_t aux_chan[NUM_AUX];
static int aux_raw[NUM_AUX];
static adc_cali_handle_t aux_cali[NUM_AUX];  // NULL if the chip has no eFuse calibration

// Stall protection: a channel driven at >= min(STALL_LEVEL, max_level) for STALL_MS with the
// pot moving less than STALL_DELTA counts is coasted and latched as faulted.
// Driving at >= HOLD_LEVEL for STALL_HOLD_MS caps the level at CAP_LEVEL until
// the error is within 2x deadband.
#define STALL_LEVEL 50
#define STALL_MS 400
#define STALL_DELTA 8
#define HOLD_LEVEL 90
#define STALL_HOLD_MS 2000
#define CAP_LEVEL 40
#define MS_TO_PASSES(ms) ((ms) * 1000 / LOOP_PERIOD_US)

#define PWM_FREQ_HZ 20000
#define PWM_RES LEDC_TIMER_10_BIT
#define PWM_MAX ((1 << 10))

enum { MODE_COAST, MODE_BRAKE, MODE_SEEK, MODE_ROTATE };

// {pin A, pin B, pot GPIO}; A high / B low is the positive direction.
static const struct { int a, b, pot; } CH_PINS[NUM_CH] = {
    {11, 12, 9}, {17, 18, 8}, {15, 16, 7}, {13, 14, 10},
};

typedef struct {
    int mode;
    int target;       // seek target, raw pot counts
    int fb;           // last raw pot reading
    int level;        // signed drive level actually commanded
    int rot_dir;      // +1 / -1
    int rot_level;
    int rot_timer;    // counts remaining
    int rot_after_pv; // pv to apply when the rotation ends
    bool fault;       // latched stall or gap fault
    int gap_dir;      // direction of travel to keep while feedback is invalid
    int gap_level;    // drive level to keep while feedback is invalid
    int gap_passes;   // passes spent with invalid feedback
    bool capped;      // drive-time budget exceeded
    int stall_passes;
    int stall_ref;
    int hold_passes;
    bool settled;     // reached the deadband; brakes until err > deadband + hysteresis
    int64_t target_us;  // time of the last seek target
    float velocity;     // target velocity, counts/s
    float ramp_target;  // target advanced at `velocity` toward `target`
    float integral;
} channel_t;

static channel_t ch[NUM_CH];
static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static volatile int64_t last_set_us;

// Tunables.
static int deadband = 35;
static int hysteresis = 25;
static float gain = 1.0f;
static int max_level = 70;
static float watchdog_s = 2.0f;
static unsigned invert_mask = 0;  // bit n: swap motor direction on channel n
// Seek law: level = min_level + |kp*err + ki*integral + kff*velocity|.
// Measured on the robot: no motion below level ~7, then about 86 counts/s per level.
static float kp = 0.5f;
static float ki = 0.002f;
static float kff = 0.012f;
static int min_level = 8;
static int ramp = 1;  // nonzero: track a first-order hold of the target instead of the target

// trace(): (fb, ramp_target, level) per pass for one channel.
static int16_t (*trace_buf)[3];  // TRACE_MAX triples in PSRAM, allocated by trace()
static int trace_ch, trace_len, trace_want;

static bool inited;
static adc_oneshot_unit_handle_t adc;
static adc_channel_t adc_chan[NUM_CH];
static TaskHandle_t task;
static esp_timer_handle_t timer;
static mp_obj_t guard;  // finalised on soft reset -> coast all

MP_REGISTER_ROOT_POINTER(mp_obj_t turtle_motor_guard);

// ---- outputs -------------------------------------------------------------

static void set_pin(int gpio_idx, int duty) {
    ledc_set_duty(LEDC_LOW_SPEED_MODE, gpio_idx, duty);
    ledc_update_duty(LEDC_LOW_SPEED_MODE, gpio_idx);
}

// dir 0 = coast, 2 = brake, +1/-1 = drive at `level`. Off-phase of the PWM is brake.
static void drive(int c, int dir, int level) {
    int a = 0, b = 0;
    if (dir == 2) {
        a = b = PWM_MAX;
    } else if (dir != 0) {
        if (level > LEVEL_FULL_SCALE) {
            level = LEVEL_FULL_SCALE;
        }
        int off = PWM_MAX - level * PWM_MAX / LEVEL_FULL_SCALE;
        if ((dir > 0) != ((invert_mask >> c) & 1)) {
            a = PWM_MAX;
            b = off;
        } else {
            a = off;
            b = PWM_MAX;
        }
    }
    set_pin(2 * c, a);
    set_pin(2 * c + 1, b);
}

// ---- control law ---------------------------------------------------------

// Signed distance a - b in counts, the short way round the turn.
static int wrap(int a, int b) {
    int d = (a - b) % PV_REV;
    if (d < 0) {
        d += PV_REV;
    }
    return d >= PV_REV / 2 ? d - PV_REV : d;
}

static void enter_pv(channel_t *s, int pv) {
    if (pv == PV_KEEP || s->fault) {
        return;
    }
    if (pv == PV_COAST) {
        s->mode = MODE_COAST;
    } else if (pv == PV_BRAKE) {
        s->mode = MODE_BRAKE;
    } else {
        int target = pv > PV_MAX ? PV_MAX : pv;
        int64_t now = esp_timer_get_time();
        int64_t dt = now - s->target_us;
        if (s->mode == MODE_SEEK && dt > 0 && dt < RAMP_GAP_US) {
            s->velocity = wrap(target, s->target) * 1e6f / dt;
        } else {
            s->velocity = 0;
        }
        if (s->mode != MODE_SEEK) {
            s->integral = 0;
        }
        if (s->mode != MODE_SEEK || target != s->target) {
            s->settled = false;
        }
        s->mode = MODE_SEEK;
        s->target = target;
        s->target_us = now;
    }
}

static void apply_word(channel_t *s, uint32_t w) {
    if (s->fault) {
        return;
    }
    int pv = w & 0xFFFF;
    int rot_timer = (w >> 16) & 0xFF;
    int rot_power = (int8_t)(w >> 24);
    if (rot_power == 0 && rot_timer == 0) {
        enter_pv(s, pv);
        return;
    }
    s->mode = MODE_ROTATE;
    s->rot_dir = rot_power < 0 ? -1 : 1;
    s->rot_level = abs(rot_power);
    s->rot_timer = rot_timer ? rot_timer : 1;
    s->rot_after_pv = pv;
}

static int clamp_level(int level) {
    level = (int)(level * gain);
    return level > max_level ? max_level : level;
}

static void advance_ramp(channel_t *s, int64_t now) {
    if (s->velocity != 0 && now - s->target_us >= RAMP_GAP_US) {
        s->velocity = 0;
    }
    float t = s->target;
    if (!ramp || s->velocity == 0) {
        s->ramp_target = t;
        return;
    }
    float step = fabsf(s->velocity) * (LOOP_PERIOD_US * 1e-6f);
    float left = wrap((int)lroundf(t), (int)lroundf(s->ramp_target));
    if (fabsf(left) <= step) {
        s->ramp_target = t;
        return;
    }
    s->ramp_target += left > 0 ? step : -step;
    if (s->ramp_target < 0) {
        s->ramp_target += PV_REV;
    } else if (s->ramp_target >= PV_REV) {
        s->ramp_target -= PV_REV;
    }
}

// Computes the output for one channel; returns dir (see drive()) and *level.
static int compute_channel(channel_t *s, int pass, int *level) {
    *level = 0;
    if (s->mode == MODE_ROTATE) {
        if (pass % ROT_TIMER_PERIOD_PASSES == 0 && --s->rot_timer <= 0) {
            if (s->rot_after_pv == PV_KEEP) {
                s->mode = MODE_SEEK;
                s->target = s->fb;
                s->ramp_target = s->fb;
                s->velocity = 0;
                s->integral = 0;
                s->settled = false;
            } else {
                enter_pv(s, s->rot_after_pv);
            }
        } else {
            *level = clamp_level(s->rot_level);
            return s->rot_dir;
        }
    }
    if (s->mode == MODE_COAST) {
        return 0;
    }
    if (s->mode == MODE_BRAKE) {
        return 2;
    }
    if (s->fb < FB_MIN || s->fb > FB_MAX) {
        if (s->gap_dir == 0) {
            s->gap_dir = s->target < PV_REV / 2 ? 1 : -1;  // toward the nearer edge of the gap
        }
        if (++s->gap_passes > MS_TO_PASSES(GAP_MAX_MS)) {
            s->fault = true;  // pot disconnected, or the leg is stuck in the gap
            return 0;
        }
        *level = clamp_level(s->gap_level > GAP_LEVEL ? s->gap_level : GAP_LEVEL);
        return s->gap_dir;
    }
    s->gap_passes = 0;
    int err = wrap((int)lroundf(s->ramp_target), s->fb);
    int mag = abs(err);
    s->gap_dir = mag <= deadband ? 0 : err > 0 ? 1 : -1;
    bool moving = ramp && s->velocity != 0;
    if (!moving && (mag <= deadband || (s->settled && mag <= deadband + hysteresis))) {
        s->settled = true;
        s->integral = 0;
        s->gap_level = 0;
        return 2;
    }
    s->settled = false;
    if (ki != 0) {
        float lim = max_level / fabsf(ki);
        s->integral = fminf(fmaxf(s->integral + err, -lim), lim);
    }
    float out = kp * err + ki * s->integral + kff * s->velocity;
    if (out == 0) {
        return 2;
    }
    *level = clamp_level(min_level + (int)fminf(fabsf(out), 1000.0f));
    s->gap_level = *level;
    return out > 0 ? 1 : -1;
}

// Applies the drive-time budget and stall detection on top of compute_channel().
static int step_channel(channel_t *s, int pass, int *level) {
    if (s->fault) {
        s->mode = MODE_COAST;
        s->integral = 0;
        *level = 0;
        return 0;
    }
    int dir = compute_channel(s, pass, level);
    if (dir != 1 && dir != -1) {
        s->stall_passes = s->hold_passes = 0;
        s->capped = false;
        return dir;
    }
    if (s->capped && s->mode == MODE_SEEK && abs(wrap(s->target, s->fb)) <= 2 * deadband) {
        s->capped = false;
        s->hold_passes = 0;
    }
    if (s->capped) {
        *level = *level > CAP_LEVEL ? CAP_LEVEL : *level;
    } else if (*level >= HOLD_LEVEL) {
        if (++s->hold_passes > MS_TO_PASSES(STALL_HOLD_MS)) {
            s->capped = true;
            *level = CAP_LEVEL;
        }
    } else {
        s->hold_passes = 0;
    }
    if (*level >= (max_level < STALL_LEVEL ? max_level : STALL_LEVEL)) {
        if (s->stall_passes == 0 || abs(s->fb - s->stall_ref) >= STALL_DELTA) {
            s->stall_ref = s->fb;
            s->stall_passes = 1;
        } else if (++s->stall_passes > MS_TO_PASSES(STALL_MS)) {
            s->fault = true;
            s->mode = MODE_COAST;
            *level = 0;
            return 0;
        }
    } else {
        s->stall_passes = 0;
    }
    return dir;
}

static void coast_all_locked(void) {
    for (int i = 0; i < NUM_CH; i++) {
        ch[i].mode = MODE_COAST;
    }
}

static void control_task(void *arg) {
    int pass = 0;
    for (;;) {
        ulTaskNotifyTake(pdTRUE, portMAX_DELAY);
        int fb[NUM_CH];
        for (int i = 0; i < NUM_CH; i++) {
            if (adc_oneshot_read(adc, adc_chan[i], &fb[i]) != ESP_OK) {
                fb[i] = 0;
            }
        }
        int dir[NUM_CH], level[NUM_CH];
        if (pass % AUX_PERIOD_PASSES == 0) {
            for (int i = 0; i < NUM_AUX; i++) {
                int v;
                if (adc_oneshot_read(adc, aux_chan[i], &v) == ESP_OK) {
                    aux_raw[i] = v;
                }
            }
        }
        portENTER_CRITICAL(&lock);
        int64_t now = esp_timer_get_time();
        if (watchdog_s > 0 && (now - last_set_us) > (int64_t)(watchdog_s * 1e6f)) {
            coast_all_locked();
        }
        pass++;
        for (int i = 0; i < NUM_CH; i++) {
            ch[i].fb = fb[i];
            advance_ramp(&ch[i], now);
            dir[i] = step_channel(&ch[i], pass, &level[i]);
            ch[i].level = dir[i] == 2 ? 0 : dir[i] * level[i];
        }
        if (trace_buf != NULL && trace_len < trace_want) {
            int16_t *t = trace_buf[trace_len++];
            t[0] = ch[trace_ch].fb;
            t[1] = (int16_t)lroundf(ch[trace_ch].ramp_target);
            t[2] = ch[trace_ch].level;
        }
        portEXIT_CRITICAL(&lock);
        for (int i = 0; i < NUM_CH; i++) {
            drive(i, dir[i], level[i]);
        }
    }
}

static void timer_cb(void *arg) {
    xTaskNotifyGive(task);
}

// ---- Python API ----------------------------------------------------------

static void check_inited(void) {
    if (!inited) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("call init() first"));
    }
}

static int get_ch(mp_obj_t o) {
    mp_int_t c = mp_obj_get_int(o);
    if (c < 0 || c >= NUM_CH) {
        mp_raise_ValueError(MP_ERROR_TEXT("channel 0..3"));
    }
    return c;
}

static void feed_watchdog(void) {
    last_set_us = esp_timer_get_time();
}

static void coast_all(void) {
    if (!inited) {
        return;
    }
    portENTER_CRITICAL(&lock);
    coast_all_locked();
    portEXIT_CRITICAL(&lock);
}

static mp_obj_t guard_del(mp_obj_t self) {
    coast_all();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(guard_del_obj, guard_del);

static const mp_rom_map_elem_t guard_locals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___del__), MP_ROM_PTR(&guard_del_obj) },
};
static MP_DEFINE_CONST_DICT(guard_locals, guard_locals_table);
static MP_DEFINE_CONST_OBJ_TYPE(guard_type, MP_QSTR_Guard, MP_TYPE_FLAG_NONE,
    locals_dict, &guard_locals);

static void hw_init(void) {
    ledc_timer_config_t tc = {
        .speed_mode = LEDC_LOW_SPEED_MODE,
        .duty_resolution = PWM_RES,
        .timer_num = LEDC_TIMER_3,
        .freq_hz = PWM_FREQ_HZ,
        .clk_cfg = LEDC_AUTO_CLK,
    };
    ESP_ERROR_CHECK(ledc_timer_config(&tc));
    for (int i = 0; i < NUM_CH; i++) {
        for (int p = 0; p < 2; p++) {
            ledc_channel_config_t cc = {
                .gpio_num = p ? CH_PINS[i].b : CH_PINS[i].a,
                .speed_mode = LEDC_LOW_SPEED_MODE,
                .channel = 2 * i + p,
                .timer_sel = LEDC_TIMER_3,
                .duty = 0,
                .hpoint = 0,
            };
            ESP_ERROR_CHECK(ledc_channel_config(&cc));
        }
    }
    adc_oneshot_unit_init_cfg_t uc = { .unit_id = ADC_UNIT_1 };
    ESP_ERROR_CHECK(adc_oneshot_new_unit(&uc, &adc));
    adc_oneshot_chan_cfg_t cc = { .atten = ADC_ATTEN_DB_12, .bitwidth = ADC_BITWIDTH_12 };
    for (int i = 0; i < NUM_CH; i++) {
        adc_unit_t unit;
        ESP_ERROR_CHECK(adc_oneshot_io_to_channel(CH_PINS[i].pot, &unit, &adc_chan[i]));
        ESP_ERROR_CHECK(adc_oneshot_config_channel(adc, adc_chan[i], &cc));
    }
    for (int i = 0; i < NUM_AUX; i++) {
        adc_unit_t unit;
        ESP_ERROR_CHECK(adc_oneshot_io_to_channel(AUX_PINS[i], &unit, &aux_chan[i]));
        // The battery table in robot/adc.py was measured at 0 dB.
        adc_oneshot_chan_cfg_t ac = { .atten = i == AUX_BATTERY ? ADC_ATTEN_DB_0 : cc.atten, .bitwidth = cc.bitwidth };
        ESP_ERROR_CHECK(adc_oneshot_config_channel(adc, aux_chan[i], &ac));
        adc_cali_curve_fitting_config_t cf = {
            .unit_id = ADC_UNIT_1, .chan = aux_chan[i], .atten = ac.atten, .bitwidth = ac.bitwidth,
        };
        if (adc_cali_create_scheme_curve_fitting(&cf, &aux_cali[i]) != ESP_OK) {
            aux_cali[i] = NULL;
        }
    }
    // Core 0, away from mp_task (core 1, prio 2), so the 1 kHz loop cannot starve the REPL.
    if (xTaskCreatePinnedToCore(control_task, "turtle_motor", 4096, NULL, CONTROL_PRIO, &task, 0) != pdPASS) {
        mp_raise_msg(&mp_type_RuntimeError, MP_ERROR_TEXT("motor task failed"));
    }
    const esp_timer_create_args_t ta = { .callback = timer_cb, .name = "turtle_motor" };
    ESP_ERROR_CHECK(esp_timer_create(&ta, &timer));
    ESP_ERROR_CHECK(esp_timer_start_periodic(timer, LOOP_PERIOD_US));
}

// init(): safe to call again after a soft reset (hardware is kept).
static mp_obj_t turtle_motor_init(void) {
    if (!inited) {
        feed_watchdog();
        coast_all_locked();
        hw_init();
        inited = true;
    }
    portENTER_CRITICAL(&lock);
    for (int i = 0; i < NUM_CH; i++) {
        ch[i].fault = false;
        ch[i].gap_dir = 0;
        ch[i].gap_level = 0;
        ch[i].gap_passes = 0;
    }
    portEXIT_CRITICAL(&lock);
    guard = mp_obj_malloc_with_finaliser(mp_obj_base_t, &guard_type);
    MP_STATE_VM(turtle_motor_guard) = guard;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_init_obj, turtle_motor_init);

static mp_obj_t turtle_motor_deinit(void) {
    coast_all();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_deinit_obj, turtle_motor_deinit);

static mp_obj_t turtle_motor_set(size_t n, const mp_obj_t *args) {
    check_inited();
    uint32_t w[NUM_CH];
    for (int i = 0; i < NUM_CH; i++) {
        w[i] = (uint32_t)mp_obj_get_int_truncated(args[i]);
    }
    portENTER_CRITICAL(&lock);
    for (int i = 0; i < NUM_CH; i++) {
        apply_word(&ch[i], w[i]);
    }
    feed_watchdog();
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(turtle_motor_set_obj, 4, 4, turtle_motor_set);

static mp_obj_t turtle_motor_set_target(mp_obj_t c_in, mp_obj_t pv_in) {
    check_inited();
    int c = get_ch(c_in);
    int pv = mp_obj_get_int(pv_in);
    portENTER_CRITICAL(&lock);
    enter_pv(&ch[c], pv);
    feed_watchdog();
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(turtle_motor_set_target_obj, turtle_motor_set_target);

static mp_obj_t turtle_motor_coast(mp_obj_t c_in) {
    return turtle_motor_set_target(c_in, MP_OBJ_NEW_SMALL_INT(PV_COAST));
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_motor_coast_obj, turtle_motor_coast);

static mp_obj_t turtle_motor_brake(mp_obj_t c_in) {
    return turtle_motor_set_target(c_in, MP_OBJ_NEW_SMALL_INT(PV_BRAKE));
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_motor_brake_obj, turtle_motor_brake);

static mp_obj_t turtle_motor_feedback(void) {
    check_inited();
    mp_obj_t t[NUM_CH];
    for (int i = 0; i < NUM_CH; i++) {
        t[i] = mp_obj_new_int(ch[i].fb);
    }
    return mp_obj_new_tuple(NUM_CH, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_feedback_obj, turtle_motor_feedback);

// aux() -> (battery_raw, rail_raw, light_raw), refreshed every AUX_PERIOD_PASSES
static mp_obj_t turtle_motor_aux(void) {
    check_inited();
    mp_obj_t t[NUM_AUX];
    for (int i = 0; i < NUM_AUX; i++) {
        t[i] = mp_obj_new_int(aux_raw[i]);
    }
    return mp_obj_new_tuple(NUM_AUX, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_aux_obj, turtle_motor_aux);

// aux_mv() -> the aux readings as calibrated pin millivolts (None where uncalibrated)
static mp_obj_t turtle_motor_aux_mv(void) {
    mp_obj_t t[NUM_AUX];
    for (int i = 0; i < NUM_AUX; i++) {
        int mv;
        t[i] = aux_cali[i] && adc_cali_raw_to_voltage(aux_cali[i], aux_raw[i], &mv) == ESP_OK
            ? mp_obj_new_int(mv) : mp_const_none;
    }
    return mp_obj_new_tuple(NUM_AUX, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_aux_mv_obj, turtle_motor_aux_mv);

static mp_obj_t turtle_motor_faults(void) {
    check_inited();
    mp_obj_t t[NUM_CH];
    for (int i = 0; i < NUM_CH; i++) {
        t[i] = mp_obj_new_bool(ch[i].fault);
    }
    return mp_obj_new_tuple(NUM_CH, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_faults_obj, turtle_motor_faults);

static mp_obj_t turtle_motor_clear_fault(mp_obj_t c_in) {
    check_inited();
    int c = get_ch(c_in);
    portENTER_CRITICAL(&lock);
    ch[c].fault = false;
    ch[c].gap_dir = 0;
    ch[c].gap_level = 0;
    ch[c].gap_passes = 0;
    ch[c].stall_passes = ch[c].hold_passes = 0;
    ch[c].capped = false;
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_motor_clear_fault_obj, turtle_motor_clear_fault);

// get_state() -> ((target, feedback, level, mode, fault), ...); mode 0 coast, 1 brake, 2 seek, 3 rotate
static mp_obj_t turtle_motor_get_state(void) {
    check_inited();
    channel_t snap[NUM_CH];
    portENTER_CRITICAL(&lock);
    memcpy(snap, ch, sizeof(snap));
    portEXIT_CRITICAL(&lock);
    mp_obj_t t[NUM_CH];
    for (int i = 0; i < NUM_CH; i++) {
        mp_obj_t e[5] = {
            mp_obj_new_int(snap[i].target), mp_obj_new_int(snap[i].fb),
            mp_obj_new_int(snap[i].level), mp_obj_new_int(snap[i].mode),
            mp_obj_new_bool(snap[i].fault),
        };
        t[i] = mp_obj_new_tuple(5, e);
    }
    return mp_obj_new_tuple(NUM_CH, t);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_get_state_obj, turtle_motor_get_state);

// trace(ch, ms): capture (fb, ramp_target, level) for channel ch once per pass for ms (max 2000)
static mp_obj_t turtle_motor_trace(mp_obj_t c_in, mp_obj_t ms_in) {
    int c = get_ch(c_in);
    mp_int_t ms = mp_obj_get_int(ms_in);
    int n = ms < 0 ? 0 : ms > TRACE_MAX ? TRACE_MAX : MS_TO_PASSES(ms);
    if (trace_buf == NULL) {
        trace_buf = heap_caps_malloc(sizeof(*trace_buf) * TRACE_MAX, MALLOC_CAP_SPIRAM | MALLOC_CAP_8BIT);
        if (trace_buf == NULL) {
            mp_raise_msg(&mp_type_MemoryError, MP_ERROR_TEXT("trace buffer"));
        }
    }
    portENTER_CRITICAL(&lock);
    trace_ch = c;
    trace_len = 0;
    trace_want = n;
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(turtle_motor_trace_obj, turtle_motor_trace);

// trace_data() -> None while capturing, else bytes of little-endian int16 (fb, ramp_target, level) triples
static mp_obj_t turtle_motor_trace_data(void) {
    portENTER_CRITICAL(&lock);
    int len = trace_len, want = trace_want;
    portEXIT_CRITICAL(&lock);
    if (len < want) {
        return mp_const_none;
    }
    return mp_obj_new_bytes((const byte *)trace_buf, len * sizeof(trace_buf[0]));
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_motor_trace_data_obj, turtle_motor_trace_data);

// tune(deadband=, hysteresis=, gain=, max_level=, watchdog=, invert=, kp=, ki=, kff=, min_level=, ramp=)
// -> dict of current values
static mp_obj_t turtle_motor_tune(size_t n, const mp_obj_t *pos, mp_map_t *kw) {
    for (size_t i = 0; i < kw->alloc; i++) {
        if (!mp_map_slot_is_filled(kw, i)) {
            continue;
        }
        qstr k = mp_obj_str_get_qstr(kw->table[i].key);
        mp_obj_t v = kw->table[i].value;
        if (k == MP_QSTR_deadband) {
            deadband = mp_obj_get_int(v);
        } else if (k == MP_QSTR_hysteresis) {
            hysteresis = mp_obj_get_int(v);
        } else if (k == MP_QSTR_gain) {
            gain = mp_obj_get_float(v);
        } else if (k == MP_QSTR_max_level) {
            max_level = mp_obj_get_int(v);
        } else if (k == MP_QSTR_watchdog) {
            watchdog_s = mp_obj_get_float(v);
        } else if (k == MP_QSTR_invert) {
            invert_mask = mp_obj_get_int(v) & 0xF;
        } else if (k == MP_QSTR_kp) {
            kp = mp_obj_get_float(v);
        } else if (k == MP_QSTR_ki) {
            ki = mp_obj_get_float(v);
        } else if (k == MP_QSTR_kff) {
            kff = mp_obj_get_float(v);
        } else if (k == MP_QSTR_min_level) {
            min_level = mp_obj_get_int(v);
        } else if (k == MP_QSTR_ramp) {
            ramp = mp_obj_get_int(v);
        } else {
            mp_raise_ValueError(MP_ERROR_TEXT("unknown tunable"));
        }
    }
    mp_obj_t d = mp_obj_new_dict(11);
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_deadband), mp_obj_new_int(deadband));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_hysteresis), mp_obj_new_int(hysteresis));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_gain), mp_obj_new_float(gain));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_max_level), mp_obj_new_int(max_level));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_watchdog), mp_obj_new_float(watchdog_s));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_invert), mp_obj_new_int(invert_mask));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_kp), mp_obj_new_float(kp));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_ki), mp_obj_new_float(ki));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_kff), mp_obj_new_float(kff));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_min_level), mp_obj_new_int(min_level));
    mp_obj_dict_store(d, MP_ROM_QSTR(MP_QSTR_ramp), mp_obj_new_int(ramp));
    return d;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(turtle_motor_tune_obj, 0, turtle_motor_tune);

static const mp_rom_map_elem_t module_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_turtle_motor) },
    { MP_ROM_QSTR(MP_QSTR_init), MP_ROM_PTR(&turtle_motor_init_obj) },
    { MP_ROM_QSTR(MP_QSTR_deinit), MP_ROM_PTR(&turtle_motor_deinit_obj) },
    { MP_ROM_QSTR(MP_QSTR_set), MP_ROM_PTR(&turtle_motor_set_obj) },
    { MP_ROM_QSTR(MP_QSTR_set_target), MP_ROM_PTR(&turtle_motor_set_target_obj) },
    { MP_ROM_QSTR(MP_QSTR_coast), MP_ROM_PTR(&turtle_motor_coast_obj) },
    { MP_ROM_QSTR(MP_QSTR_brake), MP_ROM_PTR(&turtle_motor_brake_obj) },
    { MP_ROM_QSTR(MP_QSTR_feedback), MP_ROM_PTR(&turtle_motor_feedback_obj) },
    { MP_ROM_QSTR(MP_QSTR_aux), MP_ROM_PTR(&turtle_motor_aux_obj) },
    { MP_ROM_QSTR(MP_QSTR_aux_mv), MP_ROM_PTR(&turtle_motor_aux_mv_obj) },
    { MP_ROM_QSTR(MP_QSTR_faults), MP_ROM_PTR(&turtle_motor_faults_obj) },
    { MP_ROM_QSTR(MP_QSTR_clear_fault), MP_ROM_PTR(&turtle_motor_clear_fault_obj) },
    { MP_ROM_QSTR(MP_QSTR_get_state), MP_ROM_PTR(&turtle_motor_get_state_obj) },
    { MP_ROM_QSTR(MP_QSTR_tune), MP_ROM_PTR(&turtle_motor_tune_obj) },
    { MP_ROM_QSTR(MP_QSTR_trace), MP_ROM_PTR(&turtle_motor_trace_obj) },
    { MP_ROM_QSTR(MP_QSTR_trace_data), MP_ROM_PTR(&turtle_motor_trace_data_obj) },
};
static MP_DEFINE_CONST_DICT(module_globals, module_globals_table);

const mp_obj_module_t turtle_motor_user_cmodule = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&module_globals,
};

MP_REGISTER_MODULE(MP_QSTR_turtle_motor, turtle_motor_user_cmodule);
