set(IDF_TARGET esp32s3)

set(SDKCONFIG_DEFAULTS
    boards/sdkconfig.base
    boards/sdkconfig.240mhz
    boards/sdkconfig.spiram_quad
    boards/sdkconfig.spiram_oct
    ${MICROPY_BOARD_DIR}/sdkconfig.board
)

# The IDF resolves the partition table path against the project dir, so
# give it the absolute path of the table shipped with this board.
file(WRITE ${CMAKE_BINARY_DIR}/sdkconfig.turtle_partitions
    "CONFIG_PARTITION_TABLE_CUSTOM_FILENAME=\"${MICROPY_BOARD_DIR}/partitions-turtle.csv\"\n")
list(APPEND SDKCONFIG_DEFAULTS ${CMAKE_BINARY_DIR}/sdkconfig.turtle_partitions)

list(APPEND MICROPY_DEF_BOARD
    MICROPY_HW_BOARD_NAME="Open Kung Fu Turtle firmware"
)

set(MICROPY_SOURCE_BOARD
    ${MICROPY_BOARD_DIR}/board_init.c
)

# Speech recognition (esp-sr) through the local wrapper component.
list(APPEND EXTRA_COMPONENT_DIRS ${MICROPY_BOARD_DIR}/../../components/turtle_sr)
