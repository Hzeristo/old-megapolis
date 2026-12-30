static void receive(void* p, size_t n) {
    check(bool(cin.read(static_cast<char*>(p), n)), "short fixture");
}
static u32 receive32() {
    u32 n;
    receive(&n, 4);
    return n;
}
static string wireString() {
    u32 n = receive32();
    check(n < 65536, "bad text length");
    string s(n, '\0');
    if (n) receive(s.data(), n);
    return s;
}
void Machine::setupStdio() {
    // Legacy 32-bit stdio inlines fileno() in the guest.
    bus.map(0x64000000, RW, vector<u8>(32768 * 128));
    bus.map(0x60430000, RW, vector<u8>(3 * 84));
    for (u32 i = 0; i < 3; i++) {
        bus.store<u16>(0x60430000 + i * 84 + 14, u16(i));
        files.fds[i] = {"<standard>", make_shared<VirtualFiles::Data>(), 0, i != 0, false};
    }
}
void Machine::initArray() {
    _setmode(_fileno(stdin), _O_BINARY);
    check(receive32() == 0x41333201, "fixture header");
    const u32 fn = receive32(), count = receive32(), slots = receive32();
    check(count >= 2 && count <= 3 && slots > 0 && slots <= 1024, "fixture size");
    for (u32 i = 0; i < count; ++i) {
        const u32 base = receive32(), flags = receive32(), n = receive32();
        check((flags == RX || flags == RW) && n && n <= 64 * 1024 * 1024, "bad region");
        vector<u8> bytes(n);
        receive(bytes.data(), n);
        if (!i) imageBase = base;
        bus.map(base, flags, move(bytes));
    }
    // PT_ARM_EXIDX is already mapped. Return the original records unchanged,
    // including adjacent entries with the same PREL31 function address.
    const u32 ph = imageBase + bus.load<u32>(imageBase + 28);
    const u32 stride = bus.load<u16>(imageBase + 42);
    for (u32 i = 0; i < bus.load<u16>(imageBase + 44); ++i) {
        u32 p = ph + i * stride;
        if (bus.load<u32>(p) != 0x70000001) continue;
        exidx = imageBase + bus.load<u32>(p + 8);
        u32 bytes = bus.load<u32>(p + 20);
        check(bytes && !(bytes % 8) && bus.locate(exidx, bytes, 4), "bad exception index");
        unwindCount = bytes / 8;
    }
    check(exidx && !bus.fault, "missing ARM EXIDX");
    vector<u8> gates;
    for (u32 i = 0; i < slots; ++i) {
        const u32 n = receive32();
        check(n > 0 && n <= 256, "bad symbol name");
        string name(n, '\0');
        receive(name.data(), n);
        names.push_back(name);
        gates.insert(gates.end(), {0x05, 0xdf, 0x70, 0x47});
    }
    bus.map(0x60000000, RX, move(gates));
    vector<u8> guard(4);
    receive(guard.data(), 4);
    bus.map(0x60400000, 4, move(guard));
    // API 28 C locale: _ctype_ is a guest pointer to an EOF slot + 256 masks.
    vector<u8> table(4 + 257);
    const u32 bytes = 0x60420004;
    memcpy(table.data(), &bytes, 4);
    for (unsigned ch = 0; ch < 128; ++ch) {
        auto& mask = table[5 + ch];
        if (ch < 32 || ch == 127)
            mask = 32;
        else if (ch == ' ')
            mask = 128;
        else if (ch >= '0' && ch <= '9')
            mask = 4;
        else if (ch >= 'A' && ch <= 'Z')
            mask = 1;
        else if (ch >= 'a' && ch <= 'z')
            mask = 2;
        else
            mask = 16;
        if (ch == ' ' || (ch >= 9 && ch <= 13)) mask |= 8;
        if ((ch >= 'a' && ch <= 'f') || (ch >= 'A' && ch <= 'F')) mask |= 64;
    }
    bus.map(0x60420000, 4, move(table));
    setupStdio();
    fromElf = true;
    const u32 tableVa = receive32(), total = receive32();
    check(total && total <= 8192 && bus.locate(tableVa, 4 * total, 4), "invalid init array");
    check(bus.load<u32>(tableVa) == fn, "wrong relocated head");
    // Mirror API 28's ctor(argc, argv, envp) convention with an empty environment.
    constexpr u32 params = 0x60800000;
    vector<u8> args(4096);
    const char app[] = "com.socialquantum.acity";
    memcpy(args.data() + 16, app, sizeof app);
    bus.map(params, RW, move(args));
    bus.store(params, params + 16);
    u32 completed = 0;
    constexpr u64 budget = 20000000;
    start(fn, 0, budget);
    for (slot = 0; slot < total; ++slot) {
        current = bus.load<u32>(tableVa + slot * 4);
        if (!current || current == 0xffffffff) {
            printf("skip %u %08x\n", slot, current);
            continue;
        }

        check(cpu.Regs()[13] == TOP && suspended.empty(), "dirty entry");
        const auto before = hits;
        const auto startRuns = runs, startStores = bus.stores, startInit = initCalls;
        const auto startHelpers = helperExits;
        const auto startDtor = destructors.size();
        bus.ticks = budget;
        cpu.ClearExclusiveState();
        monitor.ClearProcessor(0);
        auto& regs = cpu.Regs();
        regs[0] = 1;
        regs[1] = params;
        regs[2] = params + 8;
        markCall();
        enter(current);
        drive();
        checkReturn();
        check(suspended.empty() && peak == 1 && !bus.fault && cpu.Regs()[13] == TOP, "bad return");
        for (size_t j = startDtor; j < destructors.size(); ++j) {
            auto d = destructors[j];
            check(bus.locate(d[0] & ~1u, 2, 1) != nullptr, "invalid destructor");
            check(!d[1] || bus.locate(d[1], 1, 4), "unmapped destructor argument");
            check(bus.locate(d[2], 1, 4) != nullptr, "unmapped DSO handle");
        }
        u32 exits = 1 + (initCalls - startInit) + (helperExits - startHelpers);
        for (size_t j = 0; j < names.size(); ++j)
            exits += hits[j] - before[j];
        check(exits == runs - startRuns && bus.stores >= startStores, "unaccounted startup exits");
        ++completed;
    }
    check(onceCalls >= initCalls && initCalls == completedOnce.size(), "once accounting");
    for (const auto control : completedOnce)
        check(bus.load<u32>(control) == 2 && !bus.fault, "unfinished once");
    printf("init_array completed=%u total=%u runs=%u peak=%u once=%u init=%u max_depth=%u stores=%u dtors=%zu "
           "sp=%u\n",
           completed, total, runs, peak, onceCalls, initCalls, maxPending, bus.stores, destructors.size(),
           cpu.Regs()[13]);
}
