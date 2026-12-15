set(json_component)
if(IDF_VERSION_MAJOR LESS 6)
    set(json_component json)
endif()
idf_component_register(SRCS "zw_device_bridge.c"
    INCLUDE_DIRS "include"
    REQUIRES ${json_component}
    PRIV_REQUIRES esp_driver_usb_serial_jtag)
