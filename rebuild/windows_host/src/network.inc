bool Machine::netCall(const string& name) {
    static const set<string> funcs{
        "socket",      "inet_pton",    "inet_ntop",     "inet_ntoa", "getsockname", "getpeername",
        "getaddrinfo", "freeaddrinfo", "gai_strerror",  "connect",   "getsockopt",  "setsockopt",
        "fcntl",       "ioctl",        "recv",          "send",      "shutdown",    "poll",
        "select",      "gethostname",  "gethostbyname", "bind",      "accept",      "listen"};
    auto& r = cpu.Regs();
    auto& net = network;
    if (name == "close" && net.sockets.contains(r[0])) {
        closesocket(net.sockets.at(r[0]));
        net.nonblock.erase(r[0]);
        if (net.listener == r[0]) net.listener = net.taPort = 0;
        net.sockets.erase(r[0]);
        r[0] = 0;
        return true;
    }
    if (!funcs.contains(name)) return false;
    net.start();
    auto error = [&](u32 code) {
        bus.store(errnoPtr(), code);
        r[0] = 0xffffffff;
        return true;
    };
    auto failure = [&]() {
        int err = WSAGetLastError();
        return error(err == WSAEWOULDBLOCK ? 11u
                                           : err == WSAECONNREFUSED ? 111u : err == WSAECONNRESET ? 104u : 5u);
    };
    auto fd = r[0];
    if (name == "inet_ntoa") {
        auto addr = r[0];
        check(InetNtopA(AF_INET, &addr, reinterpret_cast<char*>(bus.require(errnoPtr() + 768, 64, 2)), 64) !=
                  nullptr,
              "inet_ntoa");
        r[0] = errnoPtr() + 768;
    } else if (name == "inet_pton") {
        if (r[0] != 2 && r[0] != 10) return error(97);
        auto bytes = bus.require(r[2], r[0] == 2 ? 4 : 16, 2);
        r[0] = InetPtonA(r[0] == 2 ? AF_INET : AF_INET6, bus.cstr(r[1]).c_str(), bytes);
    } else if (name == "inet_ntop") {
        check((r[0] == 2 || r[0] == 10) && r[3] <= 4096, "inet_ntop parameters");
        auto bytes = bus.require(r[1], r[0] == 2 ? 4 : 16, 4);
        auto dest = reinterpret_cast<char*>(bus.require(r[2], r[3], 2));
        r[0] = InetNtopA(r[0] == 2 ? AF_INET : AF_INET6, bytes, dest, r[3]) ? r[2] : 0;
    } else if (name == "gethostname") {
        constexpr char text[] = "localhost";
        if (r[1] < sizeof text) return error(36);
        memcpy(bus.require(r[0], sizeof text, 2), text, sizeof text);
        r[0] = 0;
    } else if (name == "getaddrinfo" || name == "gethostbyname") {
        const string host = r[0] ? bus.cstr(r[0]) : "";
        if (host != "localhost" && host != "127.0.0.1") {
            printf("offline no DNS %.96s\n", host.c_str());
            if (name == "gethostbyname") {
                bus.store(errnoPtr() + 4, 1u);
                r[0] = 0;
            } else {
                bus.store(r[3], 0u);
                r[0] = 8;
            }
        } else if (name == "getaddrinfo") {
            u32 addr = bus.allocate(48, true);
            bus.store(addr + 4, 2u);
            bus.store(addr + 8, 1u);
            bus.store(addr + 12, 6u);
            bus.store(addr + 16, 16u);
            bus.store(addr + 24, addr + 32);
            bus.store<u16>(addr + 32, 2);
            if (r[1]) bus.store<u16>(addr + 34, htons(u16(strtoul(bus.cstr(r[1]).c_str(), nullptr, 10))));
            bus.store(addr + 36, htonl(INADDR_LOOPBACK));
            bus.store(r[3], addr);
            r[0] = 0;
        } else
            return false;
    } else if (name == "freeaddrinfo")
        bus.release(r[0]);
    else if (name == "gai_strerror") {
        constexpr char msg[] = "Unavailable in offline guest";
        memcpy(bus.require(errnoPtr() + 640, sizeof msg, 2), msg, sizeof msg);
        r[0] = errnoPtr() + 640;
    } else if (name == "socket") {
        if (r[0] != 2 || (r[1] & 15) != 1 || (r[2] != 6 && r[2] != 0)) return error(97);
        auto s = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
        if (s == INVALID_SOCKET) return failure();
        r[0] = net.adopt(s, files);
        if (!r[0]) return error(24);
    } else if (name == "select") {
        check(r[0] <= 1024, "select fd count");
        array<fd_set, 3> sets{};
        array<vector<u32>, 3> ids;
        bool any = false;
        const auto bytes = (r[0] + 31) / 32 * 4;
        for (int n = 0; n < 3; n++) {
            if (!r[n + 1] || !bytes) continue;
            auto* bits = bus.require(r[n + 1], bytes, RW);
            for (u32 i = 0; i < r[0]; ++i) {
                if (!(bits[i / 8] & (1u << (i % 8)))) continue;
                if (!net.sockets.contains(i)) return error(9);
                check(ids[n].size() < FD_SETSIZE, "select host limit");
                FD_SET(net.sockets.at(i), &sets[n]);
                ids[n].push_back(i);
                any = true;
            }
            memset(bits, 0, bytes);
        }
        timeval wait{0, 0};
        const auto timeout = bus.load<u32>(r[13]);
        // Never block the sole JIT thread in Winsock. A sleeping virtual
        // worker retains its own timer instead of rounding to a Windows tick.
        const bool timed = timeout && (bus.load<u32>(timeout) || bus.load<u32>(timeout + 4));
        if (any && select(0, &sets[0], &sets[1], &sets[2], &wait) < 0) return failure();
        u32 ready = 0;
        for (int n = 0; n < 3; n++)
            for (auto i : ids[n])
                if (FD_ISSET(net.sockets.at(i), &sets[n])) {
                    auto* bits = bus.require(r[n + 1], bytes, RW);
                    bits[i / 8] |= u8(1u << (i % 8));
                    ++ready;
                }
        if (!ready && timed) {
            if (threadId != MAIN_THREAD) {
                auto& t = threads.at(threadId);
                t.wait = Wait::Sleep;
                t.wake = utcMicros() + 2000;
            }
            yielding = true;
        }
        r[0] = ready;
    } else if (name == "poll") {
        check(r[1] <= 1024, "poll count");
        u32 ready = 0;
        for (u32 i = 0; i < r[1]; ++i) {
            auto ptr = r[0] + 8 * i;
            auto id = bus.load<u32>(ptr);
            auto events = bus.load<u16>(ptr + 4);
            u16 re = 0;
            if (net.sockets.contains(id)) {
                WSAPOLLFD pfd{net.sockets.at(id),
                              short((events & 1 ? POLLRDNORM : 0) | (events & 4 ? POLLWRNORM : 0)), 0};
                auto n = WSAPoll(&pfd, 1, 0);
                if (n < 0) return failure();
                re = (pfd.revents & POLLRDNORM ? 1 : 0) | (pfd.revents & POLLWRNORM ? 4 : 0) |
                     (pfd.revents & POLLERR ? 8 : 0) | (pfd.revents & POLLHUP ? 16 : 0);
            } else if (int32_t(id) >= 0)
                re = 32;
            bus.store(ptr + 6, re);
            if (re) ++ready;
        }
        if (!ready && r[2] != 0) {
            if (threadId != MAIN_THREAD) {
                auto& t = threads.at(threadId);
                t.wait = Wait::Sleep;
                t.wake = utcMicros() + min(3000ull, u64(r[2]) * 1000);
            }
            yielding = true;
        }
        r[0] = ready;
    } else {
        if (!net.sockets.contains(fd)) return error(9);
        const SOCKET sock = net.sockets.at(fd);
        if (name == "bind") {
            if (!opt.ta || r[2] < 16 || bus.load<u16>(r[1]) != 2 || ntohs(bus.load<u16>(r[1] + 2)) != 16863)
                return error(13);
            sockaddr_in a{};
            a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            a.sin_family = AF_INET;
            if (::bind(sock, reinterpret_cast<sockaddr*>(&a), sizeof a) != 0) return failure();
            int length = sizeof a;
            if (getsockname(sock, reinterpret_cast<sockaddr*>(&a), &length) != 0) return failure();
            u_long yes = 1;
            ioctlsocket(sock, FIONBIO, &yes);
            net.listener = fd;
            net.taPort = ntohs(a.sin_port);
            r[0] = 0;
        } else if (name == "listen") {
            if (!opt.ta || fd != net.listener || !net.taPort) return error(13);
            if (listen(sock, 8) != 0) return failure();
            printf("TA_LOCAL port=%u\n", net.taPort);
            r[0] = 0;
        } else if (name == "accept") {
            if (!opt.ta || fd != net.listener) return error(13);
            sockaddr_in a{};
            int len = sizeof a;
            auto client = accept(sock, reinterpret_cast<sockaddr*>(&a), &len);
            if (client == INVALID_SOCKET) {
                if (WSAGetLastError() == WSAEWOULDBLOCK && !net.nonblock.contains(fd)) {
                    yielding = true;
                    r[15] -= 2;
                    return true;
                }
                return failure();
            }
            if (a.sin_addr.s_addr != htonl(INADDR_LOOPBACK)) {
                closesocket(client);
                return error(13);
            }
            if (r[1] && r[2]) {
                size_t size = min<size_t>(bus.load<u32>(r[2]), sizeof a);
                memcpy(bus.require(r[1], size, 2), &a, size);
                bus.store(r[2], u32(sizeof a));
            }
            u_long yes = 1;
            ioctlsocket(client, FIONBIO, &yes);
            r[0] = net.adopt(client, files);
            if (!r[0]) return error(24);
        } else if (name == "connect") {
            check(r[2] >= 16, "sockaddr size");
            const auto addr = r[1];
            if (bus.load<u16>(addr) != 2 || bus.load<u32>(addr + 4) != htonl(INADDR_LOOPBACK) ||
                ntohs(bus.load<u16>(addr + 2)) != 8765) {
                puts("offline connection blocked");
                return error(101);
            }
            if (net.port == 0) {
                puts("offline gateway not attached");
                return error(111);
            }
            check(net.port > 1024 && net.port < 65536 && net.port != 8765, "invalid private gateway");
            sockaddr_in target{};
            target.sin_family = AF_INET;
            target.sin_port = htons(u16(net.port));
            target.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
            if (connect(sock, reinterpret_cast<const sockaddr*>(&target), sizeof target) != 0) return failure();
            u_long yes = 1;
            ioctlsocket(sock, FIONBIO, &yes);
            printf("loopback fd=%u\n", fd);
            r[0] = 0;
        } else if (name == "setsockopt") {
            if (r[1] == 6 && r[2] == 1) {
                int enabled = int(bus.load<u32>(r[3]));
                if (setsockopt(sock, IPPROTO_TCP, TCP_NODELAY, reinterpret_cast<const char*>(&enabled), 4))
                    return failure();
            } else if (!(r[1] == 1 && (r[2] == 2 || r[2] == 9)))
                return error(92);
            r[0] = 0;
        } else if (name == "getsockopt") {
            if (r[1] != 1 || (r[2] != 4 && r[2] != 3)) return error(92);
            u32 len = bus.load<u32>(r[13]);
            check(bus.load<u32>(len) >= 4, "socket option length");
            int value = 0, z = 4;
            if (getsockopt(sock, SOL_SOCKET, r[2] == 4 ? SO_ERROR : SO_TYPE, reinterpret_cast<char*>(&value),
                           &z))
                return failure();
            bus.store(r[3], u32(value));
            bus.store(len, 4u);
            r[0] = 0;
        } else if (name == "fcntl") {
            switch (r[1]) {
            case 1:
            case 2:
                r[0] = 0;
                break;
            case 3:
                r[0] = net.nonblock.contains(fd) ? 2048u : 0u;
                break;
            case 4:
                if (r[2] & 2048)
                    net.nonblock.insert(fd);
                else
                    net.nonblock.erase(fd);
                r[0] = 0;
                break;
            default:
                return error(22);
            }
        } else if (name == "ioctl" && r[1] == 0x5421) {
            if (bus.load<u32>(r[2])) net.nonblock.insert(fd);
            r[0] = 0;
        } else if (name == "getsockname" || name == "getpeername") {
            sockaddr_in a{};
            int len = sizeof a;
            auto get = name == "getsockname" ? getsockname : getpeername;
            if (get(sock, reinterpret_cast<sockaddr*>(&a), &len) != 0) return failure();
            if (name == "getpeername") a.sin_port = htons(8765);
            check(bus.load<u32>(r[2]) >= sizeof a, "sockname");
            memcpy(bus.require(r[1], sizeof a, 2), &a, sizeof a);
            bus.store(r[2], u32(sizeof a));
            r[0] = 0;
        } else if (name == "send" || name == "recv") {
            const bool output = name == "send";
            const u32 len = min(r[2], u32(1024 * 1024));
            char* buf = reinterpret_cast<char*>(bus.require(r[1], len, output ? 4 : 2));
            int n = output ? send(sock, buf, int(len), 0) : recv(sock, buf, int(len), r[3] & 2 ? MSG_PEEK : 0);
            if (n < 0 && WSAGetLastError() == WSAEWOULDBLOCK && !net.nonblock.contains(fd) && !(r[3] & 64)) {
                yielding = true;
                r[15] -= 2;
                return true;
            }
            if (n < 0) return failure();
            r[0] = u32(n);
        } else if (name == "shutdown") {
            if (shutdown(sock, int(r[1])) != 0) return failure();
            r[0] = 0;
        } else
            return false;
    }
    return true;
}
