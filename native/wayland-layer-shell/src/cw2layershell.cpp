#include "interfaces/window.h"
#include "qwaylandlayershellintegration_p.h"

#include <QGuiApplication>
#include <QScreen>
#include <QWindow>
#include <QtWaylandClient/private/qwaylanddisplay_p.h>
#include <QtWaylandClient/private/qwaylandintegration_p.h>
#include <QtWaylandClient/private/qwaylandwindow_p.h>

namespace {

LayerShellQt::Window *findInterface(QWindow *window)
{
    if (!window)
        return nullptr;
    return window->findChild<LayerShellQt::Window *>(QString(), Qt::FindDirectChildrenOnly);
}

QtWaylandClient::QWaylandWindow *waylandWindow(QWindow *window)
{
    if (!window || QGuiApplication::platformName() != QLatin1String("wayland"))
        return nullptr;
    return dynamic_cast<QtWaylandClient::QWaylandWindow *>(window->handle());
}

QtWaylandClient::QWaylandDisplay *waylandDisplay(QWindow *window)
{
    if (auto *ww = waylandWindow(window))
        return ww->display();
    if (!window || QGuiApplication::platformName() != QLatin1String("wayland"))
        return nullptr;
    auto *integration = QtWaylandClient::QWaylandIntegration::instance();
    return integration ? integration->display() : nullptr;
}

uint32_t layerShellVersion(QtWaylandClient::QWaylandDisplay *display)
{
    if (!display)
        return 0;
    uint32_t best = 0;
    const auto globals = display->globals();
    for (const auto &global : globals) {
        if (global.interface == QLatin1String("zwlr_layer_shell_v1"))
            best = qMax(best, global.version);
    }
    return best;
}

uint32_t layerShellVersion(QWindow *window)
{
    return layerShellVersion(waylandDisplay(window));
}

QScreen *findScreen(const char *name)
{
    if (!name || !*name)
        return nullptr;
    const QString wanted = QString::fromUtf8(name);
    const auto screens = QGuiApplication::screens();
    for (QScreen *screen : screens) {
        if (screen && screen->name() == wanted)
            return screen;
    }
    return nullptr;
}

void commitWindow(QWindow *window)
{
    auto *ww = waylandWindow(window);
    if (ww)
        ww->commit();
}

int clampKeyboardInteractivity(QWindow *window, int interactivity)
{
    if (interactivity < 0 || interactivity > 2)
        interactivity = 0;
    if (interactivity == 2 && layerShellVersion(window) < 4)
        interactivity = 0;
    return interactivity;
}

} // namespace

extern "C" {

int cw2_layer_shell_abi_version()
{
    return 2;
}

int cw2_layer_shell_version(uintptr_t qwindowPtr)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    return static_cast<int>(layerShellVersion(window));
}

int cw2_layer_shell_is_wayland(uintptr_t qwindowPtr)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    return waylandDisplay(window) ? 1 : 0;
}

int cw2_layer_shell_is_supported(uintptr_t qwindowPtr)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    return layerShellVersion(window) > 0 ? 1 : 0;
}

int cw2_layer_shell_attach(uintptr_t qwindowPtr,
                           const char *scope,
                           int layer,
                           int anchors,
                           int exclusion_zone,
                           int keyboard_interactivity,
                           int activate_on_show,
                           const char *screen_name,
                           int margin_top,
                           int margin_right,
                           int margin_bottom,
                           int margin_left,
                           int width,
                           int height,
                           int close_on_dismissed)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    if (!waylandDisplay(window) || layerShellVersion(window) == 0)
        return 0;

    auto *interface = LayerShellQt::Window::get(window);
    if (!interface)
        return 0;

    if (layer < 0 || layer > 3)
        layer = 2;
    interface->setScope(scope && *scope ? QString::fromUtf8(scope) : QStringLiteral("class-widgets"));
    interface->setLayer(static_cast<LayerShellQt::Window::Layer>(layer));
    interface->setAnchors(static_cast<LayerShellQt::Window::Anchors>(anchors));
    interface->setExclusiveZone(exclusion_zone);
    interface->setMargins(QMargins(margin_left, margin_top, margin_right, margin_bottom));
    if (width > 0 && height > 0)
        interface->setDesiredSize(QSize(width, height));
    interface->setKeyboardInteractivity(static_cast<LayerShellQt::Window::KeyboardInteractivity>(
        clampKeyboardInteractivity(window, keyboard_interactivity)));
    interface->setActivateOnShow(activate_on_show != 0);
    interface->setCloseOnDismissed(close_on_dismissed != 0);
    interface->setWantsToBeOnActiveScreen(false);
    if (QScreen *screen = findScreen(screen_name)) {
        interface->setScreen(screen);
        window->setScreen(screen);
    }
    return 1;
}

int cw2_layer_shell_is_active(uintptr_t qwindowPtr)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *ww = waylandWindow(window);
    if (!ww)
        return 0;
    return dynamic_cast<LayerShellQt::QWaylandLayerShellIntegration *>(ww->shellIntegration()) ? 1 : 0;
}

int cw2_layer_shell_detach(uintptr_t qwindowPtr)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    delete interface;
    return 1;
}

int cw2_layer_shell_set_geometry(uintptr_t qwindowPtr,
                                 int anchors,
                                 int margin_top,
                                 int margin_right,
                                 int margin_bottom,
                                 int margin_left,
                                 int width,
                                 int height)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    interface->setAnchors(static_cast<LayerShellQt::Window::Anchors>(anchors));
    interface->setMargins(QMargins(margin_left, margin_top, margin_right, margin_bottom));
    if (width > 0 && height > 0)
        interface->setDesiredSize(QSize(width, height));
    commitWindow(window);
    return 1;
}

int cw2_layer_shell_set_layer(uintptr_t qwindowPtr, int layer)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    if (layer < 0 || layer > 3)
        return 0;
    // zwlr_layer_surface_v1.set_layer was added in protocol version 2.
    if (layerShellVersion(window) < 2)
        return 0;
    interface->setLayer(static_cast<LayerShellQt::Window::Layer>(layer));
    commitWindow(window);
    return 1;
}

int cw2_layer_shell_set_keyboard_interactivity(uintptr_t qwindowPtr, int interactivity)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    interface->setKeyboardInteractivity(static_cast<LayerShellQt::Window::KeyboardInteractivity>(
        clampKeyboardInteractivity(window, interactivity)));
    commitWindow(window);
    return 1;
}

int cw2_layer_shell_set_screen(uintptr_t qwindowPtr, const char *screen_name)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    QScreen *screen = findScreen(screen_name);
    interface->setScreen(screen);
    if (screen)
        window->setScreen(screen);
    return screen ? 1 : 0;
}

int cw2_layer_shell_set_activate_on_show(uintptr_t qwindowPtr, int activate_on_show)
{
    auto *window = reinterpret_cast<QWindow *>(qwindowPtr);
    auto *interface = findInterface(window);
    if (!interface)
        return 0;
    interface->setActivateOnShow(activate_on_show != 0);
    return 1;
}

} // extern "C"
