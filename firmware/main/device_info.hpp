// Facts about this physical unit, reported to the server for support and diagnostics.
#pragma once

#include <cstdint>
#include <string>

namespace dt {

/** Permanent serial number, e.g. EDU-44BD8DF754D8: the MAC address burned into the chip at the factory. It is the
 *  "MAC:" line esptool prints while flashing, and it survives factory resets (unlike the random device uid). */
std::string serialNumber();

/** Why the kiosk last started: "power on", "software", "crash", ... */
const char *resetReason();

uint32_t uptimeSeconds();

}  // namespace dt
