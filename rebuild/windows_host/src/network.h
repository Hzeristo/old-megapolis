#pragma once
// The only reachable peer is a dedicated, isolated, loopback gateway.
// App-side port 8765 never refers to the existing player service.
struct LocalNet {
    u32 port = 0, listener = 0, taPort = 0;
    u64 opened = 0, exhausted = 0;
    size_t peak = 0;
    map<u32, SOCKET> sockets;
    set<u32> nonblock;
    // Guest select() has 1024 bits. Allocate the lowest available number
    // on both connect and accept, reusing holes even while later IDs are live.
    u32 adopt(SOCKET s, const VirtualFiles& files) {
        for (u32 id = 400; id < 1000; id++) {
            if (sockets.contains(id) || files.fds.contains(id) || files.dirs.contains(VirtualFiles::opaque(id)))
                continue;
            sockets[id] = s;
            ++opened;
            peak = max(peak, sockets.size());
            return id;
        }
        closesocket(s);
        ++exhausted;
        fprintf(stderr, "SOCKET_LIMIT active=%zu\n", sockets.size());
        return 0;
    }
    bool started = false;
    void start() {
        if (!started) {
            WSADATA data{};
            check(WSAStartup(MAKEWORD(2, 2), &data) == 0, "WSAStartup");
            started = true;
        }
    }
    ~LocalNet() {
        for (auto& [id, s] : sockets)
            closesocket(s);
        if (started) WSACleanup();
    }
};
