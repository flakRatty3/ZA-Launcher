#pragma once
#include <stddef.h>
#include <stdint.h>
#define LEAGUE_ROOT "save/sdcard/lumiose/league/v1/romfs"
#ifdef __cplusplus
extern "C" {
#endif
int league_prepare(const void *index, size_t size);
const uint8_t *league_team(const char *path, size_t size);
#ifdef __cplusplus
}
#endif
