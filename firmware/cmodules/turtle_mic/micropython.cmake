add_library(usermod_turtle_mic INTERFACE)
target_sources(usermod_turtle_mic INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/turtle_mic.c
    ${CMAKE_CURRENT_LIST_DIR}/mic_capture.c
)
target_include_directories(usermod_turtle_mic INTERFACE ${CMAKE_CURRENT_LIST_DIR})
target_link_libraries(usermod INTERFACE usermod_turtle_mic)
