// Small live vectors with negative coordinates, shared edges, and one
// full destination. The expected sequences are explicit guest addresses.
static void testSpatialIndex() {
    using Grid = SpatialIndex;
    Bus b;
    b.enableSpanIndex();
    const u32 base = 0x10000000, sp = TOP - 512;
    b.map(TOP - 4096, RW, vector<u8>(4096));
    auto block = [&](u32 n) { return b.allocate(n, true); };
    auto put = [&](u32 addr, u32 v) { b.store(addr, v); };
    auto field = block(2200), head = field + 2000, list = field + 196;
    auto a = block(40), d = block(40), x = block(12), y = block(4);
    auto cell = [&](u32 addr, u32 prev, u32 next, u32 left, u32 data, u32 bytes) {
        put(addr, next);
        put(addr + 4, prev);
        put(addr + 8, left);
        put(addr + 12, 3);
        put(addr + 16, 8);
        put(addr + 20, 6);
        put(addr + 24, data);
        put(addr + 28, data + 4);
        put(addr + 32, data + bytes);
        put(data, 1234);
    };
    put(head, a);
    put(head + 4, d);
    cell(a, head, d, u32(-8), x, 12);
    cell(d, a, head, 0, y, 4);
    const auto table = block(1100), ctrl = block(472), obj = ctrl + 24, node = block(16);
    put(table + 28, base + 0x14afa95);
    put(table + 272, base + 0x14b314d);
    put(table + 276, base + 0x140b87b);
    put(list, node);
    put(list + 4, node);
    put(node, list);
    put(node + 4, list);
    put(node + 8, obj);
    put(node + 12, ctrl);
    put(ctrl + 4, 2);
    put(obj, table);
    put(obj + 384, obj + 376);
    put(sp + 32, list);
    put(sp + 52, field);
    b.store(obj + 336, -2.f);
    b.store(obj + 340, 9.f);
    b.store(obj + 344, 2.f);
    b.store(obj + 348, 1.f);

    Grid g;
    Grid::Registers r{};
    r[5] = field;
    r[8] = head;
    r[13] = sp;
    auto enter = [&](bool ready = true) {
        r[4] = node;
        r[15] = base + Grid::visit + 2;
        g.trap(b, r, base, 76, true, ready, 1);
    };
    auto leave = [&] {
        r[15] = base + Grid::finish + 2;
        g.trap(b, r, base, 77, true, true, 1);
    };
    enter();
    check(g.row.growth == 1 && r[0] == obj && r[1] == ctrl && r[15] == base + Grid::visit + 4 &&
              b.load<u32>(a + 28) == x + 4 && !b.load<u32>(x + 4),
          "scene partial commit on growth");
    leave();
    auto grow = block(12);
    b.release(y);
    check(!b.blockSize(y) && !b.blockSize(grow + 4) && !b.blockSize(table + 8) && b.blockSize(table) == 1100,
          "scene live allocation starts");
    cell(d, a, head, 0, grow, 12);
    enter(false);
    check(!g.row.direct && !b.load<u32>(x + 4), "scene in-flight worker");
    leave();
    enter();
    check(g.row.direct == 1 && g.row.hits == 2 && g.row.writes == 2 && r[4] == list &&
              r[15] == base + Grid::finish && b.load<u32>(x) == 1234 && b.load<u32>(grow) == 1234 &&
              b.load<u32>(x + 4) == obj && b.load<u32>(grow + 4) == obj && b.load<u32>(a + 28) == x + 8 &&
              b.load<u32>(d + 28) == grow + 8,
          "scene inclusive shared boundary");
    leave();
    put(a + 28, x + 4);
    put(d + 28, grow + 4);
    b.store(obj + 344, 1.f);
    enter();
    check(g.row.hits == 1 && !g.row.writes && b.load<u32>(a + 28) == x + 8 && b.load<u32>(d + 28) == grow + 4,
          "scene changed bounds and stable prefix");
    leave();
    // Same bounds, different object. Neither a recycled grid slot nor
    // identical geometry permits copying a saved guest pointer.
    const auto other = block(472), replacement = other + 24;
    put(other + 4, 1);
    memcpy(b.require(replacement, 400, RW), b.require(obj, 400, 4), 400);
    put(replacement + 384, replacement + 376);
    put(node + 8, replacement);
    put(node + 12, other);
    put(a + 28, x + 4);
    enter();
    check(g.row.reused == 1 && g.row.hits == 1 && g.row.writes == 1 && b.load<u32>(x + 4) == replacement,
          "scene placement reused the previous address");
    leave();
    // Move just the cells. The live object is unchanged.
    put(a + 28, x + 4);
    put(a + 8, 18);
    put(d + 8, u32(-3));
    enter();
    check(!g.row.reused && g.row.hits == 1 && b.load<u32>(a + 28) == x + 4 &&
              b.load<u32>(grow + 4) == replacement,
          "scene grid layout did not invalidate");
    leave();
    put(a + 8, u32(-8));
    put(d + 8, 0);
    put(node + 8, obj);
    put(node + 12, ctrl);
    Grid::Object test;
    b.store(obj + 336, -1.25f);
    check(!g.leaf(b, base, node, test), "scene fractional conversion");
    b.store(obj + 336, 0.f);
    b.store<u8>(obj + 360, 1);
    check(!g.leaf(b, base, node, test), "scene dirty geometry");
    b.store<u8>(obj + 360, 0);
    put(table + 272, base + 1);
    check(!g.leaf(b, base, node, test), "scene custom parts");
    put(table + 272, base + 0x14b314d);
    put(field + 2056, 4);
    enter();
    check(!g.row.direct, "scene auxiliary list");
    leave();
    put(field + 2056, 0);
    put(d + 24, x);
    put(d + 28, x + 4);
    put(d + 32, x + 12);
    enter();
    check(!g.enabled && !g.row.direct, "scene overlapping storage");
    leave();
    cell(d, a, head, 0, grow, 12);

    // Run the observation path, including an extra duplicate entry which
    // must be retained. A permutation with the same length is a failure.
    g.compare = true;
    put(a + 28, x + 4);
    enter();
    check(g.prediction.ptr == obj && !g.row.writes && b.load<u32>(a + 28) == x + 4,
          "scene shadow changed guest");
    Grid::Registers vr{};
    vr[9] = node + 8;
    vr[13] = sp - 56;
    vr[10] = 9;
    vr[0] = 1;
    vr[4] = 10;
    vr[15] = base + Grid::mainBox + 2;
    g.trap(b, vr, base, 78, true, true, 1);
    g.verifyParts(b);
    g.verifyLeaf(b);
    vr = {};
    vr[13] = sp - 72;
    vr[9] = 1;
    vr[8] = 3;
    vr[10] = 4;
    vr[0] = 2;
    vr[15] = base + Grid::partBox + 2;
    put(vr[13] + 28, obj);
    g.trap(b, vr, base, 79, true, true, 1);
    put(x + 4, obj);
    put(a + 28, x + 8);
    put(grow + 4, obj);
    put(grow + 8, obj);
    put(d + 28, grow + 12);
    leave();
    check(g.row.checked == 5 && g.row.boxes == 2, "scene shadow multiplicity");
    put(grow, obj);
    put(grow + 4, 1234);
    bool mismatch = false;
    try {
        g.verifyVectors(b);
    } catch (const runtime_error&) {
        mismatch = true;
    }
    check(mismatch, "scene order mismatch not detected");

    auto root = block(28), left = block(28), right = block(28);
    put(obj + 380, root);
    put(obj + 384, left);
    put(obj + 388, right);
    put(obj + 392, 3);
    put(obj + 396, 40);
    put(root + 4, obj + 376);
    put(root + 8, left);
    put(root + 12, right);
    put(root + 20, 20);
    put(left + 4, root);
    put(left + 20, 10);
    put(right + 4, root);
    put(right + 20, 30);
    Grid::Parts parts;
    check(parts.collect(b, obj) && parts.size == 4, "scene part count");
    check(parts.items[0] == 10 && parts.items[1] == 20 && parts.items[2] == 30 && parts.items[3] == 40,
          "scene tree order");
    const int32_t info[] = {9, 7, 3, 2};
    Grid::Box projected;
    check(Grid::textureBox(3, 0, reinterpret_cast<const u8*>(info), projected) &&
              projected == Grid::Box{147, -79, 156, -72},
          "scene negative projection rounding");
    check(Grid::textureBox(0, 3, reinterpret_cast<const u8*>(info), projected) &&
              projected == Grid::Box{147, 69, 156, 76},
          "scene positive projection rounding");
    check(!Grid::textureBox(INT32_MAX, 3, reinterpret_cast<const u8*>(info), projected),
          "scene conversion guard");
    put(obj + 412, root);
    check(!parts.collect(b, obj), "scene exclusion map");
    put(obj + 412, 0);
    put(obj + 392, 15);
    check(!parts.collect(b, obj), "scene temporary too large");
    put(obj + 392, 3);
    put(root + 8, root);
    check(!parts.collect(b, obj), "scene part cycle");
    puts("PASS scene index boundaries, ordered parts, shadow and fallback");
}

// Differential fixture: run the actual relocated 4.07 inner loop with
// synthetic live drawables and a moving grid. No game session or files.
// Only the exit is intercepted in the reference pass.
static void compareSceneLoop(Machine& m) {
    using Grid = SpatialIndex;
    m.initArray();
    auto& b = m.bus;
    const u32 base = m.imageBase, sp = TOP - 256;
    Grid::validateCode(b, base);
    b.enableSpanIndex();
    auto block = [&](u32 n) { return b.allocate(n, true); };
    auto put = [&](u32 p, u32 v) { b.store(p, v); };
    auto texture = block(32), info = block(56), entry = block(56);
    put(texture, base + 0x2d2b5b8);
    put(texture + 12, info);
    put(entry + 8, texture);
    auto field = block(2200), list = field + 196, grid = field + 2000, ctx = block(16);
    put(ctx, base + 0x2ceb454);
    b.store(base + 0x2e810bc, 50.f);
    b.store(base + 0x2e810c0, 25.f);
    put(base + 0x2e810c4, 1);
    auto make = [&](u32 vt) {
        auto node = block(16), ctrl = block(472), obj = ctrl + 24;
        put(node + 8, obj);
        put(node + 12, ctrl);
        put(ctrl + 4, 5);
        put(obj, base + vt);
        put(obj + 384, obj + 376);
        put(obj + 388, obj + 376);
        return node;
    };
    const u32 tree = make(0x2cb2c20), road = make(0x2cb3074), plain = make(0x2cb2c20);
    const u32 parent = b.load<u32>(tree + 8), branch = block(28), decal = block(144), shadow = block(48);
    put(parent + 380, branch);
    put(parent + 384, branch);
    put(parent + 388, branch);
    put(parent + 392, 1);
    put(parent + 396, shadow);
    put(branch, 1);
    put(branch + 4, parent + 376);
    put(branch + 20, decal);
    put(decal, base + 0x2cc5d54);
    put(decal + 12, parent);
    put(decal + 32, entry);
    put(decal + 36, entry + 56);
    put(shadow, base + 0x2cc5dd4);
    put(shadow + 12, parent);
    // Include cell indices beyond 64, overlapping cells and zero widths.
    array<u32, 68> cells;
    u32 last = grid;
    for (auto& cell : cells) {
        cell = block(40);
        put(last, cell);
        put(cell + 4, last);
        last = cell;
        auto data = block(32);
        put(cell + 24, data);
        put(cell + 32, data + 32);
    }
    put(last, grid);
    put(grid + 4, last);
    b.thumbTrap(base + Grid::finish, 77);
    constexpr unsigned trials = 96;
    vector<vector<u32>> oracle(trials);
    auto& g = m.spatial;
    for (bool fast : {false, true}) {
        if (fast) b.thumbTrap(base + Grid::visit, 76);
        for (unsigned i = 0; i < trials; ++i) {
            // Repeat each case once. Then move objects, change anchors,
            // shuffle list order and rotate cell geometry independently.
            const int t = int(i / 2);
            array<u32, 3> order = {tree, road, plain};
            rotate(order.begin(), order.begin() + (t / 3) % 3, order.end());
            u32 prev = list;
            int j = 0;
            for (auto node : order) {
                put(prev, node);
                put(node + 4, prev);
                prev = node;
                auto obj = b.load<u32>(node + 8);
                b.store(obj + 336, float((t * 97 + j * 53) % 900 - 450));
                b.store(obj + 340, float((j * 11 - t * 37) % 280));
                b.store(obj + 344, float(42 + j * 31));
                b.store(obj + 348, float(20 + t % 40));
                ++j;
            }
            put(prev, list);
            put(list + 4, prev);
            put(decal + 124, t % 13 - 7);
            put(decal + 128, 3 - t % 9);
            put(info + 36, 50 + t);
            put(info + 40, 72 - t);
            put(info + 44, t - 40);
            put(info + 48, 40 - t);
            for (unsigned k = 0; k < cells.size(); ++k) {
                auto cell = cells[k];
                put(cell + 8, (k == 0 || k == 66) ? -1000 : (int(k % 8) - 4) * 120 + int(i / 12));
                put(cell + 12, (k == 0 || k == 66) ? -1000 : (int(k / 8) - 5) * 74);
                put(cell + 16, (k == 0 || k == 66) ? 2000 : int(k % 4) * 75);
                put(cell + 20, (k == 0 || k == 66) ? 2000 : 142);
                auto data = b.load<u32>(cell + 24);
                if (k == 0 && i % 24 == 0) {
                    // Only one spare slot for a group containing three
                    // drawables. ARM must grow this vector exactly once
                    // per required capacity transition.
                    b.release(data);
                    data = block(8);
                    put(cell + 24, data);
                    put(cell + 32, data + 8);
                }
                put(data, 0x1234 + k);
                put(cell + 28, data + 4);
            }
            memset(b.require(sp, 200, RW), 0, 200);
            put(sp + 12, base + 0x2cb5038);
            put(sp + 16, base + 0x2d0ab7c);
            put(sp + 32, list);
            put(sp + 44, ctx);
            put(sp + 52, field);
            m.start(base + Grid::visit + 1, 0, 2000000);
            auto& r = m.cpu.Regs();
            r[4] = order.front();
            r[5] = field;
            r[8] = grid;
            r[9] = sp + 96;
            r[11] = sp + 112;
            r[13] = sp;
            while (true) {
                const auto svc = m.stop();
                if (svc == 5)
                    m.imports();
                else {
                    check(svc == 77 || (fast && svc == 76), "unexpected scene test gate");
                    if (fast) g.trap(b, r, base, svc, true, true, i + 1);
                    if (svc == 77) break;
                }
            }
            check(r[4] == list && r[13] == sp, "scene register mismatch");
            for (auto node : order)
                check(b.load<u32>(b.load<u32>(node + 12) + 4) == 5, "scene reference leak");
            vector<u32> actual;
            for (auto cell : cells) {
                const auto data = b.load<u32>(cell + 24), end = b.load<u32>(cell + 28);
                check(end >= data + 4 && end <= b.load<u32>(cell + 32) && !(end & 3), "scene vector extent");
                actual.push_back(end - data);
                for (u32 p = data; p < end; p += 4) actual.push_back(b.load<u32>(p));
            }
            if (!fast)
                oracle[i] = move(actual);
            else
                check(actual == oracle[i], "relocated scene differs at trial " + to_string(i));
        }
    }
    check(g.passes == trials && !g.bypass && g.direct + g.growth == 3 * trials && g.growth && g.writes &&
              g.roads && g.partsCount && g.reused && !g.occupied(),
          "incomplete scene fixture paths");
    puts("PASS relocated scene comparison");
}
