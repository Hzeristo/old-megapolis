void Machine::setupEnv() {
    const u32 table = bus.envBase + 0x100;
    vector<u8> env(4096), gates(4096);
    memcpy(env.data(), &table, 4);
    for (u32 i = 4; i < bus.fetched.size(); i++) {
        u32 ptr = GATE + 4 * i + 1;
        memcpy(env.data() + 0x100 + 4 * i, &ptr, 4);
        gates[4 * i] = 6;
        gates[4 * i + 1] = 0xdf;
        gates[4 * i + 2] = 0x70;
        gates[4 * i + 3] = 0x47;
    }
    bus.map(bus.envBase, 4, move(env));
    bus.map(GATE, RX, move(gates));
    envReady = true;
}

void Machine::jniTrap() {
    auto& r = cpu.Regs();
    const u32 delta = r[15] - GATE - 2, slotId = delta / 4;
    check(!(delta & 3) && slotId >= 4 && slotId < java.slots.size() && (cpu.Cpsr() & 32), "invalid JNI slot");
    check(r[0] == bus.envBase && bus.fetched[slotId], "JNIEnv or slot mismatch");
    const auto& name = java.slots[slotId];
    ++jniCount;
    ++java.stats[name];
    if (tracing && java.stats[name] <= 8) argsTrace("jni." + name);
    auto fail = [&] { throw runtime_error("unhandled JNI " + name + " " + to_string(slotId)); };
    const u32 receiver = r[1], p = r[2], q = r[3];
    switch (slotId) {
    case 4:
        r[0] = 0x10006;
        break;
    case 6:
        r[0] = java.cls(bus.cstr(receiver));
        break;
    case 15:
    case 228:
        r[0] = 0;
        break;
    case 21:
    case 25: {
        auto o = java.get(receiver);
        r[0] = java.ref(o, slotId == 21);
        if (slotId == 21 && o == java.game) global = r[0];
        break;
    }
    case 22:
    case 23:
        if (receiver) {
            check((receiver & 3) == (slotId == 22 ? 2u : 1u) && java.refs.erase(receiver) == 1,
                  "invalid JNI release");
        }
        break;
    case 24:
        r[0] = java.get(receiver) == java.get(p);
        break;
    case 31: {
        auto o = java.get(receiver);
        check(bool(o), "GetObjectClass null");
        r[0] = java.cls(o->type);
        break;
    }
    case 33:
    case 113:
    case 94:
    case 144: {
        auto cls = java.expect(receiver, "java/lang/Class");
        Member m{modified(cls->text), bus.cstr(p), bus.cstr(q), slotId == 113 || slotId == 144};
        auto key = name + " " + m.type + "." + m.name + m.desc;
        if (auto it = java.ids.find(key); it != java.ids.end()) {
            r[0] = it->second;
            break;
        }
        printf("lookup %s\n", key.c_str());
        if (m.type.starts_with("com/socialquantum/"))
            check(java.declarations.contains(key), "missing APK declaration " + key);
        r[0] = java.next += 4;
        java.ids[key] = r[0];
        java.members.emplace(r[0], move(m));
        break;
    }
    case 163: {
        u16string s(p, 0);
        if (p) memcpy(s.data(), bus.require(receiver, size_t(p) * 2, 4), size_t(p) * 2);
        r[0] = java.str(s);
        break;
    }
    case 167:
        r[0] = receiver ? java.str(bus.cstr(receiver)) : 0;
        break;
    case 164:
    case 168: {
        auto o = java.expect(receiver, "java/lang/String");
        r[0] = u32(slotId == 164 ? o->text.size() : modified(o->text).size());
        break;
    }
    case 165:
    case 169:
    case 224: {
        auto o = java.expect(receiver, "java/lang/String");
        if (p) bus.store<u8>(p, 1);
        const auto& s = o->text;
        r[0] = slotId == 169 ? bus.text(modified(s)) : bus.copy(s.c_str(), u32((s.size() + 1) * 2));
        java.pins[r[0]] = {o, slotId};
        break;
    }
    case 166:
    case 170:
    case 225: {
        const auto pin = java.pins.find(p);
        check(pin != java.pins.end() && pin->second.first == java.get(receiver) &&
                  pin->second.second + 1 == slotId,
              "invalid JNI string release");
        java.pins.erase(pin);
        bus.release(p);
        break;
    }
    case 171: {
        auto o = java.get(receiver);
        check(o && o->type.starts_with("["), "GetArrayLength");
        if (o->type.starts_with("[L"))
            r[0] = u32(o->objects.size());
        else
            r[0] = o->type == "[B" ? u32(o->bytes.size()) : u32(o->elements.size());
        break;
    }
    case 173: {
        auto array = java.expect(receiver, "[Ljava/lang/Object;");
        r[0] = java.ref(array->objects.at(p));
        break;
    }
    case 176:
    case 179: {
        const bool ints = slotId == 179;
        check(receiver <= 0x08000000u / (ints ? 4 : 1), "invalid primitive array length");
        auto o = make_shared<Object>(Object{ints ? "[I" : "[B"});
        if (ints)
            o->elements.resize(receiver);
        else
            o->bytes.resize(receiver);
        r[0] = java.ref(o);
        break;
    }
    case 184:
    case 187:
    case 222: {
        auto o = slotId == 222 ? java.get(receiver) : java.expect(receiver, slotId == 187 ? "[I" : "[B");
        check(o != nullptr, "null primitive array");
        const auto data = o->arrayBytes();
        if (p) bus.store<u8>(p, 1);
        r[0] = bus.copy(data.data(), u32(data.size()));
        java.pins[r[0]] = {o, slotId};
        break;
    }
    case 192:
    case 195:
    case 223: {
        auto o = java.get(receiver);
        auto it = java.pins.find(p);
        check(it != java.pins.end() && it->second.first == o &&
                  it->second.second == (slotId == 223 ? 222u : slotId - 8) && q <= 2,
              "bad primitive array release");
        const auto data = o->arrayBytes();
        if (q != 2 && !data.empty()) memcpy(data.data(), bus.require(p, data.size(), 4), data.size());
        if (q != 1) {
            java.pins.erase(it);
            bus.release(p);
        }
        break;
    }
    case 200:
    case 203:
    case 208:
    case 211: {
        const bool ints = slotId == 203 || slotId == 211;
        const u32 width = ints ? 4 : 1;
        const auto data = java.expect(receiver, ints ? "[I" : "[B")->arrayBytes();
        check(u64(p) + q <= data.size() / width, "primitive array range");
        if (q) {
            auto ptr = bus.load<u32>(r[13]);
            if (slotId < 208)
                memcpy(bus.require(ptr, q * width, 2), data.data() + p * width, q * width);
            else
                memcpy(data.data() + p * width, bus.require(ptr, q * width, 4), q * width);
        }
        break;
    }
    case 219:
        bus.store(receiver, VM);
        r[0] = 0;
        break;
    case 220:
    case 221: {
        const auto& s = java.expect(receiver, "java/lang/String")->text;
        check(u64(p) + q <= s.size(), "string region bounds");
        auto dst = bus.load<u32>(r[13]);
        if (slotId == 220)
            memcpy(bus.require(dst, q * 2, 2), s.data() + p, q * 2);
        else {
            auto utf = modified(s.substr(p, q));
            memcpy(bus.require(dst, utf.size(), 2), utf.data(), utf.size());
        }
        break;
    }
    case 232:
        r[0] = java.get(receiver) ? (receiver & 3) : 0;
        break;
    default:
        if (auto it = java.members.find(p); it != java.members.end()) {
            const auto& m = it->second;
            if (!javaMethod(m.type, m.name, receiver, p))
                throw runtime_error("unhandled " + name + " " + m.type + "." + m.name + m.desc);
        } else
            fail();
    }
}
#include "java.inc"
