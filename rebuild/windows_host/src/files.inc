// All paths and file handles below belong to this process's virtual filesystem.
// No guest path is ever passed to a host filesystem API.
static void mirrorLog(ostream& stream, const u8* p, size_t n) {
    // A single write may contain several lines. The former 400/8192-byte
    // limits could discard an assertion header in the middle of a write.
    stream.write("guest ", 6);
    stream.write(reinterpret_cast<const char*>(p), static_cast<streamsize>(n));
    stream.put('\n');
    check(stream.good(), "guest log mirror failed");
}

// A guest fwrite can end halfway through a marker. Include only enough
// preceding bytes to recognise this write's newly completed events.
static void logCommandFrame(ostream& stream, const u8* data, size_t start, size_t n, u64 frame) {
    for (auto [label, pattern] : initializer_list<pair<string_view, string_view>>{
             {"clean", "execute_command : clean"},
             {"pick", "execute_command : pick"},
             {"reply", "sqc_local_proxy_base::on_http_post_command_complete have country node"}}) {
        auto prior = min(start, pattern.size() - 1);
        string_view piece(reinterpret_cast<const char*>(data + start - prior), prior + n);
        if (piece.find(pattern) != string_view::npos)
            stream << "command_frame " << frame << ' ' << label << '\n';
    }
}

bool Machine::fileCall(const string& name) {
    auto& r = cpu.Regs();
    auto& v = files;
    auto err = [&](u32 n, bool ptr = false) {
        bus.store(errnoPtr(), n);
        r[0] = ptr ? 0 : 0xffffffffu;
        return true;
    };
    auto fileStat = [&](u32 addr, bool dir, u32 size) {
        memset(bus.require(addr, 104, 2), 0, 104);
        bus.store(addr + 16, dir ? 0040755u : 0100644u);
        bus.store(addr + 20, 1u);
        bus.store(addr + 48, u64(size));
        bus.store(addr + 56, 4096u);
        bus.store(addr + 64, u64((size + 511) / 512));
        for (u32 i : {72u, 80u, 88u})
            bus.store(addr + i, 1600000000u);
        r[0] = 0;
    };
    if (name == "fopen" || name == "open" || name == "stat" || name == "mkdir" || name == "rename" ||
        name == "remove" || name == "opendir") {
        const auto path = v.normalize(bus.cstr(r[0]));
        auto it = v.content.find(path);
        const bool exists = it != v.content.end(), dir = v.directories.contains(path);
        if (ahead && exists && (name == "stat" || name == "fopen" || name == "open") &&
            (path.ends_with(".sqi") || path.ends_with(".sqi2")))
            ahead->image(*it->second, lz4.decoder());
        auto changed = [&](const string& item) {
            if (opt.assetCache && !v.assetsDirty && item.starts_with(opt.cache + "/") &&
                AssetStore::asset(item.substr(opt.cache.size() + 1)))
                v.assetsDirty = true;
        };
        if (tracing || (!exists && !dir))
            printf("vfs %s %c %.260s\n", name.c_str(), exists || dir ? '+' : '-', path.c_str());
        if (name == "stat") {
            if (!exists && !dir) return err(2);
            fileStat(r[1], dir, dir ? 0 : u32(it->second->size()));
        } else if (name == "mkdir") {
            if (dir || exists) return err(17);
            v.directories.insert(path);
            r[0] = 0;
        } else if (name == "remove") {
            if (!v.content.erase(path) && !v.directories.erase(path)) return err(2);
            changed(path);
            r[0] = 0;
        } else if (name == "rename") {
            if (!exists) return err(2);
            auto dest = v.normalize(bus.cstr(r[1]));
            if (dest != path) {
                changed(path);
                changed(dest);
                v.content[dest] = it->second;
                if (opt.assetCache && dest.starts_with(opt.cache)) v.accessed[dest] = ++v.clock;
                v.content.erase(it);
            }
            r[0] = 0;
        } else if (name == "opendir") {
            if (!dir) return err(2, true);
            auto& d = v.dirs[r[0] = v.opaque(v.newFd(network.sockets))];
            d.entry = bus.allocate(280, true);
            d.names = {{".", u8(4)}, {"..", u8(4)}};
            auto prefix = path + "/";
            auto add = [&](const string& child, u8 type) {
                if (child.starts_with(prefix) && child.find('/', prefix.size()) == string::npos)
                    d.names.emplace_back(child.substr(prefix.size()), type);
            };
            for (const auto& [k, f] : v.content)
                add(k, 8);
            for (const auto& k : v.directories)
                add(k, 4);
        } else {
            const bool stream = name == "fopen";
            bool truncate, append, create, writable;
            if (stream) {
                auto m = bus.cstr(r[1]);
                check(!m.empty() && string("rwa").find(m[0]) != string::npos, "bad fopen mode");
                truncate = m[0] == 'w';
                append = m[0] == 'a';
                create = truncate || append;
                writable = create || m.find('+') != string::npos;
            } else {
                create = r[1] & 64;
                truncate = r[1] & 512;
                append = r[1] & 1024;
                writable = r[1] & 3;
            }
            if (!exists && !create) return err(2, stream);
            if (path == opt.apk && (writable || truncate)) return err(30, stream);
            if (writable || truncate || !exists) changed(path);
            auto& file = v.content[path];
            if (!file) file = make_shared<VirtualFiles::Data>();
            if (truncate) file->clear();
            if (opt.assetCache && path.starts_with(opt.cache) && !path.ends_with(".tmp"))
                v.accessed[path] = ++v.clock;
            u32 id = v.newFd(network.sockets);
            memset(bus.require(v.opaque(id), 84, 2), 0, 84);
            bus.store<u16>(v.opaque(id) + 14, u16(id));
            v.fds[id] = {path, file, append ? file->size() : 0, writable, append};
            r[0] = stream ? v.opaque(id) : id;
        }
        return true;
    }
    if (name == "readdir" || name == "closedir") {
        auto& d = v.dirs.at(r[0]);
        if (name == "closedir") {
            bus.release(d.entry);
            v.dirs.erase(r[0]);
            r[0] = 0;
            return true;
        }
        if (d.pos == d.names.size()) {
            r[0] = 0;
            return true;
        }
        const auto& [entry, type] = d.names[d.pos++];
        check(entry.size() < 256, "long dirent");
        bus.store(d.entry, u64(d.pos));
        bus.store(d.entry + 8, u64(d.pos));
        bus.store<u16>(d.entry + 16, 280);
        bus.store(d.entry + 18, type);
        memcpy(bus.require(d.entry + 19, entry.size() + 1, 2), entry.c_str(), entry.size() + 1);
        r[0] = d.entry;
        return true;
    }
    if (name == "writev") {
        if (!v.fds.contains(r[0]) || !v.fds.at(r[0]).writable) return err(9);
        check(r[2] <= 1024, "iov count");
        auto& file = v.fds.at(r[0]);
        auto& buf = *file.data;
        if (file.append) file.pos = buf.size();
        const size_t start = file.pos;
        for (u32 i = 0; i < r[2]; ++i) {
            auto ptr = bus.load<u32>(r[1] + 8 * i), size = bus.load<u32>(r[1] + 8 * i + 4);
            if (!size) continue;
            check(file.pos + size <= 0x10000000, "writev capacity");
            if (buf.size() < file.pos + size) buf.resize(file.pos + size);
            memcpy(buf.data() + file.pos, bus.require(ptr, size, 4), size);
            file.pos += size;
        }
        r[0] = u32(file.pos - start);
        if (r[0] && file.path.ends_with(".log")) {
            if (opt.metrics) logCommandFrame(cout, buf.data(), start, r[0], costs.frames + 1);
            mirrorLog(cout, buf.data() + start, r[0]);
        }
        return true;
    }
    static const set<string> io{"fclose", "fflush", "close", "feof",  "ferror", "fileno",  "fstat", "fgets",
                                "fwrite", "write",  "fread", "read",  "lseek",  "fseek",   "ftell", "getc",
                                "ungetc", "fputc",  "putc",  "fputs", "fdopen", "setvbuf", "setbuf"};
    if (!io.contains(name)) return false;
    u32 fd = v.descriptor(
        name == "fread" || name == "fwrite"
            ? r[3]
            : name == "fgets"
                  ? r[2]
                  : name == "fputs" || name == "putc" || name == "ungetc" || name == "fputc" ? r[1] : r[0]);
    if (name == "fflush" && fd == 0) {
        r[0] = 0;
        return true;
    }
    auto found = v.fds.find(fd);
    if (found == v.fds.end()) return err(9);
    auto& file = found->second;
    auto& buf = *file.data;
    if (name == "close" || name == "fclose") {
        v.fds.erase(fd);
        r[0] = 0;
        return true;
    }
    if (name == "feof") {
        r[0] = file.eof;
        return true;
    }
    if (name == "fstat") {
        fileStat(r[1], false, u32(buf.size()));
        return true;
    }
    if (name == "fileno") {
        r[0] = fd;
        return true;
    }
    if (name == "fdopen") {
        r[0] = v.opaque(fd);
        return true;
    }
    if (name == "ftell") {
        r[0] = u32(file.pos);
        return true;
    }
    if (name == "fseek" || name == "lseek") {
        int64_t base = r[2] == 2 ? int64_t(buf.size()) : r[2] == 1 ? int64_t(file.pos) : 0;
        int64_t pos = base + int32_t(r[1]);
        if (pos < 0 || r[2] > 2 || pos > 0x7fffffff) return err(22);
        file.pos = size_t(pos);
        file.eof = false;
        r[0] = name == "fseek" ? 0 : u32(pos);
    } else if (name == "fread" || name == "read") {
        const u32 unit = name == "read" ? 1 : r[1];
        const u64 n = u64(unit) * r[2];
        const auto got = min<u64>(n, buf.size() - min(buf.size(), file.pos));
        if (got) memcpy(bus.require(name == "read" ? r[1] : r[0], got, 2), buf.data() + file.pos, got);
        file.pos += got;
        if (got < n) file.eof = true;
        r[0] = unit ? u32(got / unit) : 0;
    } else if (name == "getc" || name == "fgets") {
        if (file.pos >= buf.size()) {
            file.eof = true;
            r[0] = name == "getc" ? 0xffffffff : 0;
            return true;
        }
        if (name == "getc") {
            r[0] = buf[file.pos++];
            return true;
        }
        check(r[1] > 0, "fgets length");
        auto* dest = bus.require(r[0], r[1], 2);
        u32 n = 0;
        while (n + 1 < r[1] && file.pos < buf.size()) {
            if ((dest[n++] = buf[file.pos++]) == '\n') break;
        }
        dest[n] = 0;
    } else if (name == "ungetc") {
        check(file.pos && buf[file.pos - 1] == u8(r[0]), "unsupported ungetc");
        --file.pos;
        file.eof = false;
    } else if (name == "fwrite" || name == "write" || name == "fputs" || name == "putc" || name == "fputc") {
        if (!file.writable) return err(9);
        if (file.append) file.pos = buf.size();
        u8 ch = u8(r[0]);
        const u8* p = &ch;
        size_t n = 1;
        if (name == "write") {
            n = r[2];
            if (n) p = bus.require(r[1], n, 4);
            r[0] = u32(n);
        } else if (name == "fwrite") {
            n = size_t(r[1]) * r[2];
            if (n) p = bus.require(r[0], n, 4);
            r[0] = r[1] ? r[2] : 0;
        } else if (name == "fputs") {
            n = bus.cstr(r[0]).size();
            if (n) p = bus.require(r[0], n, 4);
            r[0] = 1;
        }
        check(n <= 0x10000000 && file.pos + n <= 0x10000000, "VFS capacity");
        if (file.pos + n > buf.size()) buf.resize(file.pos + n);
        if (n) memcpy(buf.data() + file.pos, p, n);
        file.pos += n;
        if (file.path.ends_with(".log") && n) {
            if (opt.metrics) logCommandFrame(cout, buf.data(), file.pos - n, n, costs.frames + 1);
            mirrorLog(cout, p, n);
        }
    } else
        r[0] = 0; // in-memory streams have no pending writes or disk errors
    return true;
}
