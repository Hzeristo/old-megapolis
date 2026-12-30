void Machine::imports() {
    auto& r = cpu.Regs();
    u32 offset = r[15] - 0x60000002;
    check(!(offset & 3) && offset / 4 < names.size() && (cpu.Cpsr() & 32), "foreign trap");
    const auto& name = names[offset / 4];
    ++hits[offset / 4];
    lastImport = name.c_str();
    lastLR = r[14];
    if (tracing && (hits[offset / 4] <= 4 || (hits[offset / 4] & (hits[offset / 4] - 1)) == 0)) argsTrace(name);
    if (name == "eglGetProcAddress" ||
        (name.starts_with("gl") && name.size() > 2 && isupper((unsigned char)name[2])))
        return glCall(name);
    if (name == "__errno") {
        r[0] = errnoPtr();
    } else if (name == "pthread_self") {
        ++pthreadSelfCalls;
        r[0] = threadId;
    } else if (name == "__cxa_atexit") {
        destructors.push_back({r[0], r[1], r[2]});
        r[0] = 0;
    } else if (name == "malloc" || name == "calloc") {
        r[0] = name == "malloc" ? bus.allocate(r[0]) : bus.allocate(u64(r[0]) * r[1], true);
    } else if (name == "free") {
        if (opt.verifyStrings) shortStrings.observeFree(bus, imageBase, threadId, r[0], r[14]);
        bus.release(r[0]);
    } else if (name == "realloc") {
        u32 old = r[0], ptr = r[1] ? bus.allocate(r[1]) : 0;
        if (old && ptr) {
            auto n = min(r[1], bus.allocationSize(old));
            memcpy(bus.require(ptr, n, 2), bus.require(old, n, 4), n);
        }
        bus.release(old);
        r[0] = ptr;
    } else if (name == "memset" || name.starts_with("__aeabi_memset") || name.starts_with("__aeabi_memclr")) {
        const u32 n = name == "memset" ? r[2] : r[1];
        const auto value = name == "memset" ? r[1] : name.starts_with("__aeabi_memclr") ? 0 : r[2];
        if (!n) return;
        auto* dest = bus.locate(r[0], n, 2);
        check(dest != nullptr, "memset bounds");
        memset(dest, value & 255, n);
    } else if (name == "memcpy" || name == "memmove" || name.starts_with("__aeabi_memcpy") ||
               name.starts_with("__aeabi_memmove") || name == "memcmp") {
        const auto n = r[2];
        if (!n) {
            if (name == "memcmp") r[0] = 0;
            return;
        }
        auto* a = bus.locate(r[0], n, name == "memcmp" ? 4u : 2u);
        auto* b = bus.locate(r[1], n, 4);
        check(a && b, "copy/compare bounds");
        if (name == "memcmp")
            r[0] = u32(memcmp(a, b, n));
        else
            memmove(a, b, n);
    } else if (name == "strcmp" || name == "strlen" || name == "strncmp" || name == "strcasecmp" ||
               name == "strncasecmp") {
        const bool insensitive = name == "strcasecmp" || name == "strncasecmp";
        const bool length = name == "strlen";
        const u32 n = name.starts_with("strn") ? r[2] : 0xffffffff;
        r[0] = length ? u32(bus.view(r[0]).size()) : bus.compare(r[0], r[1], n, insensitive);
    } else if (name == "wctob" || name == "btowc") {
        // In the Android UTF-8 locale only ASCII round trips as a single byte.
        if (r[0] > 127) r[0] = 0xffffffffu;
    } else if (name == "wctype") {
        static const array<const char*, 12> classes{"alnum", "alpha", "blank", "cntrl", "digit", "graph",
                                                    "lower", "print", "punct", "space", "upper", "xdigit"};
        string key;
        for (u32 i = 0; i < 32; ++i) {
            u8 c = bus.load<u8>(r[0] + i);
            check(!bus.fault, "wctype bounds");
            if (!c) break;
            key += char(c);
        }
        auto it = find(classes.begin(), classes.end(), key);
        r[0] = it == classes.end() ? 0u : u32(it - classes.begin()) + 1;
    } else if (((name.starts_with("pthread_") && name != "pthread_once") || name == "usleep") &&
               threadCall(name)) {
        return;
    } else if (name == "pthread_once") {
        once();
    } else {
        if (onload && onloadCall(name)) return;
        if (netCall(name) || fileCall(name) || bionic(name)) return;
        throw runtime_error("unimplemented import " + name);
    }
}
