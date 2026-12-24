#pragma once
#include "league.h"
#include "cache_sha256.h"
#include <algorithm>
#include <filesystem>
#include <fstream>
#include <vector>

namespace league {
#include "league_manifest.inc"
static int base;
static std::vector<uint8_t> team;

static bool load(const void *index, size_t size) {
    team.clear();
    if (!index || !size || base < 1 || base > 100) return false;
    CacheSha256 hash;
    hash.add(index,size);
    if (hash.finish()!=IndexHash) return false;
    namespace fs=std::filesystem;
    const fs::path root(LEAGUE_ROOT);
    if (!fs::is_directory(root) || fs::is_symlink(root)) return false;
    size_t count=0;
    for (const auto &e : fs::recursive_directory_iterator(root)) {
        if (e.is_symlink()) return false;
        if (!e.is_directory()) {
            if (!e.is_regular_file()) return false;
            ++count;
        }
    }
    if (count!=std::size(Assets)) return false;
    std::vector<uint8_t> candidate;
    for (const auto &asset:Assets) {
        std::ifstream f(root/asset.name,std::ios::binary);
        std::vector<uint8_t> data(asset.size);
        if (!f.read(reinterpret_cast<char*>(data.data()),asset.size) || f.peek()!=EOF) return false;
        CacheSha256 digest;
        digest.add(data.data(),data.size());
        if (digest.finish()!=asset.digest) return false;
        if (!std::strcmp(asset.name,TeamPath)) candidate.swap(data);
    }
    for (const auto &level:Levels) {
        if (level.offset>=candidate.size() || candidate[level.offset]!=22+level.bonus) return false;
        candidate[level.offset]=std::clamp(base+level.bonus,10-level.reserve,100-level.reserve);
    }
    team.swap(candidate);
    return true;
}
}

extern "C" int league_prepare(const void *index,size_t size) {
    try { return league::load(index,size); }
    catch (...) { league::team.clear(); return 0; }
}
extern "C" const uint8_t *league_team(const char *path,size_t size) {
    return size && size==league::team.size() && !std::strcmp(path,league::TeamPath)
        ? league::team.data() : nullptr;
}
