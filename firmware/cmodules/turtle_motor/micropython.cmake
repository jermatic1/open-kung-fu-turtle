add_library(usermod_turtle_motor INTERFACE)

target_sources(usermod_turtle_motor INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/turtle_motor.c
)

target_include_directories(usermod_turtle_motor INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}
)

target_link_libraries(usermod INTERFACE usermod_turtle_motor)
