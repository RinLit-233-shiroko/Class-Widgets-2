cmake_minimum_required(VERSION 3.20)
project(cw2layershell LANGUAGES C CXX)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)
set(CMAKE_POSITION_INDEPENDENT_CODE ON)
set(CMAKE_AUTOMOC ON)

find_package(Qt6 6.10.3 REQUIRED COMPONENTS Core Gui WaylandClient WaylandClientPrivate)
find_package(Qt6WaylandScannerTools REQUIRED)
find_package(WaylandScanner REQUIRED)
find_package(PkgConfig REQUIRED)
pkg_check_modules(WAYLAND_CLIENT REQUIRED IMPORTED_TARGET wayland-client)

add_library(cw2layershell SHARED
    src/interfaces/window.cpp
    src/interfaces/window.h
    src/qwaylandlayershellintegration.cpp
    src/qwaylandlayershellintegration_p.h
    src/qwaylandlayersurface.cpp
    src/qwaylandlayersurface_p.h
    src/qwaylandxdgactivationv1.cpp
    src/qwaylandxdgactivationv1_p.h
    src/layershellqt_logging.cpp
    src/cw2layershell.cpp
)

qt6_generate_wayland_protocol_client_sources(cw2layershell
    PRIVATE_CODE
    FILES
        ${CMAKE_CURRENT_SOURCE_DIR}/protocols/xdg-shell.xml
        ${CMAKE_CURRENT_SOURCE_DIR}/protocols/xdg-activation-v1.xml
        ${CMAKE_CURRENT_SOURCE_DIR}/protocols/wlr-layer-shell-unstable-v1.xml
)

target_include_directories(cw2layershell PRIVATE
    ${CMAKE_CURRENT_SOURCE_DIR}/include
    ${CMAKE_CURRENT_SOURCE_DIR}/include/LayerShellQt
    ${CMAKE_CURRENT_SOURCE_DIR}/src
)
target_compile_definitions(cw2layershell PRIVATE QT_NO_KEYWORDS=OFF)
target_link_libraries(cw2layershell PRIVATE
    Qt6::Core
    Qt6::Gui
    Qt6::WaylandClient
    Qt6::WaylandClientPrivate
    PkgConfig::WAYLAND_CLIENT
)
set_target_properties(cw2layershell PROPERTIES
    PREFIX "lib"
    OUTPUT_NAME "cw2layershell"
    BUILD_RPATH ""
    SKIP_BUILD_RPATH TRUE
    INSTALL_RPATH "$ORIGIN"
)
