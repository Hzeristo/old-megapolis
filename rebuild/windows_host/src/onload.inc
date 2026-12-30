// Linux/ARM32 state only. No native OS signal handlers, JVM or Android log service.
static string ctext(Bus& bus, u32 addr) {
    string s;
    for (u32 i = 0; i < 4096; i++) {
        u8 ch = bus.load<u8>(addr + i);
        check(!bus.fault, "string out of range");
        if (!ch) return s;
        s.push_back(char(ch));
    }
    throw runtime_error("missing string terminator");
}

void Machine::signalCall(const string& symbol) {
    auto& r = cpu.Regs();
    if (symbol == "sigaltstack") {
        const u32 p = r[0];
        check(p && !r[1] && !altPtr && bus.locate(p, 12, 4), "unexpected alt stack arguments");
        u32 sp = bus.load<u32>(p), flags = bus.load<u32>(p + 4), size = bus.load<u32>(p + 8);
        check(!flags && size >= 2048 && bus.locate(sp, size, RW), "invalid alternate stack");
        if (failAlt) {
            bus.store(GUEST_ERRNO, 12u); // ENOMEM
            r[0] = 0xffffffffu;
        } else {
            altPtr = sp;
            altSize = size;
            r[0] = 0;
        }
        printf("alt %08x %u %u %08x\n", sp, size, flags, r[0]);
    } else {
        const u32 sig = r[0], act = r[1], old = r[2];
        check(sig > 0 && sig <= 64 && sig != 9 && sig != 19, "bad signal");
        check(bus.locate(act, 16, 4) && bus.locate(old, 16, 2), "unexpected sigaction pointers");
        array<u32, 4> next{};
        for (u32 i = 0; i < 4; i++)
            next[i] = bus.load<u32>(act + i * 4);
        const auto [handler, mask, flags, restorer] = next;
        check(bus.locate(handler & ~1u, 2, 1) && (!restorer || bus.locate(restorer & ~1u, 2, 1)),
              "bad signal target");
        const auto prev = signals[sig]; // initially SIG_DFL
        for (u32 i = 0; i < 4; i++)
            bus.store(old + i * 4, prev[i]);
        signals[sig] = next;
        printf("action %u %08x %08x %08x %08x %08x\n", sig, handler - imageBase, mask, flags, restorer,
               old - imageBase);
        r[0] = 0;
    }
}

bool Machine::onloadCall(const string& name) {
    auto& r = cpu.Regs();
    if (name == "sigaction" || name == "sigaltstack")
        signalCall(name);
    else if (name == "__errno")
        r[0] = GUEST_ERRNO;
    else if (name == "fopen") {
        check(!opened && ctext(bus, r[0]) == "/proc/self/maps" && ctext(bus, r[1]) == "rt", "unsupported file");
        if (denyMaps) {
            bus.store(GUEST_ERRNO, 2u); // ENOENT
            r[0] = 0;
            return true;
        }
        cursor = 0;
        opened = true;
        r[0] = 0x62000000; // Opaque, only valid for the virtual stream below.
    } else if (name == "fgets") {
        check(opened && r[2] == 0x62000000 && r[1] > 1, "invalid virtual stream");
        if (cursor == maps.size()) {
            r[0] = 0;
            return true;
        }
        const size_t last = maps.find('\n', cursor);
        check(last != string::npos, "bad virtual maps line");
        size_t n = min<size_t>(r[1] - 1, last - cursor + 1);
        auto* dest = bus.locate(r[0], n + 1, 2);
        check(dest != nullptr, "fgets bounds");
        memcpy(dest, maps.data() + cursor, n);
        dest[n] = 0;
        cursor += n;
        ++mapReads;
    } else if (name == "sscanf") {
        check(opened && ctext(bus, r[1]) == "%zx-%zx %c%c%c%c %zx", "unknown maps format");
        // Guest size_t is 32 bits. Never pass a guest pointer to a host variadic function.
        auto line = ctext(bus, r[0]);
        char perm[4]{};
        unsigned start = 0, end = 0, off = 0;
        const int n = sscanf_s(line.c_str(), "%x-%x %c%c%c%c %x", &start, &end, &perm[0], 1u, &perm[1], 1u,
                               &perm[2], 1u, &perm[3], 1u, &off);
        check(n == 7, "bad virtual maps fields");
        bus.store(r[2], u32(start));
        bus.store(r[3], u32(end));
        for (u32 i = 0; i < 4; i++)
            bus.store<u8>(bus.load<u32>(r[13] + 4 * i), u8(perm[i]));
        bus.store(bus.load<u32>(r[13] + 16), u32(off));
        printf("scan %08x %08x %.4s %08x\n", start, end, perm, off);
        r[0] = u32(n);
    } else if (name == "fclose") {
        check(opened && r[0] == 0x62000000, "unknown file close");
        opened = false;
        r[0] = 0;
    } else
        return false;
    return true;
}
void Machine::jniOnLoad() {
    const u32 ptr = receive32(), mode = receive32();
    stage = "JNI_OnLoad";
    failAlt = (mode & 1) != 0;
    denyMaps = (mode & 4) != 0;
    const bool poison = (mode & 2) != 0;
    check(!bus.fault && suspended.empty() && cpu.Regs()[13] == TOP, "dirty init state");
    const auto oldRuns = runs, oldStores = bus.stores, oldInit = initCalls;
    const auto oldDtors = destructors.size();
    if (!poison) {
        // JNIInvokeInterface with three reserved words followed by five trap gates.
        vector<u8> vm(4096), gates(4096);
        const u32 table = VM + 16;
        memcpy(vm.data(), &table, 4);
        for (u32 i = 3; i <= 7; i++) {
            const u32 address = JNIGATE + 4 * i + 1;
            memcpy(vm.data() + 16 + 4 * i, &address, 4);
            gates[4 * i] = u8(0x40 + i);
            gates[4 * i + 1] = 0xdf;
            gates[4 * i + 2] = 0x00;
            gates[4 * i + 3] = 0xde;
        }
        bus.map(VM, 4, move(vm));
        bus.map(JNIGATE, RX, move(gates));
    }
    bus.map(GUEST_ERRNO, RW, vector<u8>(4096));
    auto& r = cpu.Regs();
    // Thumb set_new_handler: literal load at +0, PC-relative add at +8.
    const u32 setNew = receive32() & ~1u;
    check(bus.load<u32>(setNew) == 0x46024b06 && bus.load<u16>(setNew + 8) == 0x447b,
          "unexpected set_new_handler");
    const u32 cell = setNew + 12 + bus.load<u32>(setNew + 28);
    check(bus.locate(cell, 4, RW), "bad new_handler slot");
    const auto before = bus.load<u32>(cell);
    const u32 baseCell = imageBase + 0xbc3e4a + bus.load<u32>(imageBase + 0xbc3f14);
    check(bus.load<u32>(baseCell) == 0 && !bus.fault, "unexpected prior library address");
    const u32 len = receive32();
    check(len > 0 && len < 16384, "bad virtual maps size");
    maps.resize(len);
    receive(maps.data(), len);
    current = ptr;
    onload = true;
    bus.ticks = 2000000;
    cpu.ClearExclusiveState();
    monitor.ClearProcessor(0);
    r[0] = VM;
    r[1] = 0;
    r[2] = 0;
    r[3] = 0;
    markCall();
    printf("onload %08x %08x %u\n", ptr - imageBase, VM, mode);
    enter(ptr);
    const auto version = drive();
    checkReturn();
    const auto after = bus.load<u32>(cell);
    const u32 observed = bus.load<u32>(baseCell);
    printf("maps %u %08x %08x\n", mapReads, baseCell - imageBase, observed);
    check(!opened && observed == (denyMaps ? 0 : imageBase), "guest image address mismatch");
    check(!bus.fault && suspended.empty() && r[13] == TOP && peak == 1, "onload state");
    check(before != after && bus.locate(after & ~1u, 2, 1), "no guest new_handler registered");
    printf("handler %08x %08x %08x\n", cell - imageBase, before, after - imageBase);
    printf("result version=%u runs=%u ticks=%llu stores=%u sp=%u vm_reads=%u signals=%zu alt_size=%u "
           "callbacks=%u dtors=%zu\n",
           version, runs - oldRuns, 2000000ULL - bus.ticks, bus.stores - oldStores, r[13], bus.vmReads,
           signals.size(), altSize, initCalls - oldInit, destructors.size() - oldDtors);
    check(version == 0x10004, "unexpected JNI version");
}
