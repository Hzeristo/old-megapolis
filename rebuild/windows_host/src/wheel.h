#pragma once
#include "quests.h"
#include "window.h"

// 4.07 city view. Resolve the current window tree on the owner thread. A
// cached address by itself is insufficient after a room change or a relogin.
struct CityCamera : GuestFields {
    u32 view{};
    float x{}, y{}, zoom{}, width{}, height{}, low{}, high{};
    static constexpr u32 table = 0x02ceb230;
    static constexpr u32 commit = CODE + 0x411;

    static void verify(Bus& b, u32 base) {
        // The scroll setter updates +376/+380. The earth projection (slot 96)
        // uses a second pair at +1192/+1196. Match the scene's slot 52 copy
        // at 0x01c27a46 before publishing the new view, including pixel rounding.
        static constexpr struct {
            u32 slot, entry, size, crc;
        } calls[] = {
            {77, 0x01ed1dc5, 144, 0x7af242c8}, {54, 0x01ed0605, 120, 0x3de4b880},
            {52, 0x01ed067d, 80, 0xe9672f07},  {81, 0x016bcee3, 26, 0xcf70d966},
            {75, 0x01ed1cf1, 136, 0x3c755ce6}, {66, 0x01ed1bf1, 256, 0xc65a1c69},
            {96, 0x01c27c0f, 62, 0x83d13413},
        };
        check(guestBytesMatch(b.require(base + 0x01cf5990, 12, RX), 12, 0x2123e1b6), "4.07 framework getter");
        check(guestBytesMatch(b.require(base + 0x01c27a46, 24, RX), 24, 0xa8d1b2a0),
              "4.07 scene projection update");
        for (auto [slot, fn, size, crc] : calls)
            check(b.load<u32>(base + table + slot * 4) == base + fn &&
                      guestBytesMatch(b.require(base + fn - 1, size, RX), size, crc),
                  "4.07 city camera contract");
    }

    static CityCamera read(Bus& b, u32 base) {
        const auto global = at(b, base, QuestQueries::frameworkSlot, 4); // 0x01cf5990
        const auto framework = global ? at(b, word(global), 0, 624) : nullptr;
        if (!framework || word(framework) != base + 0x02c38218) return {};
        const auto core = at(b, word(framework + 28), 0, 8);
        if (!core) return {};
        const auto server = word(core + 4);
        const auto windows = at(b, server, 0, 128);
        // An empty modal list points back to its sentinel in both directions.
        if (!windows || word(windows) != base + 0x02d23f98 || word(windows + 120) != server + 120 ||
            word(windows + 124) != server + 120) return {};
        const auto root = word(windows + 8);
        const auto desktop = at(b, root, 0, 152);
        if (!desktop || word(desktop) != base + 0x02d34d98 || word(desktop + 148) != server) return {};
        const auto country = word(framework + 620);
        const auto parent = at(b, country, 0, 160);
        if (!parent || word(parent) != base + 0x02cead78 || word(parent + 12) != root) return {};
        const auto view = word(parent + 152);
        const auto p = at(b, view, 0, 1232);
        if (!p || word(p) != base + table || word(p + 4) != view || word(p + 12) != country ||
            word(p + 1000) != base + 0x02ceb454 || !p[576] || p[577] || p[578]) return {};
        auto f = [&](u32 off) { return bit_cast<float>(word(p + off)); };
        // Same viewport and content rectangle used by milk_scroll_zoom_area::vfunc[75].
        if (!(f(392) > 0 && f(396) > 0)) return {};
        CityCamera c;
        c.view = view;
        c.x = f(376);
        c.y = f(380);
        c.zoom = f(600);
        c.width = f(36);
        c.height = f(40);
        c.low = max({f(604), c.width / f(392), c.height / f(396)});
        c.high = f(608);
        if (!(c.width > 0 && c.height > 0 && c.low > 0 && c.low <= c.zoom && c.zoom <= c.high &&
              isfinite(c.x) && isfinite(c.y) && isfinite(c.high))) return {};
        return c;
    }
};

// Retarget a critically damped response in log zoom. Preserve the requested
// total across frames and cap a single visual step after a long render.
struct WheelZoom {
    using Clock = chrono::steady_clock;
    CityCamera last{};
    double target{}, velocity{}, ax{}, ay{};
    Clock::time_point previous{}, previousInput{};
    bool moving{};
    struct Step {
        float zoom, x, y;
    };
    bool active() const { return moving; }
    void cancel() {
        last = {};
        moving = false;
        velocity = 0;
    }

    Step advance(const CityCamera& c, Desktop::Input event, u32 w, u32 h, Clock::time_point now) {
        if (!c.view || c.view != last.view || c.zoom != last.zoom || c.x != last.x || c.y != last.y ||
            c.width != last.width || c.height != last.height || c.low != last.low || c.high != last.high)
            cancel();
        if (!c.view || (!event.delta && !active())) return {};
        const double current = log(double(c.zoom));
        if (!active()) target = current;
        if (event.delta) {
            // The old full detent was a 4/3 enlargement. Its inverse must
            // undo it even when the mouse divides a detent into tiny deltas.
            target = clamp(target + log(4. / 3.) * double(event.delta) / WHEEL_DELTA, log(double(c.low)),
                           log(double(c.high)));
            // Touchpads can report a moving cursor along with the scroll deltas.
            // Keep one pivot across reversals and even after settling at a limit.
            const bool stamped = event.received != Clock::time_point{};
            const auto first = stamped ? event.first : now;
            if (!last.view || first - previousInput > Desktop::Input::wheelGap) {
                ax = double(event.x) * c.width / w;
                ay = (double(h - 1) - event.y) * c.height / h;
            }
            previousInput = stamped ? event.received : now;
        }
        // Start on the receiving frame. Cap elapsed time after a stall, and
        // discard velocity pointing away from a newly reversed target.
        const double dt = active() ? clamp(chrono::duration<double>(now - previous).count(), 0., .024) : .010;
        previous = now;
        const double error = target - current;
        constexpr double omega = 46.;
        const double v = clamp(error < 0 ? -velocity : velocity, 0., omega * abs(error));
        const double slope = omega * abs(error) - v;
        const double decay = exp(-omega * dt);
        const double tail = (abs(error) + slope * dt) * decay;
        const double move = min(.065, abs(error) - tail);
        velocity = copysign((v + omega * slope * dt) * decay, error);
        const bool done = abs(error) - move <= .0002;
        const float next = clamp(float(exp(done ? target : current + copysign(move, error))), c.low, c.high);
        moving = !done;
        if (done) velocity = 0;
        last = c;
        if (next == c.zoom) return {};
        // World position under the pointer is (scroll + pointer) / zoom.
        // Apply the same point to both axes before the native edge clamp.
        const double ratio = double(next) / c.zoom;
        return {next, float((c.x + ax) * ratio - ax), float((c.y + ay) * ratio - ay)};
    }
};
