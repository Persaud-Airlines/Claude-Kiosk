// Message passing between the LVGL (UI) thread and the background workers.
// Workers never touch LVGL objects; they post UiMsg objects that the UI drains on its own thread.
#pragma once

#include <string>
#include <vector>
#include "settings_store.hpp"
#include "wifi_manager.hpp"

namespace dt {

enum class Msg {
    WifiScanDone, WifiConnected, WifiFailed, HostOk, HostFail,
    PairCode, PairDone, PairError,
    ConfigUpdated, Revoked, NetStatus,
    ScanDetected, ScanMiss,
    EventDone, EventQueued, EventRejected,
    PinOk, PinBad, PinOffline,
    Unavailable,  // subscription lapsed beyond grace: normal use is disabled
    Identify,     // portal asked "which one is this?": show name and serial number in large type
    Restarting,   // portal asked for a restart: short notice before the screen goes dark
};

struct UiMsg {
    Msg type;
    std::string a, b, c, d;
    int i = 0;
    float f = 0;
    std::vector<ApInfo> aps;
    KioskConfig cfg;
};

enum class Job {
    ScanWifi, ConnectWifi, CheckHost, StartPairing, StopPairing,
    SubmitEvent, VerifyPin, RePair, FactoryReset, StartOver,
};

struct JobMsg {
    Job type;
    std::string a, b, c, d, e;  // job-specific string args
    bool flag = false;
};

enum class NetHealth { NoWifi, HostDown, Online };

void bus_init();
void post_ui(UiMsg *m);    // takes ownership
UiMsg *pop_ui();           // caller deletes
void post_job(JobMsg *j);  // takes ownership

/** Shared, lock-free status snapshot (written by workers, read by UI). */
struct NetSnapshot {
    volatile NetHealth health = NetHealth::NoWifi;
    volatile int queueDepth = 0;
    volatile int rssi = -127;  // Wi-Fi signal (dBm) for the top-bar indicator
    volatile bool cameraConnected = false;
    volatile bool unknownToServer = false;  // the server has no record of this kiosk: it can be paired again without the PIN
    volatile bool uiIdle = false;  // home screen, nobody using the kiosk: a good moment for a remote command
};
NetSnapshot &net_snapshot();

/** Restart the device (esp_restart on hardware; no-op in the desktop simulator). */
void platform_restart();

}  // namespace dt
