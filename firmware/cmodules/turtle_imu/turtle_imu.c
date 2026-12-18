// turtle_imu: ICM-40608 FIFO sampling + Fusion AHRS.
// A FreeRTOS task on core 1 drains the FIFO and runs one fusion step per 16-byte
// packet (dt = 1 ms). Python reads a snapshot copied under a spinlock.

#include <math.h>
#include <string.h>

#include "py/runtime.h"
#include "py/obj.h"
#include "py/mperrno.h"
#include "py/mphal.h"
#include "driver/i2c_master.h"
#include "freertos/FreeRTOS.h"
#include "freertos/task.h"
#include "freertos/idf_additions.h"

#include "Fusion.h"

#define IMU_ADDR 0x69
#define IMU_SDA 39
#define IMU_SCL 5
#define IMU_I2C_HZ 800000
#define IMU_TIMEOUT_MS 100

#define REG_FIFO_CONFIG 0x16
#define REG_FIFO_COUNT 0x2E
#define REG_FIFO_DATA 0x30
#define REG_PWR_MGMT0 0x4E
#define REG_GYRO_CONFIG0 0x4F
#define REG_FIFO_CONFIG1 0x5F
#define REG_DEVICE_CONFIG 0x11

#define PACKET_LEN 16
#define FIFO_SIZE 2048
#define READ_CHUNK (PACKET_LEN * 32)
#define POLL_MS 4
#define TASK_PRIO 5
#define TASK_CORE 0  // not core 1, where mp_task (prio 2) runs
#define ERR_BACKOFF_MS 100
#define MAX_ERRORS 50
#define STOP_WAIT_MS 500
#define TASK_STACK 6144

#define ACCEL_G_PER_LSB (1.0f / 2048.0f)
#define GYRO_DPS_PER_LSB (1.0f / 16.4f)
#define SAMPLE_HZ 1000
#define DT (1.0f / SAMPLE_HZ)
#define CALIB_SAMPLES 500
#define VEL_GATE_G 2.0f
#define G_CM_S2 981.0f

// Dead-axis detection: an axis pinned at full scale for DEAD_SAT_SAMPLES packets while the
// other two axes still read about 1 g. The latch clears after as long without saturation.
#define SAT_G (32700.0f * ACCEL_G_PER_LSB)
#define DEAD_SAT_SAMPLES 1000
#define DEAD_OTHER_MIN_G 0.5f
#define DEAD_OTHER_MAX_G 1.5f
#define GRAVITY_MIN_G 0.05f  // below this the AHRS gravity has no usable sign on the dead axis
#define DEAD_AUTO (-2)
#define DEAD_NONE (-1)

typedef struct {
    float chip_a[3], chip_g[3];  // offset-corrected, raw chip axes
    float a[3], g[3];            // status frame (rotated 180 deg about chip Y)
    float rpy[3], e[3], v[3], d[3];
    float temp;
    bool flags[4];
    int8_t dead;  // reconstructed chip axis 0..2, or DEAD_NONE
} imu_snapshot_t;

static portMUX_TYPE lock = portMUX_INITIALIZER_UNLOCKED;
static imu_snapshot_t snap;
static float cal_off[3] = {0, 0, 0}, cal_scale[3] = {1, 1, 1};  // per-axis accel cal, chip axes
static float offs[6];  // accel xyz (g), gyro xyz (dps), chip axes
static bool cmd_reset, cmd_heading, cmd_clear_offset, cmd_calibrate, calib_done;
static float cmd_heading_deg;
// 180 degree rotation about chip Y: (x, y, z) -> (-x, y, -z)
static const float axis_sign[3] = {-1.0f, 1.0f, -1.0f};
static volatile int8_t dead_mode = DEAD_AUTO;  // DEAD_AUTO, DEAD_NONE or forced chip axis 0..2

static volatile bool running, stop_req, task_done, bus_failed;
static i2c_master_bus_handle_t bus;
static i2c_master_dev_handle_t dev;

static esp_err_t reg_write(uint8_t reg, const uint8_t *data, size_t n) {
    uint8_t buf[4] = {reg};
    memcpy(buf + 1, data, n);
    return i2c_master_transmit(dev, buf, n + 1, IMU_TIMEOUT_MS);
}

static esp_err_t reg_write1(uint8_t reg, uint8_t val) {
    return reg_write(reg, &val, 1);
}

static esp_err_t reg_read(uint8_t reg, uint8_t *data, size_t n) {
    return i2c_master_transmit_receive(dev, &reg, 1, data, n, IMU_TIMEOUT_MS);
}

static esp_err_t chip_init(void) {
    static const uint8_t cfg[3] = {0x06, 0x06, 0x00};  // gyro 2000dps/1k, accel 16g/1k, GYRO_CONFIG1
    esp_err_t err;
    if ((err = reg_write1(REG_DEVICE_CONFIG, 0x01)) != ESP_OK) {
        return err;
    }
    vTaskDelay(pdMS_TO_TICKS(500));
    if ((err = reg_write1(REG_PWR_MGMT0, 0x0F)) != ESP_OK) {
        return err;
    }
    vTaskDelay(pdMS_TO_TICKS(10));
    if ((err = reg_write(REG_GYRO_CONFIG0, cfg, 3)) != ESP_OK) {
        return err;
    }
    if ((err = reg_write1(REG_FIFO_CONFIG, 0x40)) != ESP_OK) {
        return err;
    }
    return reg_write1(REG_FIFO_CONFIG1, 0x07);
}

static void fifo_flush(void) {
    reg_write1(REG_FIFO_CONFIG, 0x00);
    reg_write1(REG_FIFO_CONFIG, 0x40);
}

static inline int16_t be16(const uint8_t *p) {
    return (int16_t)((p[0] << 8) | p[1]);
}

static inline FusionVector vec(const float *v) {
    return (FusionVector){.array = {v[0], v[1], v[2]}};
}

typedef struct {
    FusionAhrs ahrs;
    FusionOffset offset;
    float v[3], d[3];
    float calib_sum[6];
    int calib_n;
    int sat_n[3];       // consecutive saturated samples per chip axis
    int clear_n;        // consecutive samples with no saturated axis
    int8_t auto_dead;   // latched auto-detected chip axis, or DEAD_NONE
    float last_a[3];    // previous accel in the status frame, for the dead-axis sign
} fusion_state_t;

static void fusion_init(fusion_state_t *s) {
    const FusionAhrsSettings settings = {
        .convention = FusionConventionNwu,
        .gain = 0.5f,
        .gyroscopeRange = 2000.0f,
        .accelerationRejection = 10.0f,
        .magneticRejection = 10.0f,
        .recoveryTriggerPeriod = 5 * SAMPLE_HZ,
    };
    memset(s, 0, sizeof(*s));
    s->auto_dead = DEAD_NONE;
    FusionOffsetInitialise(&s->offset, SAMPLE_HZ);
    FusionAhrsInitialise(&s->ahrs);
    FusionAhrsSetSettings(&s->ahrs, &settings);
}

// Applies pending commands from Python. Called once per packet.
static void apply_commands(fusion_state_t *s) {
    bool reset, heading, clear, calibrate;
    float heading_deg;
    portENTER_CRITICAL(&lock);
    reset = cmd_reset; heading = cmd_heading; clear = cmd_clear_offset; calibrate = cmd_calibrate;
    heading_deg = cmd_heading_deg;
    cmd_reset = cmd_heading = cmd_clear_offset = cmd_calibrate = false;
    if (clear) {
        memset(offs, 0, sizeof(offs));
    }
    portEXIT_CRITICAL(&lock);

    if (reset) {
        FusionAhrsReset(&s->ahrs);
        memset(s->v, 0, sizeof(s->v));
        memset(s->d, 0, sizeof(s->d));
    }
    if (heading) {
        FusionAhrsSetHeading(&s->ahrs, heading_deg);
    }
    if (calibrate) {
        memset(s->calib_sum, 0, sizeof(s->calib_sum));
        s->calib_n = 1;
    }
}

// Latches auto-detected dead axis from raw chip accel (g). Called once per packet.
static void detect_dead_axis(fusion_state_t *s, const float *raw) {
    bool any_sat = false;
    for (int i = 0; i < 3; i++) {
        bool sat = fabsf(raw[i]) >= SAT_G;
        s->sat_n[i] = sat ? s->sat_n[i] + 1 : 0;
        any_sat |= sat;
    }
    s->clear_n = any_sat ? 0 : s->clear_n + 1;
    if (s->auto_dead != DEAD_NONE) {
        if (s->clear_n > DEAD_SAT_SAMPLES) {
            s->auto_dead = DEAD_NONE;
        }
        return;
    }
    for (int i = 0; i < 3; i++) {
        if (s->sat_n[i] <= DEAD_SAT_SAMPLES) {
            continue;
        }
        float a = raw[(i + 1) % 3], b = raw[(i + 2) % 3];
        float mag = sqrtf(a * a + b * b);
        if (mag >= DEAD_OTHER_MIN_G && mag <= DEAD_OTHER_MAX_G) {
            s->auto_dead = i;
        }
    }
}

static int active_dead_axis(const fusion_state_t *s) {
    return dead_mode == DEAD_AUTO ? s->auto_dead : dead_mode;
}

// Replaces the dead chip axis with +-sqrt(max(0, 1 - a1^2 - a2^2)) (g). The sign comes from the
// AHRS's own direction of gravity (status frame, as the AHRS is fed): it integrates the gyro
// through every sample, so it follows a tilt either way through level, slow or fast, and holds
// while a tilt is held. While the AHRS has no opinion (near level) the previous accel vector
// turned by this sample's gyro rotation (v' = v - (w x v) dt) decides. Above 1 g in the other
// two axes the value clamps to 0 and Fusion's acceleration rejection takes over.
static void reconstruct_dead_axis(const fusion_state_t *s, int dead, float *chip_a, const float *chip_g) {
    int j = (dead + 1) % 3, k = (dead + 2) % 3;
    float mag = sqrtf(fmaxf(0.0f, 1.0f - chip_a[j] * chip_a[j] - chip_a[k] * chip_a[k]));
    float predicted = FusionAhrsGetGravity(&s->ahrs).array[dead];
    if (fabsf(predicted) < GRAVITY_MIN_G) {
        const float to_rad = (float)M_PI / 180.0f;
        float wj = axis_sign[j] * chip_g[j] * to_rad, wk = axis_sign[k] * chip_g[k] * to_rad;
        const float *v = s->last_a;
        predicted = v[dead] - (wj * v[k] - wk * v[j]) * DT;
    }
    chip_a[dead] = (predicted < 0.0f ? -1.0f : 1.0f) * axis_sign[dead] * mag;
}

// Averages CALIB_SAMPLES chip-frame samples; chip z is referenced to -1 g so
// that status az reads +1 g when resting (the chip is mounted upside down).
static void calibrate_step(fusion_state_t *s, const float *raw) {
    for (int i = 0; i < 6; i++) {
        s->calib_sum[i] += raw[i];
    }
    if (s->calib_n++ < CALIB_SAMPLES) {
        return;
    }
    portENTER_CRITICAL(&lock);
    for (int i = 0; i < 6; i++) {
        offs[i] = s->calib_sum[i] / CALIB_SAMPLES;
    }
    offs[2] += 1.0f;
    int dead = active_dead_axis(s);
    if (dead != DEAD_NONE) {
        offs[dead] = 0.0f;  // the pinned reading is not an offset
    }
    calib_done = true;
    portEXIT_CRITICAL(&lock);
    s->calib_n = 0;
}

// ICM-426xx writes 0x8000 into a field with no valid sample; such packets are dropped.
static bool packet_valid(const uint8_t *p) {
    if ((p[0] & 0x60) != 0x60) {  // header: accel and gyro both present
        return false;
    }
    for (int i = 0; i < 6; i++) {
        if (be16(p + 1 + 2 * i) == INT16_MIN) {
            return false;
        }
    }
    return true;
}

static void process_packet(fusion_state_t *s, const uint8_t *p) {
    if (!packet_valid(p)) {
        return;
    }
    float raw[6] = {
        be16(p + 1) * ACCEL_G_PER_LSB, be16(p + 3) * ACCEL_G_PER_LSB, be16(p + 5) * ACCEL_G_PER_LSB,
        be16(p + 7) * GYRO_DPS_PER_LSB, be16(p + 9) * GYRO_DPS_PER_LSB, be16(p + 11) * GYRO_DPS_PER_LSB,
    };

    apply_commands(s);
    detect_dead_axis(s, raw);  // on uncorrected values: saturation is a raw property
    float co[3], cs[3];
    portENTER_CRITICAL(&lock);
    memcpy(co, cal_off, sizeof(co));
    memcpy(cs, cal_scale, sizeof(cs));
    portEXIT_CRITICAL(&lock);
    for (int i = 0; i < 3; i++) {
        raw[i] = (raw[i] - co[i]) / cs[i];
    }
    if (s->calib_n > 0) {
        calibrate_step(s, raw);
        return;
    }

    float o[6];
    portENTER_CRITICAL(&lock);
    memcpy(o, offs, sizeof(o));
    portEXIT_CRITICAL(&lock);

    imu_snapshot_t n = {0};
    for (int i = 0; i < 3; i++) {
        n.chip_a[i] = raw[i] - o[i];
        n.chip_g[i] = raw[3 + i] - o[3 + i];
    }
    int dead = active_dead_axis(s);
    n.dead = dead;
    if (dead != DEAD_NONE) {
        reconstruct_dead_axis(s, dead, n.chip_a, n.chip_g);
    }
    for (int i = 0; i < 3; i++) {
        n.a[i] = axis_sign[i] * n.chip_a[i];
        n.g[i] = axis_sign[i] * n.chip_g[i];
        s->last_a[i] = n.a[i];
    }

    FusionVector gyro = FusionOffsetUpdate(&s->offset, vec(n.g));
    FusionAhrsUpdateNoMagnetometer(&s->ahrs, gyro, vec(n.a), DT);

    FusionEuler eul = FusionQuaternionToEuler(FusionAhrsGetQuaternion(&s->ahrs));
    FusionVector e = FusionAhrsGetEarthAcceleration(&s->ahrs);
    n.rpy[0] = eul.angle.roll;
    n.rpy[1] = eul.angle.pitch;
    n.rpy[2] = eul.angle.yaw;
    memcpy(n.e, e.array, sizeof(n.e));

    float mag = sqrtf(n.a[0] * n.a[0] + n.a[1] * n.a[1] + n.a[2] * n.a[2]);
    for (int i = 0; i < 3; i++) {
        if (mag >= VEL_GATE_G) {
            s->v[i] += n.e[i] * G_CM_S2 * DT;
            s->d[i] += s->v[i] * DT;
        } else {
            s->v[i] = 0.0f;
        }
    }
    memcpy(n.v, s->v, sizeof(n.v));
    memcpy(n.d, s->d, sizeof(n.d));

    FusionAhrsFlags f = FusionAhrsGetFlags(&s->ahrs);
    n.flags[0] = f.initialising;
    n.flags[1] = f.angularRateRecovery;
    n.flags[2] = f.accelerationRecovery;
    n.flags[3] = f.magneticRecovery;
    n.temp = (int8_t)p[13] / 2.07f + 25.0f;

    portENTER_CRITICAL(&lock);
    snap = n;
    portEXIT_CRITICAL(&lock);
}

// Drains the FIFO; returns false on a bus error.
static bool drain_fifo(fusion_state_t *s) {
    static uint8_t buf[READ_CHUNK];
    uint8_t cnt[2];
    if (reg_read(REG_FIFO_COUNT, cnt, 2) != ESP_OK) {
        return false;
    }
    size_t count = (cnt[0] << 8) | cnt[1];
    if (count > FIFO_SIZE - PACKET_LEN) {
        fifo_flush();
        return true;
    }
    count -= count % PACKET_LEN;
    while (count > 0) {
        size_t n = count < READ_CHUNK ? count : READ_CHUNK;
        if (reg_read(REG_FIFO_DATA, buf, n) != ESP_OK) {
            return false;
        }
        for (size_t i = 0; i < n; i += PACKET_LEN) {
            if (!(buf[i] & 0x80)) {  // bit 7 set = FIFO-empty marker
                process_packet(s, buf + i);
            }
        }
        count -= n;
    }
    return true;
}

static void imu_task(void *arg) {
    static fusion_state_t s;
    fusion_init(&s);
    fifo_flush();
    int errors = 0;
    while (!stop_req) {
        if (drain_fifo(&s)) {
            errors = 0;
            vTaskDelay(pdMS_TO_TICKS(POLL_MS));
        } else if (++errors >= MAX_ERRORS) {
            bus_failed = true;  // give up rather than hammer a dead bus
            break;
        } else {
            vTaskDelay(pdMS_TO_TICKS(ERR_BACKOFF_MS));
        }
    }
    reg_write1(REG_PWR_MGMT0, 0x20);
    task_done = true;
    vTaskDelete(NULL);
}

static void bus_close(void) {
    if (dev) {
        i2c_master_bus_rm_device(dev);
        dev = NULL;
    }
    if (bus) {
        i2c_del_master_bus(bus);
        bus = NULL;
    }
}

static mp_obj_t imu_start(void) {
    if (running) {
        if (bus_failed) {
            mp_raise_OSError(MP_EIO);  // sampling task gave up; call stop() first
        }
        return mp_const_none;
    }
    i2c_master_bus_config_t bus_cfg = {
        .i2c_port = I2C_NUM_0,
        .sda_io_num = IMU_SDA,
        .scl_io_num = IMU_SCL,
        .clk_source = I2C_CLK_SRC_DEFAULT,
        .glitch_ignore_cnt = 7,
        .flags.enable_internal_pullup = true,
    };
    i2c_device_config_t dev_cfg = {
        .dev_addr_length = I2C_ADDR_BIT_LEN_7,
        .device_address = IMU_ADDR,
        .scl_speed_hz = IMU_I2C_HZ,
    };
    esp_err_t err = i2c_new_master_bus(&bus_cfg, &bus);
    if (err == ESP_OK) {
        err = i2c_master_bus_add_device(bus, &dev_cfg, &dev);
    }
    if (err == ESP_OK) {
        err = chip_init();
    }
    if (err != ESP_OK) {
        bus_close();
        mp_raise_OSError(MP_EIO);
    }

    memset(&snap, 0, sizeof(snap));
    snap.dead = DEAD_NONE;
    memset(offs, 0, sizeof(offs));
    cmd_reset = cmd_heading = cmd_clear_offset = cmd_calibrate = calib_done = false;
    stop_req = task_done = bus_failed = false;
    if (xTaskCreatePinnedToCore(imu_task, "turtle_imu", TASK_STACK, NULL, TASK_PRIO, NULL, TASK_CORE) != pdPASS) {
        bus_close();
        mp_raise_OSError(MP_ENOMEM);
    }
    running = true;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_start_obj, imu_start);

static mp_obj_t imu_stop(void) {
    if (!running) {
        return mp_const_none;
    }
    stop_req = true;
    for (int i = 0; i < STOP_WAIT_MS / 5 && !task_done; i++) {
        mp_hal_delay_ms(5);
    }
    if (!task_done) {
        mp_raise_OSError(MP_ETIMEDOUT);
    }
    bus_close();
    running = false;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_stop_obj, imu_stop);

static imu_snapshot_t get_snapshot(void) {
    imu_snapshot_t c;
    portENTER_CRITICAL(&lock);
    c = snap;
    portEXIT_CRITICAL(&lock);
    return c;
}

static mp_obj_t tuple3(const float *v) {
    mp_obj_t items[3] = {
        mp_obj_new_float(v[0]), mp_obj_new_float(v[1]), mp_obj_new_float(v[2])
    };
    return mp_obj_new_tuple(3, items);
}

static mp_obj_t dead_name(int dead) {
    static const char names[] = "xyz";
    return dead == DEAD_NONE ? mp_const_none : mp_obj_new_str(&names[dead], 1);
}

static mp_obj_t imu_status(void) {
    static const qstr keys[8][3] = {
        {MP_QSTR_ax, MP_QSTR_ay, MP_QSTR_az}, {MP_QSTR_gx, MP_QSTR_gy, MP_QSTR_gz},
        {MP_QSTR_r, MP_QSTR_p, MP_QSTR_y}, {MP_QSTR_ex, MP_QSTR_ey, MP_QSTR_ez},
        {MP_QSTR_vx, MP_QSTR_vy, MP_QSTR_vz}, {MP_QSTR_dx, MP_QSTR_dy, MP_QSTR_dz},
    };
    imu_snapshot_t c = get_snapshot();
    const float *vals[6] = {c.a, c.g, c.rpy, c.e, c.v, c.d};
    mp_obj_t dict = mp_obj_new_dict(19);
    for (int i = 0; i < 6; i++) {
        for (int j = 0; j < 3; j++) {
            mp_obj_dict_store(dict, MP_OBJ_NEW_QSTR(keys[i][j]), mp_obj_new_float(vals[i][j]));
        }
    }
    mp_obj_dict_store(dict, MP_OBJ_NEW_QSTR(MP_QSTR_dead), dead_name(c.dead));
    return dict;
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_status_obj, imu_status);

// dead_axis(): the axis currently reconstructed ('x', 'y', 'z') or None.
// dead_axis(None) disables reconstruction, dead_axis('x'|'y'|'z') forces it, dead_axis('auto') restores detection.
static mp_obj_t imu_dead_axis(size_t n_args, const mp_obj_t *args) {
    if (n_args == 0) {
        return dead_name(get_snapshot().dead);
    }
    int mode = DEAD_NONE;
    if (args[0] != mp_const_none) {
        const char *s = mp_obj_str_get_str(args[0]);
        if (strcmp(s, "auto") == 0) {
            mode = DEAD_AUTO;
        } else if (strlen(s) == 1 && s[0] >= 'x' && s[0] <= 'z') {
            mode = s[0] - 'x';
        } else {
            mp_raise_ValueError(MP_ERROR_TEXT("None, 'x', 'y', 'z' or 'auto'"));
        }
    }
    dead_mode = mode;
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(imu_dead_axis_obj, 0, 1, imu_dead_axis);

static mp_obj_t imu_set_heading(mp_obj_t deg) {
    float h = mp_obj_get_float_to_f(deg);
    portENTER_CRITICAL(&lock);
    cmd_heading_deg = h;
    cmd_heading = true;
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(imu_set_heading_obj, imu_set_heading);

static mp_obj_t imu_accel(void) {
    return tuple3(get_snapshot().chip_a);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_accel_obj, imu_accel);

static mp_obj_t imu_gyro(void) {
    return tuple3(get_snapshot().chip_g);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_gyro_obj, imu_gyro);

// (ax, ay, az, gx, gy, gz, r, p): accel (-x,-y,+z), raw chip gyro, accel-only angles in degrees.
static mp_obj_t imu_values(void) {
    imu_snapshot_t c = get_snapshot();
    float ax = -c.chip_a[0], ay = -c.chip_a[1], az = c.chip_a[2];
    float r = atanf(ay / az) * (180.0f / (float)M_PI);
    float p = -atanf(ax / sqrtf(ay * ay + az * az)) * (180.0f / (float)M_PI);
    mp_obj_t items[8] = {
        mp_obj_new_float(ax), mp_obj_new_float(ay), mp_obj_new_float(az),
        mp_obj_new_float(c.chip_g[0]), mp_obj_new_float(c.chip_g[1]), mp_obj_new_float(c.chip_g[2]),
        mp_obj_new_float(r), mp_obj_new_float(p),
    };
    return mp_obj_new_tuple(8, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_values_obj, imu_values);

static mp_obj_t imu_rpy(void) {
    return tuple3(get_snapshot().rpy);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_rpy_obj, imu_rpy);

static mp_obj_t imu_temp(void) {
    return mp_obj_new_float(get_snapshot().temp);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_temp_obj, imu_temp);

static mp_obj_t imu_get_flag(void) {
    imu_snapshot_t c = get_snapshot();
    mp_obj_t items[4];
    for (int i = 0; i < 4; i++) {
        items[i] = mp_obj_new_bool(c.flags[i]);
    }
    return mp_obj_new_tuple(4, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_get_flag_obj, imu_get_flag);

// Re-initialises fusion (orientation, velocity, distance); offsets are kept.
static mp_obj_t imu_reset(void) {
    portENTER_CRITICAL(&lock);
    cmd_reset = true;
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_reset_obj, imu_reset);

// Averages 500 samples at rest and stores them as offsets; returns the six offsets.
static mp_obj_t imu_offset(void) {
    if (!running || bus_failed) {
        mp_raise_OSError(MP_ENODEV);
    }
    portENTER_CRITICAL(&lock);
    cmd_calibrate = true;
    calib_done = false;
    portEXIT_CRITICAL(&lock);
    for (int i = 0; i < 400 && !calib_done; i++) {
        mp_hal_delay_ms(5);
    }
    if (!calib_done) {
        mp_raise_OSError(MP_ETIMEDOUT);
    }
    float o[6];
    portENTER_CRITICAL(&lock);
    memcpy(o, offs, sizeof(o));
    portEXIT_CRITICAL(&lock);
    mp_obj_t items[2] = {tuple3(o), tuple3(o + 3)};
    return mp_obj_new_tuple(2, items);
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_offset_obj, imu_offset);

// cal() returns (offset, scale); cal(offset=, scale=) sets either; corrected = (raw - offset) / scale.
static mp_obj_t imu_cal(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_offset, ARG_scale };
    static const mp_arg_t allowed[] = {
        {MP_QSTR_offset, MP_ARG_OBJ, {.u_obj = mp_const_none}},
        {MP_QSTR_scale, MP_ARG_OBJ, {.u_obj = mp_const_none}},
    };
    mp_arg_val_t a[2];
    mp_arg_parse_all(n_args, pos_args, kw_args, 2, allowed, a);
    float off[3], sc[3];
    bool set_off = a[ARG_offset].u_obj != mp_const_none, set_sc = a[ARG_scale].u_obj != mp_const_none;
    if (set_off || set_sc) {
        mp_obj_t *items;
        if (set_off) {
            mp_obj_get_array_fixed_n(a[ARG_offset].u_obj, 3, &items);
            for (int i = 0; i < 3; i++) {
                off[i] = mp_obj_get_float_to_f(items[i]);
            }
        }
        if (set_sc) {
            mp_obj_get_array_fixed_n(a[ARG_scale].u_obj, 3, &items);
            for (int i = 0; i < 3; i++) {
                sc[i] = mp_obj_get_float_to_f(items[i]);
                if (!(sc[i] >= 0.5f && sc[i] <= 2.0f)) {
                    mp_raise_ValueError(MP_ERROR_TEXT("scale out of range"));
                }
            }
        }
        portENTER_CRITICAL(&lock);
        if (set_off) {
            memcpy(cal_off, off, sizeof(off));
        }
        if (set_sc) {
            memcpy(cal_scale, sc, sizeof(sc));
        }
        portEXIT_CRITICAL(&lock);
    }
    portENTER_CRITICAL(&lock);
    memcpy(off, cal_off, sizeof(off));
    memcpy(sc, cal_scale, sizeof(sc));
    portEXIT_CRITICAL(&lock);
    mp_obj_t items2[2] = {tuple3(off), tuple3(sc)};
    return mp_obj_new_tuple(2, items2);
}
static MP_DEFINE_CONST_FUN_OBJ_KW(imu_cal_obj, 0, imu_cal);

static mp_obj_t imu_clear_offset(void) {
    portENTER_CRITICAL(&lock);
    cmd_clear_offset = true;
    portEXIT_CRITICAL(&lock);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(imu_clear_offset_obj, imu_clear_offset);

static const mp_rom_map_elem_t imu_globals_table[] = {
    {MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_turtle_imu)},
    {MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&imu_start_obj)},
    {MP_ROM_QSTR(MP_QSTR_stop), MP_ROM_PTR(&imu_stop_obj)},
    {MP_ROM_QSTR(MP_QSTR_status), MP_ROM_PTR(&imu_status_obj)},
    {MP_ROM_QSTR(MP_QSTR_set_heading), MP_ROM_PTR(&imu_set_heading_obj)},
    {MP_ROM_QSTR(MP_QSTR_dead_axis), MP_ROM_PTR(&imu_dead_axis_obj)},
    {MP_ROM_QSTR(MP_QSTR_accel), MP_ROM_PTR(&imu_accel_obj)},
    {MP_ROM_QSTR(MP_QSTR_gyro), MP_ROM_PTR(&imu_gyro_obj)},
    {MP_ROM_QSTR(MP_QSTR_values), MP_ROM_PTR(&imu_values_obj)},
    {MP_ROM_QSTR(MP_QSTR_rpy), MP_ROM_PTR(&imu_rpy_obj)},
    {MP_ROM_QSTR(MP_QSTR_temp), MP_ROM_PTR(&imu_temp_obj)},
    {MP_ROM_QSTR(MP_QSTR_get_flag), MP_ROM_PTR(&imu_get_flag_obj)},
    {MP_ROM_QSTR(MP_QSTR_reset), MP_ROM_PTR(&imu_reset_obj)},
    {MP_ROM_QSTR(MP_QSTR_offset), MP_ROM_PTR(&imu_offset_obj)},
    {MP_ROM_QSTR(MP_QSTR_cal), MP_ROM_PTR(&imu_cal_obj)},
    {MP_ROM_QSTR(MP_QSTR_clear_offset), MP_ROM_PTR(&imu_clear_offset_obj)},
};
static MP_DEFINE_CONST_DICT(imu_globals, imu_globals_table);

const mp_obj_module_t turtle_imu_module = {
    .base = {&mp_type_module},
    .globals = (mp_obj_dict_t *)&imu_globals,
};

MP_REGISTER_MODULE(MP_QSTR_turtle_imu, turtle_imu_module);
