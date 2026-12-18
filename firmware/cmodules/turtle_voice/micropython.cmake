add_library(usermod_turtle_voice INTERFACE)
target_sources(usermod_turtle_voice INTERFACE ${CMAKE_CURRENT_LIST_DIR}/turtle_voice.c)
target_include_directories(usermod_turtle_voice INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}
    ${CMAKE_CURRENT_LIST_DIR}/../turtle_mic
)

# esp-sr is built from the turtle_sr wrapper component, but the MicroPython
# main component's requirements are fixed, so link the esp-sr library here.
idf_component_get_property(_esp_sr_lib espressif__esp-sr COMPONENT_LIB)
target_link_libraries(usermod_turtle_voice INTERFACE ${_esp_sr_lib})
target_link_libraries(usermod INTERFACE usermod_turtle_voice)

# The qstr preprocessor only sees the main component's own include dirs, so
# hand it the esp-sr headers that turtle_voice.c includes.
idf_component_get_property(_esp_sr_dir espressif__esp-sr COMPONENT_DIR)
list(APPEND MICROPY_CPP_INC_EXTRA
    ${_esp_sr_dir}/include/${IDF_TARGET}
    ${_esp_sr_dir}/src/include
)
