// turtle_mic: PDM microphone capture (data GPIO40, clock GPIO41) on I2S0, 16-bit mono PCM.
#include "py/runtime.h"
#include "py/mpthread.h"
#include "mic_capture.h"

static void check(esp_err_t err, const char *what) {
    if (err == ESP_ERR_INVALID_STATE) {
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("mic busy (voice is using it)"));
    }
    if (err != ESP_OK) {
        mp_raise_msg_varg(&mp_type_OSError, MP_ERROR_TEXT("%s: %s"), what, esp_err_to_name(err));
    }
}

// start(rate=16000, dsr=16, clk_inv=False, right=False): (re)open the mic.
// The PDM clock is rate * 64 * (2 if dsr == 16 else 1): 2.048 MHz at the defaults.
static mp_obj_t turtle_mic_start(size_t n_args, const mp_obj_t *pos_args, mp_map_t *kw_args) {
    enum { ARG_rate, ARG_dsr, ARG_clk_inv, ARG_right };
    static const mp_arg_t allowed[] = {
        { MP_QSTR_rate, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 16000} },
        { MP_QSTR_dsr, MP_ARG_KW_ONLY | MP_ARG_INT, {.u_int = 16} },
        { MP_QSTR_clk_inv, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = false} },
        { MP_QSTR_right, MP_ARG_KW_ONLY | MP_ARG_BOOL, {.u_bool = false} },
    };
    mp_arg_val_t args[MP_ARRAY_SIZE(allowed)];
    mp_arg_parse_all(n_args, pos_args, kw_args, MP_ARRAY_SIZE(allowed), allowed, args);
    mp_int_t dsr = args[ARG_dsr].u_int;
    if (dsr != 8 && dsr != 16) {
        mp_raise_ValueError(MP_ERROR_TEXT("dsr must be 8 or 16"));
    }

    check(mic_capture_open(MIC_OWNER_PYTHON, args[ARG_rate].u_int, dsr == 16, args[ARG_clk_inv].u_bool,
                           args[ARG_right].u_bool), "pdm rx");
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_KW(turtle_mic_start_obj, 0, turtle_mic_start);

// readinto(buf, timeout_ms=1000): fill buf with samples; returns bytes read. Other threads run meanwhile.
static mp_obj_t turtle_mic_readinto(size_t n_args, const mp_obj_t *args) {
    mp_buffer_info_t buf;
    mp_get_buffer_raise(args[0], &buf, MP_BUFFER_WRITE);
    uint32_t timeout_ms = n_args > 1 ? mp_obj_get_int(args[1]) : 1000;
    size_t got = 0;
    MP_THREAD_GIL_EXIT();
    esp_err_t err = mic_capture_read(MIC_OWNER_PYTHON, buf.buf, buf.len, &got, timeout_ms);
    MP_THREAD_GIL_ENTER();
    if (err == ESP_ERR_INVALID_STATE) {
        mp_raise_msg(&mp_type_OSError, MP_ERROR_TEXT("mic not started"));
    }
    if (err != ESP_OK && err != ESP_ERR_TIMEOUT) {
        check(err, "i2s_channel_read");
    }
    return mp_obj_new_int_from_uint(got);
}
static MP_DEFINE_CONST_FUN_OBJ_VAR_BETWEEN(turtle_mic_readinto_obj, 2, 3, turtle_mic_readinto);

// stop(): release I2S0 and the pins.
static mp_obj_t turtle_mic_stop(void) {
    mic_capture_close(MIC_OWNER_PYTHON);
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_mic_stop_obj, turtle_mic_stop);

static const mp_rom_map_elem_t turtle_mic_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_turtle_mic) },
    { MP_ROM_QSTR(MP_QSTR_start), MP_ROM_PTR(&turtle_mic_start_obj) },
    { MP_ROM_QSTR(MP_QSTR_readinto), MP_ROM_PTR(&turtle_mic_readinto_obj) },
    { MP_ROM_QSTR(MP_QSTR_stop), MP_ROM_PTR(&turtle_mic_stop_obj) },
};
static MP_DEFINE_CONST_DICT(turtle_mic_globals, turtle_mic_globals_table);

const mp_obj_module_t turtle_mic_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&turtle_mic_globals,
};
MP_REGISTER_MODULE(MP_QSTR_turtle_mic, turtle_mic_module);
