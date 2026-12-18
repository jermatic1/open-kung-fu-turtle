// turtle_sys: system helpers not exposed by stock MicroPython.
#include "py/mpstate.h"
#include "py/mpthread.h"
#include "py/runtime.h"
#include "py/mphal.h"
#include "soc/usb_serial_jtag_reg.h"
#include "driver/gpio.h"
#include "driver/touch_sensor.h"

// The thread interrupt() targets; NULL means the main thread.
static mp_state_thread_t *target;

// target(): make interrupt() raise in the calling thread (which must outlive its use).
static mp_obj_t turtle_sys_target(void) {
    target = mp_thread_get_state();
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_sys_target_obj, turtle_sys_target);

// interrupt(): raise KeyboardInterrupt in the target thread, as Ctrl-C on the REPL does.
static mp_obj_t turtle_sys_interrupt(void) {
    if (target == NULL) {
        mp_sched_keyboard_interrupt();
    } else {
        MP_STATE_VM(mp_kbd_exception).traceback_data = NULL;
        target->mp_pending_exception = MP_OBJ_FROM_PTR(&MP_STATE_VM(mp_kbd_exception));
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_sys_interrupt_obj, turtle_sys_interrupt);

// usb_connected(): True while a USB host is attached to the Serial/JTAG port: the host sends a
// start-of-frame every millisecond, which advances the peripheral's frame counter. (The IDF's
// usb_serial_jtag_is_connected() watches the SOF interrupt flag, which stays clear here.)
static mp_obj_t turtle_sys_usb_connected(void) {
    uint32_t before = REG_READ(USB_SERIAL_JTAG_FRAM_NUM_REG);
    mp_hal_delay_ms(10);
    return mp_obj_new_bool(REG_READ(USB_SERIAL_JTAG_FRAM_NUM_REG) != before);
}
static MP_DEFINE_CONST_FUN_OBJ_0(turtle_sys_usb_connected_obj, turtle_sys_usb_connected);

// Keep held GPIO levels through deep sleep (machine.Pin(..., hold=True) alone only holds while
// awake). The port's esp32.gpio_deep_sleep_hold is compiled out for this chip.
static mp_obj_t turtle_sys_deep_sleep_hold(mp_obj_t enable) {
    if (mp_obj_is_true(enable)) {
        gpio_deep_sleep_hold_en();
    } else {
        gpio_deep_sleep_hold_dis();
    }
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_1(turtle_sys_deep_sleep_hold_obj, turtle_sys_deep_sleep_hold);

// Arm one touch pad (TOUCH_PAD_NUMn) as the deep-sleep wake source: the pad wakes the chip
// once its reading rises more than `threshold` counts above the benchmark the sleep measurement
// settles on. The port's esp32.wake_on_touch() only enables the wake source; this chip also
// needs a sleep channel and its threshold.
static mp_obj_t turtle_sys_touch_wake(mp_obj_t pad, mp_obj_t threshold) {
    touch_pad_t p = mp_obj_get_int(pad);
    check_esp_err(touch_pad_sleep_channel_enable(p, true));
    check_esp_err(touch_pad_sleep_set_threshold(p, mp_obj_get_int(threshold)));
    return mp_const_none;
}
static MP_DEFINE_CONST_FUN_OBJ_2(turtle_sys_touch_wake_obj, turtle_sys_touch_wake);

static const mp_rom_map_elem_t turtle_sys_globals_table[] = {
    { MP_ROM_QSTR(MP_QSTR___name__), MP_ROM_QSTR(MP_QSTR_turtle_sys) },
    { MP_ROM_QSTR(MP_QSTR_target), MP_ROM_PTR(&turtle_sys_target_obj) },
    { MP_ROM_QSTR(MP_QSTR_interrupt), MP_ROM_PTR(&turtle_sys_interrupt_obj) },
    { MP_ROM_QSTR(MP_QSTR_usb_connected), MP_ROM_PTR(&turtle_sys_usb_connected_obj) },
    { MP_ROM_QSTR(MP_QSTR_deep_sleep_hold), MP_ROM_PTR(&turtle_sys_deep_sleep_hold_obj) },
    { MP_ROM_QSTR(MP_QSTR_touch_wake), MP_ROM_PTR(&turtle_sys_touch_wake_obj) },
};
static MP_DEFINE_CONST_DICT(turtle_sys_globals, turtle_sys_globals_table);

const mp_obj_module_t turtle_sys_module = {
    .base = { &mp_type_module },
    .globals = (mp_obj_dict_t *)&turtle_sys_globals,
};
MP_REGISTER_MODULE(MP_QSTR_turtle_sys, turtle_sys_module);
