#include "format.h"
#include "math.h"

bool Machine::bionic(const string& name) {
    auto& r = cpu.Regs();
    if (name == "snprintf" || name == "sprintf" || name == "vsnprintf" || name == "vsprintf") {
        const bool bounded = name.find('n') != string::npos && name.find("snprintf") != string::npos;
        const u32 fi = bounded ? 2 : 1;
        Args args{bus, r, fi + 1, name[0] == 'v' ? r[fi + 1] : 0};
        string s = formatGuest(args, bus.cstr(r[fi]));
        const u32 capacity = bounded ? r[1] : u32(s.size() + 1);
        if (capacity) {
            const size_t n = min<size_t>(capacity - 1, s.size());
            auto ptr = bus.require(r[0], n + 1, 2);
            memcpy(ptr, s.data(), n);
            ptr[n] = 0;
        }
        r[0] = u32(s.size());
    } else if (name == "__android_log_print" || name == "fprintf" || name == "printf" || name == "vfprintf") {
        u32 fi = name == "__android_log_print" ? 2 : name == "printf" ? 0 : 1;
        string s = formatGuest({bus, r, fi + 1, name == "vfprintf" ? r[fi + 1] : 0}, bus.cstr(r[fi]));
        if (fi == 1 && files.fds.contains(files.descriptor(r[0]))) {
            auto& f = files.fds.at(files.descriptor(r[0]));
            check(f.writable && f.pos + s.size() < 0x10000000, "formatted file write");
            if (f.append) f.pos = f.data->size();
            if (f.pos + s.size() > f.data->size()) f.data->resize(f.pos + s.size());
            memcpy(f.data->data() + f.pos, s.data(), s.size());
            f.pos += s.size();
        }
        printf("guest %.500s\n", s.c_str());
        r[0] = name == "__android_log_print" ? 1 : u32(s.size());
    } else if (name == "gettimeofday" || name == "time") {
        const auto now = chrono::system_clock::now().time_since_epoch();
        const auto sec = u32(chrono::duration_cast<chrono::seconds>(now).count());
        if (r[0]) bus.store(r[0], sec);
        if (name == "gettimeofday") {
            if (r[0])
                bus.store(r[0] + 4, u32(chrono::duration_cast<chrono::microseconds>(now).count() % 1000000));
            if (r[1]) bus.store(r[1], u64(0));
            r[0] = 0;
        } else
            r[0] = sec;
    } else if (name == "localtime" || name == "gmtime_r" || name == "gmtime") {
        time_t ts = int32_t(bus.load<u32>(r[0]));
        tm utc{};
        check(gmtime_s(&utc, &ts) == 0, "gmtime");
        u32 addr = name == "gmtime_r" ? r[1] : errnoPtr() + 64;
        auto ptr = bus.require(addr, 44, 2);
        memset(ptr, 0, 44);
        static_assert(sizeof(utc) == 36);
        memcpy(ptr, &utc, sizeof utc);
        memcpy(bus.require(errnoPtr() + 112, 4, 2), "UTC", 4);
        bus.store(addr + 40, errnoPtr() + 112);
        r[0] = addr;
    } else if (name == "gettid" || name == "getpid") {
        r[0] = name == "gettid" ? tid() : 407;
    } else if (name == "getuid" || name == "geteuid" || name == "getgid" || name == "getegid") {
        r[0] = 10004;
    } else if (name == "getenv") {
        if (tracing) printf("getenv %s\n", bus.cstr(r[0]).c_str());
        r[0] = 0;
    } else if (name == "strdup")
        r[0] = bus.text(bus.cstr(r[0]));
    else if (name == "memchr" || name == "memmem") {
        if (!r[2] && name == "memchr") {
            r[0] = 0;
            return true;
        }
        const size_t n = name == "memchr" ? r[2] : r[1];
        auto ptr = bus.require(r[0], n, 4);
        if (name == "memchr") {
            auto* hit = static_cast<u8*>(memchr(ptr, int(r[1]), n));
            r[0] = hit ? r[0] + u32(hit - ptr) : 0;
        } else if (r[3]) {
            auto pattern = bus.require(r[2], r[3], 4);
            auto hit = search(ptr, ptr + n, pattern, pattern + r[3]);
            r[0] = hit == ptr + n ? 0 : r[0] + u32(hit - ptr);
        }
    } else if (name == "strchr" || name == "strrchr" || name == "strstr" || name == "strpbrk" ||
               name == "strspn" || name == "strcspn") {
        string s = bus.cstr(r[0]);
        if (name == "strspn" || name == "strcspn") {
            auto test = bus.cstr(r[1]);
            r[0] = u32(name == "strspn" ? strspn(s.c_str(), test.c_str()) : strcspn(s.c_str(), test.c_str()));
        } else {
            auto off = name == "strstr" ? s.find(bus.cstr(r[1]))
                                        : name == "strpbrk" ? s.find_first_of(bus.cstr(r[1]))
                                                            : !r[1] ? s.size()
                                                                    : name == "strchr" ? s.find(char(r[1]))
                                                                                       : s.rfind(char(r[1]));
            r[0] = off == string::npos ? 0 : r[0] + u32(off);
        }
    } else if (name == "strncpy" || name == "strcpy" || name == "strcat") {
        if (name == "strncpy") {
            if (!r[2]) return true;
            auto* dst = bus.require(r[0], r[2], 2);
            u32 i = 0;
            while (i < r[2]) {
                auto x = bus.load<u8>(r[1] + i);
                dst[i++] = x;
                if (!x) break;
            }
            memset(dst + i, 0, r[2] - i);
        } else {
            auto s = bus.cstr(r[1]);
            u32 dest = r[0] + (name == "strcat" ? u32(bus.cstr(r[0]).size()) : 0u);
            memcpy(bus.require(dest, s.size() + 1, 2), s.c_str(), s.size() + 1);
        }
    } else if (name == "strtol" || name == "strtoul" || name == "atoi" || name == "atol" || name == "strtoll" ||
               name == "atoll" || name == "strtod") {
        auto source = bus.cstr(r[0]);
        const bool convert = name.starts_with("str");
        char* end = nullptr;
        int radix = convert ? int(r[2]) : 10;
        if (name != "strtod") check(radix == 0 || (radix >= 2 && radix <= 36), "invalid radix");
        u64 value = 0;
        if (name == "strtod")
            value = bit_cast<u64>(strtod(source.c_str(), &end));
        else if (name == "strtoul")
            value = strtoul(source.c_str(), &end, radix);
        else if (name.ends_with("ll"))
            value = u64(strtoll(source.c_str(), &end, radix));
        else
            value = u64(strtol(source.c_str(), &end, radix));
        if (convert && r[1]) bus.store(r[1], r[0] + u32(end - source.c_str()));
        r[0] = u32(value);
        r[1] = u32(value >> 32);
    } else if (name == "tolower" || name == "toupper" || name == "isdigit" || name == "isspace" ||
               name == "isalpha" || name == "isupper" || name == "islower" || name == "isalnum" ||
               name == "ispunct" || name == "isxdigit" || name == "isgraph" || name == "iscntrl") {
        const int c = r[0] == 0xffffffffu ? -1 : u8(r[0]);
        int result = name == "tolower"
                         ? tolower(c)
                         : name == "toupper"
                               ? toupper(c)
                               : name == "isdigit"
                                     ? isdigit(c)
                                     : name == "isspace"
                                           ? isspace(c)
                                           : name == "isalpha"
                                                 ? isalpha(c)
                                                 : name == "isupper"
                                                       ? isupper(c)
                                                       : name == "islower"
                                                             ? islower(c)
                                                             : name == "isalnum"
                                                                   ? isalnum(c)
                                                                   : name == "ispunct"
                                                                         ? ispunct(c)
                                                                         : name == "isxdigit"
                                                                               ? isxdigit(c)
                                                                               : name == "isgraph" ? isgraph(c)
                                                                                                   : iscntrl(c);
        r[0] = u32(result);
    } else if (name == "dlopen") {
        auto lib = bus.cstr(r[0]);
        if (lib != "libcrashlytics.so") throw runtime_error("unknown guest library " + lib);
        puts("optional library unavailable: libcrashlytics.so");
        constexpr char message[] = "library libcrashlytics.so not installed";
        memcpy(bus.require(errnoPtr() + 512, sizeof message, 2), message, sizeof message);
        r[0] = 0;
    } else if (name == "dlerror") {
        r[0] = bus.load<u8>(errnoPtr() + 512) ? errnoPtr() + 512 : 0;
    } else if (name == "setlocale") {
        const auto locale = r[1] ? bus.cstr(r[1]) : "C";
        if (locale.empty() || locale == "C" || locale == "POSIX" || locale == "C.UTF-8") {
            memcpy(bus.require(errnoPtr() + 128, 2, 2), "C", 2);
            r[0] = errnoPtr() + 128;
        } else
            r[0] = 0;
    } else if (name == "strcoll" || name == "strxfrm") {
        if (name == "strcoll")
            r[0] = u32(bus.cstr(r[0]).compare(bus.cstr(r[1])));
        else {
            auto input = bus.cstr(r[1]);
            auto n = min(input.size() + 1, size_t(r[2]));
            if (n) memcpy(bus.require(r[0], n, 2), input.c_str(), n);
            r[0] = u32(input.size());
        }
    } else if (name == "__get_h_errno") {
        r[0] = errnoPtr() + 4;
    } else if (name == "strerror") {
        string message = "guest errno " + to_string(r[0]);
        if (r[0] == 2) message = "No such file or directory";
        memcpy(bus.require(errnoPtr() + 256, message.size() + 1, 2), message.c_str(), message.size() + 1);
        r[0] = errnoPtr() + 256;
    } else if (name == "socket" && r[0] == 10) {
        // This sandbox exposes no IPv6 transport.
        bus.store(errnoPtr(), 97u);
        r[0] = 0xffffffff;
    } else if (name == "setjmp" || name == "longjmp") {
        // Private guest-only representation for this loader. ARM32 jmp_buf
        // holds 32 words. Keep it copyable without saving a native frame.
        struct Jump {
            u32 tag, sp, lr, pc, cpsr, fpscr, level;
            u32 gpr[8], fp[16];
        };
        static_assert(sizeof(Jump) <= 128);
        if (name == "setjmp") {
            Jump j{0x407a32, r[13], r[14], r[15], cpu.Cpsr(), cpu.Fpscr(), u32(suspended.size())};
            copy_n(r.begin() + 4, 8, j.gpr);
            copy_n(cpu.ExtRegs().begin() + 16, 16, j.fp);
            memcpy(bus.require(r[0], sizeof j, 2), &j, sizeof j);
            r[0] = 0;
        } else {
            Jump j{};
            memcpy(&j, bus.require(r[0], sizeof j, 4), sizeof j);
            check(j.tag == 0x407a32 && j.level == suspended.size() && bus.locate(j.pc, 2, 1),
                  "bad guest longjmp");
            r[13] = j.sp;
            r[14] = j.lr;
            r[15] = j.pc;
            copy_n(j.gpr, 8, r.begin() + 4);
            copy_n(j.fp, 16, cpu.ExtRegs().begin() + 16);
            cpu.ClearExclusiveState();
            cpu.SetCpsr(j.cpsr);
            cpu.SetFpscr(j.fpscr);
            r[0] = r[1] ? r[1] : 1;
        }
    } else if (name == "clock") {
        FILETIME create{}, exit{}, kernel{}, user{};
        check(GetProcessTimes(GetCurrentProcess(), &create, &exit, &kernel, &user) != 0, "GetProcessTimes");
        r[0] = u32((bit_cast<u64>(kernel) + bit_cast<u64>(user)) / 10);
    } else if (name == "sysconf") {
        switch (r[0]) {
        case 0x27:
        case 0x28:
            r[0] = 4096;
            break;
        case 0x60:
        case 0x61:
            r[0] = 1;
            break;
        case 0x62:
            r[0] = 512 * 1024;
            break;
        case 0x63:
            r[0] = 256 * 1024;
            break;
        default:
            throw runtime_error("unknown sysconf key " + hex32(r[0]));
        }
    } else if (name == "srand48") {
        lcg = (u64(r[0]) << 16) | 0x330eu;
    } else if (name == "lrand48") {
        lcg = (lcg * 0x5deece66dULL + 11) & 0xffffffffffffULL;
        r[0] = u32(lcg >> 17);
    } else if (name == "arc4random") {
        unsigned int value = 0;
        check(rand_s(&value) == 0, "OS random");
        r[0] = value;
    } else if (name == "getpriority" || name == "setpriority") {
        check(r[0] == 0 && (!r[1] || r[1] == tid()), "priority target");
        auto& t = threads.at(threadId);
        if (name == "setpriority") {
            t.niceness = clamp(int32_t(r[2]), -20, 19);
            r[0] = 0;
        } else
            r[0] = u32(t.niceness);
    } else if (name == "sched_get_priority_max" || name == "sched_get_priority_min") {
        r[0] = r[0] == 0 ? 0u : name == "sched_get_priority_max" ? 99u : 1u;
    } else if (name == "sscanf") {
        r[0] = scanGuest({bus, r, 2}, bus.cstr(r[0]), bus.cstr(r[1]));
    } else if (name == "div") {
        const auto a = int32_t(r[1]), d = int32_t(r[2]);
        check(d && !(a == INT32_MIN && d == -1), "division fault");
        bus.store(r[0], a / d);
        bus.store(r[0] + 4, a % d);
    } else if (name == "iswspace") {
        const u32 c = r[0];
        r[0] = (c >= 9 && c <= 13) || c == 32 || c == 0x85 || c == 0xa0 || c == 0x1680 ||
               (c >= 0x2000 && c <= 0x200a) || c == 0x2028 || c == 0x2029 || c == 0x202f || c == 0x205f ||
               c == 0x3000;
    } else if (name == "wcslen") {
        u32 n = 0;
        while (n < 0x100000 && bus.load<u32>(r[0] + 4 * n))
            ++n;
        check(n < 0x100000 && !bus.fault, "bad wide string");
        r[0] = n;
    } else if (name == "wmemcpy" || name == "wmemmove") {
        const size_t n = r[2] * 4ull;
        if (n) memmove(bus.require(r[0], n, 2), bus.require(r[1], n, 4), n);
    } else if (name == "wmemset" || name == "wmemcmp" || name == "wmemchr") {
        const u32 n = r[2];
        check(n <= 0x1000000, "wide string count");
        u32 result = 0;
        for (u32 i = 0; i < n; i++) {
            u32 addr = r[0] + 4 * i;
            if (name == "wmemset") {
                bus.store(addr, r[1]);
                continue;
            }
            u32 a = bus.load<u32>(addr);
            if (name == "wmemchr") {
                if (a == r[1]) {
                    result = addr;
                    break;
                }
            } else {
                auto b = bus.load<u32>(r[1] + 4 * i);
                if (a != b) {
                    result = a < b ? 0xffffffffu : 1u;
                    break;
                }
            }
        }
        if (name != "wmemset") r[0] = result;
    } else if (name == "strerror_r") {
        const string message =
            r[0] == 111 ? "Connection refused" : r[0] == 11 ? "Try again" : "guest errno " + to_string(r[0]);
        if (r[2] <= message.size()) {
            r[0] = 34;
            return true;
        }
        memcpy(bus.require(r[1], message.size() + 1, 2), message.c_str(), message.size() + 1);
        r[0] = 0;
    } else if (name == "__gnu_Unwind_Find_exidx") {
        bool known = false;
        for (const auto& seg : bus.regions)
            if (seg.base >= imageBase && seg.base - imageBase < 0x4000000 && seg.base <= r[0] &&
                size_t(r[0] - seg.base) < seg.bytes.size())
                known = true;
        if (++unwindQueries <= 20 || !known)
            printf("exidx tid=%u pc=%08x records=%u\n", tid(), r[0], known ? unwindCount : 0);
        bus.store(r[1], known ? unwindCount : 0u);
        r[0] = known ? exidx : 0u;
    } else if (name == "timegm64" || name == "mktime" || name == "strftime") {
        const auto addr = name == "strftime" ? r[3] : r[0];
        tm value{};
        memcpy(&value, bus.require(addr, sizeof value, 4), sizeof value);
        if (name == "strftime") {
            auto fmt = bus.cstr(r[2]);
            for (size_t i = 0; i < fmt.size(); i++)
                if (fmt[i] == '%') {
                    if (fmt.at(++i) == '#') ++i;
                    check(string("aAbBcCdDeFgGhHIjmMnprRStTuUVwWxXyYzZ%").find(fmt.at(i)) != string::npos,
                          "unsupported strftime");
                }
            check(r[1] && r[1] <= (1 << 20), "strftime length");
            r[0] =
                u32(strftime(reinterpret_cast<char*>(bus.require(r[0], r[1], 2)), r[1], fmt.c_str(), &value));
        } else {
            const auto t = _mkgmtime64(&value);
            if (t >= 0) memcpy(bus.require(addr, sizeof value, 2), &value, sizeof value);
            r[0] = u32(t);
            r[1] = u32(u64(t) >> 32);
        }
    } else
        return mathCall(name, bus, r);
    return true;
}
