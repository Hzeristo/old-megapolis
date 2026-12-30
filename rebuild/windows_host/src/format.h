#pragma once
#include "bus.h"

// ARMv7 Android uses the base AAPCS for variadic arguments. A va_list in
// memory is a guest pointer, never a host va_list.
struct Args {
    Bus& b;
    const array<u32, 16>& r;
    u32 index;
    u32 va = 0;
    u32 word() {
        if (va) {
            auto x = b.load<u32>(va);
            va += 4;
            return x;
        }
        const u32 i = index++;
        return i < 4 ? r[i] : b.load<u32>(r[13] + 4 * (i - 4));
    }
    u64 wide() {
        if (va)
            va = (va + 7) & ~7u;
        else
            index = (index + 1) & ~1u;
        const u64 lo = word();
        return lo | (u64(word()) << 32);
    }
};

template <class T> static string renderPart(const string& format, T v) {
    int size = snprintf(nullptr, 0, format.c_str(), v);
    check(size >= 0 && size <= (1 << 20), "format size");
    string result(size, 0);
    snprintf(result.data(), size + 1, format.c_str(), v);
    return result;
}

static string formatGuest(Args a, const string& format) {
    string out;
    size_t i = 0;
    while (i < format.size()) {
        char ch = format[i++];
        if (ch != '%') {
            out += ch;
            continue;
        }
        if (format.at(i) == '%') {
            out += '%';
            ++i;
            continue;
        }
        string flags = "%";
        while (string("-+ #0").find(format.at(i)) != string::npos)
            flags += format[i++];
        auto width = [&]() -> int {
            if (format.at(i) == '*') {
                ++i;
                int n = int(a.word());
                check(n >= -65536 && n <= 65536, "width");
                return n;
            }
            int n = 0;
            while (isdigit(u8(format.at(i)))) {
                n = n * 10 + (format[i++] - '0');
                check(n <= 65536, "width");
            }
            return n;
        };
        if (int w = width()) {
            if (w < 0) flags += "-";
            flags += to_string(abs(w));
        }
        int prec = -1;
        if (format.at(i) == '.') {
            ++i;
            prec = width();
            if (prec >= 0) flags += "." + to_string(prec);
        }
        string length;
        while (string("hlztjL").find(format.at(i)) != string::npos)
            length += format[i++];
        const bool wide = length == "ll" || length == "j";
        ch = format.at(i++);
        switch (ch) {
        case 'd':
        case 'i':
            out += renderPart(flags + "lld", wide ? int64_t(a.wide()) : int64_t(int32_t(a.word())));
            break;
        case 'u':
        case 'x':
        case 'X':
        case 'o':
            out += renderPart(flags + "ll" + ch, wide ? a.wide() : u64(a.word()));
            break;
        case 'c':
            out += renderPart(flags + "c", int(a.word()) & 255);
            break;
        case 's': {
            check(length.empty(), "wide format string");
            u32 ptr = a.word();
            string s;
            if (!ptr)
                s = "(null)";
            else if (prec < 0)
                s = a.b.cstr(ptr);
            else
                for (int j = 0; j < prec; ++j) {
                    auto v = a.b.load<u8>(ptr + j);
                    if (!v) break;
                    s += char(v);
                }
            out += renderPart(flags + "s", s.c_str());
            break;
        }
        case 'p':
            out += renderPart(string("%#x"), a.word());
            break;
        case 'f':
        case 'e':
        case 'g':
        case 'G':
        case 'E':
        case 'F':
            out += renderPart(flags + ch, bit_cast<double>(a.wide()));
            break;
        default:
            throw runtime_error("unsupported printf field: " + format.substr(0, 120));
        }
        check(out.size() <= 1 << 20, "formatted text limit");
    }
    return out;
}

// scanf writes into guest buffers, never host pointers supplied by the client.
static u32 scanGuest(Args args, const string& s, const string& fmt) {
    auto& bus = args.b;
    u32 fields = 0;
    size_t i = 0, j = 0;
    auto space = [&] {
        while (i < s.size() && isspace(u8(s[i])))
            ++i;
    };
    while (j < fmt.size()) {
        auto ch = fmt[j++];
        if (isspace(u8(ch))) {
            space();
            continue;
        }
        if (ch != '%' || fmt.at(j) == '%') {
            if (ch == '%') ++j;
            if (i >= s.size() || s[i++] != ch) break;
            continue;
        }
        bool discard = fmt.at(j) == '*';
        if (discard) ++j;
        size_t width = 0;
        while (isdigit(u8(fmt.at(j)))) {
            width = width * 10 + (fmt[j++] - '0');
            check(width <= 1 << 24, "scan width");
        }
        string len;
        while (string("hlztj").find(fmt.at(j)) != string::npos)
            len += fmt[j++];
        ch = fmt.at(j++);
        if (ch != '[' && ch != 'c' && ch != 'n') space();
        if (i == s.size() && ch != 'n') return fields ? fields : 0xffffffff;
        const auto dst = discard ? 0 : args.word();
        const auto end = width ? min(s.size(), i + width) : s.size();
        if (ch == '[' || ch == 's' || ch == 'c') {
            bool inverse = false;
            string chars;
            if (ch == '[') {
                inverse = fmt.at(j) == '^';
                if (inverse) ++j;
                if (fmt.at(j) == ']') chars += fmt[j++];
                while (fmt.at(j) != ']') {
                    auto c = fmt.at(j++);
                    chars += c;
                    if (fmt.at(j) == '-' && fmt.at(j + 1) != ']') {
                        ++j;
                        for (int first = u8(c) + 1; first <= u8(fmt.at(j)); ++first)
                            chars += char(first);
                        ++j;
                    }
                }
                ++j;
            }
            const auto begin = i;
            if (ch == 'c')
                i = width ? end : i + 1;
            else if (ch == 's')
                while (i < end && !isspace(u8(s[i])))
                    ++i;
            else
                while (i < end && (inverse == (chars.find(s[i]) == string::npos)))
                    ++i;
            if (i == begin) break;
            if (!discard) {
                auto p = bus.require(dst, i - begin + (ch != 'c'), 2);
                memcpy(p, s.data() + begin, i - begin);
                if (ch != 'c') p[i - begin] = 0;
            }
        } else {
            u64 value = i;
            if (ch != 'n') {
                check(string("iduxXopfeEgG").find(ch) != string::npos, "unsupported scan format " + fmt);
                auto sub = s.substr(i, end - i);
                char* tail = nullptr;
                if (string("feEgG").find(ch) != string::npos) {
                    double x = strtod(sub.c_str(), &tail);
                    if (len == "l") {
                        value = bit_cast<u64>(x);
                        len = "ll";
                    } else
                        value = bit_cast<u32>(float(x));
                } else {
                    const int base =
                        ch == 'i' ? 0 : ch == 'o' ? 8 : (ch == 'x' || ch == 'X' || ch == 'p') ? 16 : 10;
                    value = strtoull(sub.c_str(), &tail, base);
                }
                if (tail == sub.data()) break;
                i += tail - sub.data();
            }
            if (!discard) {
                if (len == "hh")
                    bus.store(dst, u8(value));
                else if (len == "h")
                    bus.store(dst, u16(value));
                else if (len == "ll" || len == "j")
                    bus.store(dst, value);
                else
                    bus.store(dst, u32(value));
            }
        }
        if (!discard && ch != 'n') ++fields;
    }
    return fields;
}
