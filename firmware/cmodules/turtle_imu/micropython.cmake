# turtle_imu: ICM-40608 driver + x-io Fusion AHRS. Fusion is fetched, not vendored.
include(FetchContent)
FetchContent_Declare(Fusion
    GIT_REPOSITORY https://github.com/xioTechnologies/Fusion.git
    GIT_TAG        v1.2.9
)
FetchContent_GetProperties(Fusion)
if(NOT fusion_POPULATED)
    FetchContent_Populate(Fusion)
endif()

add_library(usermod_turtle_imu INTERFACE)

target_sources(usermod_turtle_imu INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}/turtle_imu.c
    ${fusion_SOURCE_DIR}/Fusion/FusionAhrs.c
    ${fusion_SOURCE_DIR}/Fusion/FusionCompass.c
    ${fusion_SOURCE_DIR}/Fusion/FusionOffset.c
)

target_include_directories(usermod_turtle_imu INTERFACE
    ${CMAKE_CURRENT_LIST_DIR}
    ${fusion_SOURCE_DIR}/Fusion
)

target_link_libraries(usermod INTERFACE usermod_turtle_imu)
