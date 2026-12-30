#pragma once
#include "quests.h"
#include <atomic>
#include <memory>

// No guest address or borrowed memory crosses the native worker boundary.
// A plan is indexed by position in the original 4.07 quest vector. Only the
// first conjunct can be consumed. Passing it always leaves ARM in charge.
struct QuestForecast {
    enum class Kind : u8 { Unknown, Id, League, Parent, Level, Event };
    enum class Verdict : u8 { Unknown, Pass, Fail, Outside, NoEvent };
    struct Rule {
        u32 quest{}, key{}, index{};
        Kind kind{};
        u8 mode{};
        u32 rooms{}, count{};
    };
    struct Fact {
        u32 state{};
        bool known{}, timed{}, special{};
        bool operator==(const Fact&) const = default;
    };
    struct Plan {
        vector<Rule> rules;
        vector<u32> keys;
        vector<u32> rooms;
    };
    struct Work {
        shared_ptr<const Plan> plan;
        u64 ticket{}, frame{}, sent{}, start{}, done{};
        u32 room{}, level{};
        bool hasParents{};
        bool noEvents{};
        vector<int32_t> parents;
        vector<Fact> targets;
        vector<Verdict> answers;
    };
    using Clock = chrono::steady_clock;
    static u64 now() {
        return u64(chrono::duration_cast<chrono::nanoseconds>(Clock::now().time_since_epoch()).count());
    }
    static Verdict evaluate(const Work& w, const Rule& r) {
        if (r.count) {
            auto first = w.plan->rooms.begin() + r.rooms;
            if (find(first, first + r.count, w.room) == first + r.count) return Verdict::Outside;
        }
        bool ok;
        switch (r.kind) {
        case Kind::Event:
            return w.noEvents ? Verdict::NoEvent : Verdict::Unknown;
        case Kind::Id:
        case Kind::League: {
            if (r.index >= w.targets.size()) return Verdict::Unknown;
            const Fact& t = w.targets[r.index];
            if (!t.known) return Verdict::Unknown;
            // The supported deadline getters return zero or INT64_MAX.
            // The client's remaining-time helper returns -1 for both.
            switch (r.mode) {
            case 1:
                ok = t.state != 0 && t.state != 2 && !t.timed && (t.state != 4 || t.special);
                break;
            case 2:
                ok = t.state == 0;
                break;
            case 3:
                ok = t.state == 2;
                break;
            default:
                return Verdict::Unknown;
            }
            if (ok && r.kind == Kind::League) return Verdict::Unknown;
            break;
        }
        case Kind::Parent:
            if (!w.hasParents) return Verdict::Unknown;
            ok = binary_search(w.parents.begin(), w.parents.end(), int32_t(r.key));
            break;
        case Kind::Level:
            ok = int32_t(w.level) >= int32_t(r.key);
            break;
        default:
            return Verdict::Unknown;
        }
        return ok ? Verdict::Pass : Verdict::Fail;
    }
    static void solve(Work& w) {
        w.start = now();
        for (size_t i = 0; i < w.plan->rules.size(); ++i) w.answers[i] = evaluate(w, w.plan->rules[i]);
        w.done = now();
    }
    // One bounded slot. Only shutdown may wait. A new publication discards a
    // completed stale result, or declines this frame if the worker is busy.
    class Worker {
        enum class State { Idle, Issued, Ready, Shutdown };
        atomic<State> state{State::Idle};
        Work slot;
        thread worker;
        void loop() {
            for (;;) {
                auto s = state.load(memory_order_acquire);
                if (s == State::Shutdown) return;
                if (s != State::Issued) {
                    state.wait(s, memory_order_acquire);
                    continue;
                }
                solve(slot);
                state.store(State::Ready, memory_order_release);
                state.notify_one();
            }
        }

    public:
        Worker() : worker([this] { loop(); }) {}
        ~Worker() {
            state.wait(State::Issued, memory_order_acquire);
            state.store(State::Shutdown, memory_order_release);
            state.notify_one();
            worker.join();
        }
        bool vacant() const { return state.load(memory_order_acquire) == State::Idle; }
        bool collect(Work& out) {
            if (state.load(memory_order_acquire) != State::Ready) return false;
            out = move(slot);
            state.store(State::Idle, memory_order_release);
            return true;
        }
        void issue(Work&& w) {
            check(state.load(memory_order_acquire) == State::Idle, "duplicate requirement dispatch");
            slot = move(w);
            state.store(State::Issued, memory_order_release);
            state.notify_one();
        }
    };
};

// Owner-only decoder. Read live allocation bounds on every access, including
// the second read immediately before a predicted result can be used.
struct QuestPrerequisites : GuestFields, QuestForecast {
    struct Context {
        u32 processor{}, game{}, owner{}, first{}, end{}, room{};
        bool operator==(const Context&) const = default;
    };
    static constexpr u32 publishPC = 0x1cf5aa6, beginPC = 0x1b68d76, visitPC = 0x1b68d92,
                         advancePC = 0x1b68e7a, endPC = 0x1b68e84;
    static constexpr u32 firstCall = 0x1b41bae, firstBranch = 0x1b41bb2, listBranch = 0x1b69cc0;
    static constexpr u32 maxQuests = 65536;
    static bool realRef(Bus& b, u32 address) {
        auto p = at(b, address, 4, 4);
        return p && word(p) > 0 && word(p) < INT32_MAX;
    }
    static bool context(Bus& b, u32 base, Context& ctx) {
        auto f = at(b, base, QuestQueries::frameworkSlot, 4);
        if (!f) return false;
        auto owner = at(b, word(f), 0, 728);
        if (!owner || !realRef(b, word(owner + 724)) || !realRef(b, word(owner + 588))) return false;
        auto vf = at(b, word(owner), 280, 4);
        if (!vf || word(vf) != base + 0x19ec523) return false;
        u32 proc = word(owner + 720), game = word(owner + 584);
        auto c = at(b, proc, 0, 490);
        auto room = at(b, game, 668, 4);
        if (!room || !c || word(c) != base + 0x2c6c048 || word(c + 16) != base + 0x2c6c14c) return false;
        const auto first = word(c + 52), end = word(c + 56);
        if (!first || first >= end || (end - first) % 8 || end - first > 8 * maxQuests) return false;
        ctx = {proc, game, word(f), first, end, word(room)};
        return true;
    }
    static optional<bool> roomIncludes(Bus& b, const u8* q, u32 room) {
        u32 first = word(q + 144), end = word(q + 148);
        if (first == end) return true;
        if (!first || first > end || (end - first) % 4 || end - first > 256) return nullopt;
        auto list = at(b, first, 0, end - first);
        if (!list) return nullopt;
        for (u32 i = 0; i < end - first; i += 4)
            if (word(list + i) == room) return true;
        return false;
    }
    static bool ordinary(u32 base, const u8* q) {
        // Source quest is inactive, has no skip conditions, and a failing
        // prerequisite goes directly to the side-effect-free early return.
        return word(q) == base + 0x2c6c920 && !word(q + 428) && q[419] && q[360] &&
               word(q + 312) == word(q + 316);
    }
    static const u8* predicate(Bus& b, const u8* q, u32& address) {
        auto start = word(q + 288), end = word(q + 292);
        if (start >= end || (end - start) % 4 || end - start > 4096) return nullptr;
        auto first = at(b, start, 0, 4);
        if (!first) return nullptr;
        address = word(first);
        return at(b, address, 0, 28);
    }
    static Kind type(const u8* req, u32 base) {
        switch (word(req) - base) {
        case 0x2c6d308:
            return Kind::League;
        case 0x2d148f8:
            return Kind::Id;
        case 0x2d14820:
            return Kind::Parent;
        case 0x2c6db84:
            return Kind::Level;
        default:
            return Kind::Unknown;
        }
    }
    static bool operand(Bus& b, const Context& ctx, u32 p, const u8* req, Rule& rule) {
        switch (rule.kind) {
        case Kind::Id:
        case Kind::League: {
            // Multiple IDs, deadlines and other operators still use ARM.
            if (word(req + 24) - word(req + 20) != 4) return false;
            auto id = at(b, word(req + 20), 0, 4);
            auto mode = at(b, p, 36, 4);
            if (!id || !mode || word(mode) < 1 || word(mode) > 3) return false;
            rule.key = word(id);
            rule.mode = u8(word(mode));
            return true;
        }
        case Kind::Parent:
            if (word(req + 24) != ctx.processor + 400) return false;
            rule.key = word(req + 20);
            return true;
        case Kind::Level: {
            auto name = at(b, p, 28, 4);
            if (!name) return false;
            auto s = QuestQueries::str(b, word(name));
            if (!s || !s->empty()) return false;
            rule.key = word(req + 24);
            return true;
        }
        default:
            return false;
        }
    }
    // Boost integer-key index used by sqc_quests_processor. A failed
    // lookup is never evidence that a prerequisite is false.
    static Fact lookup(Bus& b, u32 base, u32 processor, u32 id) {
        auto table = at(b, processor, 28, 24);
        if (!table) return {};
        auto count = word(table + 4);
        if (!count || count > (1u << 22) || !word(table + 8)) return {};
        u32 bucket = id % count;
        auto head = at(b, word(table + 20), 4 * bucket, 4);
        auto pred = head ? at(b, word(head), 0, 4) : nullptr;
        if (!pred) return {};
        auto next = word(pred);
        for (u32 i = 0; next > 12 && i < 64; ++i) {
            auto entry = at(b, next - 12, 0, 20);
            if (!entry || word(entry + 16) % count != bucket) return {};
            if (word(entry) == id && word(entry + 16) == id) {
                if (!realRef(b, word(entry + 8))) return {};
                return readFact(b, base, word(entry + 4), id);
            }
            next = word(entry + 12);
        }
        return {};
    }
    static Fact readFact(Bus& b, u32 base, u32 target, u32 id) {
        auto q = b.spanPrefix(target, 432);
        if (!q || word(q + 76) != id) return {};
        auto state = word(q + 428);
        bool timed = false;
        switch (word(q) - base) {
        case 0x2c6c920: {
            auto custom = at(b, target, 492, 4);
            if (!custom || word(custom)) return {};
            break;
        }
        case 0x2c6cbb4:
        case 0x2c6cce8: {
            auto tail = at(b, target, 512, 60);
            if (!tail || word(tail + 56)) return {};
            u64 deadline = 0, start = 0;
            memcpy(&deadline, tail, 8);
            memcpy(&start, tail + 32, 8);
            if (deadline && deadline != INT64_MAX) return {};
            timed = start > 0 && start < u64(INT64_MAX);
            break;
        }
        default:
            return {};
        }
        return {state, true, timed, q[157] != 0};
    }
    static bool parents(Bus& b, u32 proc, vector<int32_t>& result) {
        auto set = at(b, proc, 400, 24);
        if (!set) return false;
        auto n = word(set + 20), node = word(set + 8);
        if (n > maxQuests) return false;
        vector<u32> path;
        result.clear();
        while (node || !path.empty()) {
            while (node) {
                if (path.size() >= 64) return false;
                auto p = at(b, node, 0, 20);
                if (!p) return false;
                path.push_back(node);
                node = word(p + 8);
            }
            auto p = at(b, path.back(), 0, 20);
            path.pop_back();
            if (!p || result.size() >= n) return false;
            auto k = int32_t(word(p + 16));
            if (!result.empty() && result.back() >= k) return false;
            result.push_back(k);
            node = word(p + 12);
        }
        return result.size() == n;
    }
    static bool absent(Bus& b, u32 proc, int32_t key) {
        auto root = at(b, proc, 408, 4);
        if (!root) return false;
        auto node = word(root);
        for (unsigned i = 0; node && i < 64; ++i) {
            auto p = at(b, node, 0, 20);
            if (!p) return false;
            auto k = int32_t(word(p + 16));
            if (k == key) return false;
            node = word(p + (key < k ? 8 : 12));
        }
        return !node;
    }

    unique_ptr<Worker> worker;
    shared_ptr<const Plan> plan;
    Context stamp{};
    Work work;
    ofstream trace;
    u64 submitted{}, issued{}, used{}, late{}, busy{}, stale{}, discarded{}, interrupted{}, rebuilt{},
        skipped{}, verified{}, passed{}, evaluated{}, other{}, scans{}, captureNs{}, solveNs{}, elapsedNs{},
        idleFrames{};
    u64 start{}, frame{}, pendingTicket{};
    u32 stack{}, hits{}, positives{}, rejected{}, visits{}, compared{}, checkedFirst{}, checkedList{};
    u32 last{}, expectedReq{}, expectedObj{};
    u32 guarded{}, inactive{}, specialEvent{}, roomChanged{}, targetChanged{};
    bool running{}, usable{}, compare{}, invalidate{}, serial{}, retired{}, partial{};
    Verdict expected{};
    u64 outside{}, emptyEvents{}, conditions{};
    static bool noActiveEvents(Bus& b, u32 processor) {
        auto v = at(b, processor, 512, 8);
        return v && word(v) == word(v + 4);
    }
    vector<u32> seen;
    u32 batch{};
    bool occupied() const { return running && usable && !partial; }
    // Invalid data at compilation simply leaves a hole in the plan.
    static shared_ptr<const Plan> compile(Bus& b, u32 base, const Context& ctx) {
        auto list = at(b, ctx.first, 0, ctx.end - ctx.first);
        if (!list) return {};
        auto result = make_shared<Plan>();
        result->rules.resize((ctx.end - ctx.first) / 8);
        unordered_map<u32, u32> refs;
        for (u32 i = 0; i < result->rules.size(); ++i) {
            const auto obj = word(list + i * 8);
            auto q = b.spanPrefix(obj, 432);
            if (!q) continue;
            Rule& rule = result->rules[i];
            rule.quest = word(q + 76);
            u32 first = word(q + 144), end = word(q + 148);
            if (first != end) {
                if (!first || first > end || (end - first) % 4 || end - first > 256) continue;
                auto rooms = at(b, first, 0, end - first);
                if (!rooms) continue;
                rule.rooms = u32(result->rooms.size());
                rule.count = (end - first) / 4;
                for (u32 j = 0; j < end - first; j += 4) result->rooms.push_back(word(rooms + j));
            }
            if (word(q) == base + 0x2c6cbb4 || word(q) == base + 0x2c6cce8) {
                rule.kind = Kind::Event;
                continue;
            }
            if (word(q) != base + 0x2c6c920) continue;
            u32 address = 0;
            auto req = predicate(b, q, address);
            if (!req) continue;
            rule.kind = type(req, base);
            if (!operand(b, ctx, address, req, rule)) {
                rule.kind = Kind::Unknown;
                continue;
            }
            if (rule.kind == Kind::Id || rule.kind == Kind::League) {
                auto [where, added] = refs.try_emplace(rule.key, u32(result->keys.size()));
                if (added) result->keys.push_back(rule.key);
                rule.index = where->second;
            }
        }
        return result;
    }
    void publish(Bus& b, u32 base, u32 owner, u64 current, bool available) {
        if (pendingTicket) {
            ++discarded;
            pendingTicket = 0;
        }
        if (!available || running) return;
        auto link = at(b, owner, 720, 4);
        auto dirty = link ? at(b, word(link), 489, 1) : nullptr;
        if (!dirty || !*dirty) return;
        const auto t0 = now();
        if (worker) {
            worker->collect(work);
            if (!worker->vacant()) {
                ++busy;
                return;
            }
        }
        Context c{};
        if (!context(b, base, c) || c.owner != owner) return;
        const auto level = at(b, c.game, 76, 4);
        if (!level) return;
        bool fresh = !plan || stamp != c || invalidate;
        if (fresh) {
            plan = compile(b, base, c);
            if (!plan) return;
            ++rebuilt;
            invalidate = false;
            seen.assign(plan->keys.size(), 0);
        }
        stamp = c;
        work.plan = plan;
        work.ticket = ++submitted;
        work.frame = current;
        work.room = c.room;
        work.level = word(level);
        work.noEvents = noActiveEvents(b, c.processor);
        work.hasParents = parents(b, c.processor, work.parents);
        work.targets.resize(plan->keys.size());
        for (u32 i = 0; i < plan->keys.size(); ++i)
            work.targets[i] = lookup(b, base, c.processor, plan->keys[i]);
        work.answers.resize(plan->rules.size());
        work.sent = now();
        pendingTicket = work.ticket;
        if (worker) {
            worker->issue(move(work));
            ++issued;
        } else
            solve(work);
        auto ns = now() - t0;
        captureNs += ns;
        if (trace.is_open())
            trace << "publish," << current << ',' << pendingTicket << ',' << ns / 1000 << ','
                  << plan->rules.size() << ',' << plan->keys.size() << ',' << fresh << ",0,0,0,0,0,0,0\n";
    }
    void begin(Bus& b, u32 base, const array<u32, 16>& r, u64 current, bool available) {
        if (r[6] == r[0]) return;
        running = true;
        usable = partial = false;
        stack = r[13];
        frame = current;
        start = now();
        ++scans;
        hits = positives = visits = rejected = compared = checkedFirst = checkedList = 0;
        expected = Verdict::Unknown;
        last = 0;
        auto ticket = exchange(pendingTicket, 0);
        if (!ticket) {
            ++idleFrames;
            return;
        }
        if (worker && !worker->collect(work)) {
            ++late;
            return;
        }
        Context c{};
        if (!available || ticket != work.ticket || work.frame + 1 != current || !context(b, base, c) ||
            c != stamp || r[4] != c.processor || r[8] != c.game || r[6] != c.first || r[0] != c.end ||
            work.plan != plan || work.room != c.room) {
            ++stale;
            return;
        }
        usable = true;
        ++used;
        solveNs += work.done - work.start;
    }
    void finish() {
        if (usable) {
            if (!partial && visits != work.answers.size()) {
                ++interrupted;
                invalidate = true;
            }
            if (compare)
                check(compared == hits && checkedFirst == checkedList + positives,
                      "unverified prerequisite branches");
            evaluated += visits;
            if (compare) {
                verified += compared;
                passed += positives;
            } else
                skipped += hits;
            other += rejected;
        }
        auto duration = now() - start;
        elapsedNs += duration;
        if (trace.is_open())
            trace << "scan," << frame << ',' << (usable ? work.ticket : 0) << ',' << duration / 1000 << ','
                  << visits << ",0,0," << hits << ',' << positives << ',' << rejected << ',' << compared
                  << ',' << (usable ? (work.start - work.sent) / 1000 : 0) << ','
                  << (usable ? (work.done - work.start) / 1000 : 0) << ','
                  << (usable && start >= work.done ? (start - work.done) / 1000 : 0) << '\n';
        running = usable = false;
    }
    static bool quietTimers(Bus& b, u32 base) {
        auto ptr = at(b, base, 0x2d53338, 4);
        auto level = ptr ? at(b, word(ptr), 0, 4) : nullptr;
        return level && int32_t(word(level)) < 6;
    }
    Verdict checkRule(Bus& b, u32 base, u32 i, u32 obj) {
        auto verdict = work.answers[i];
        if (verdict == Verdict::Unknown || (!compare && verdict == Verdict::Pass)) return Verdict::Unknown;
        const auto& rule = plan->rules[i];
        auto q = b.spanPrefix(obj, 432);
        if (!q || word(q + 76) != rule.quest) {
            invalidate = true;
            return Verdict::Unknown;
        }
        auto inside = roomIncludes(b, q, stamp.room);
        if (!inside || (*inside == (verdict == Verdict::Outside))) {
            ++roomChanged;
            invalidate = true;
            return Verdict::Unknown;
        }
        if (!*inside) return verdict;
        if (verdict == Verdict::NoEvent) {
            if ((word(q) != base + 0x2c6cbb4 && word(q) != base + 0x2c6cce8) || word(q + 428) ||
                !noActiveEvents(b, stamp.processor)) {
                ++specialEvent;
                return Verdict::Unknown;
            }
            return verdict;
        }
        if (!ordinary(base, q)) {
            if (!q[360])
                ++guarded;
            else
                ++inactive;
            return Verdict::Unknown;
        }
        u32 address = 0;
        auto req = predicate(b, q, address);
        Rule current{};
        if (!req || type(req, base) != rule.kind) {
            invalidate = true;
            return Verdict::Unknown;
        }
        current.kind = rule.kind;
        if (!operand(b, stamp, address, req, current) || current.key != rule.key ||
            current.mode != rule.mode) {
            invalidate = true;
            return Verdict::Unknown;
        }
        if (rule.kind == Kind::Id || rule.kind == Kind::League) {
            // Reuse only within a continuous run with no intervening guest
            // code. Another callback could have changed any target.
            if (seen[rule.index] != batch) {
                if (lookup(b, base, stamp.processor, rule.key) != work.targets[rule.index]) {
                    ++targetChanged;
                    return Verdict::Unknown;
                }
                seen[rule.index] = batch;
            }
        } else if (rule.kind == Kind::Level) {
            auto level = at(b, stamp.game, 76, 4);
            if (!level || word(level) != work.level) return Verdict::Unknown;
        } else if (rule.kind == Kind::Parent) {
            if (verdict != Verdict::Fail || !absent(b, stamp.processor, int32_t(rule.key)))
                return Verdict::Unknown;
        }
        expectedReq = address;
        expectedObj = obj;
        return verdict;
    }
    void visit(Bus& b, u32 base, array<u32, 16>& r) {
        const auto cur = r[6];
        if (!usable || partial) {
            r[5] = b.load<u32>(cur);
            return;
        }
        if (r[4] != stamp.processor || cur != stamp.first + 8 * visits || cur >= stamp.end) {
            invalidate = partial = true;
            ++interrupted;
            expected = Verdict::Unknown;
            r[5] = b.load<u32>(cur);
            return;
        }
        if (++batch == 0) {
            fill(seen.begin(), seen.end(), 0);
            ++batch;
        }
        const auto list = at(b, cur, 0, stamp.end - cur);
        const auto proc = b.spanPrefix(stamp.processor, 60);
        const auto fw = b.spanPrefix(stamp.owner, 728);
        const auto game = b.spanPrefix(stamp.game, 672);
        const auto global = at(b, base, QuestQueries::frameworkSlot, 4);
        // Guest callbacks can occur between runs. Never retain a pointer
        // across one, or borrow a result from before a context switch.
        const bool eligible = list && proc && word(proc + 52) == stamp.first &&
                              word(proc + 56) == stamp.end && global && word(global) == stamp.owner && fw &&
                              word(fw + 584) == stamp.game && word(fw + 720) == stamp.processor && game &&
                              word(game + 668) == stamp.room && r[8] == stamp.room && quietTimers(b, base);
        u32 node = cur;
        bool reset = false;
        do {
            const u32 obj = eligible ? word(list + (node - cur)) : 0;
            const auto want = eligible ? checkRule(b, base, visits, obj) : Verdict::Unknown;
            ++visits;
            const bool skip = want == Verdict::Fail || want == Verdict::Outside || want == Verdict::NoEvent;
            if (skip) {
                ++hits;
                if (want == Verdict::Fail)
                    ++conditions;
                else if (want == Verdict::Outside)
                    ++outside;
                else
                    ++emptyEvents;
            } else if (want == Verdict::Pass)
                ++positives;
            else if (eligible && work.answers[visits - 1] != Verdict::Pass &&
                     work.answers[visits - 1] != Verdict::Unknown)
                ++rejected;
            if (compare || !skip) {
                expected = want;
                last = 0;
                r[6] = node;
                r[5] = eligible ? obj : b.load<u32>(node);
                return;
            }
            if (node == cur) {
                b.store<u32>(stack + 144, r[8]);
            }
            if (!reset && want == Verdict::Fail) {
                reset = true;
                b.store<u8>(stack + 108, 0);
                b.store<u8>(stack + 116, 0);
            }
            node += 8;
        } while (node < stamp.end);
        r[6] = node - 8;
        r[5] = b.load<u32>(node - 8);
        r[15] = base + advancePC;
    }

    void install(Bus& b, u32 base, PrerequisiteMode mode, bool metrics) {
        compare = mode == PrerequisiteMode::Compare;
        serial = mode == PrerequisiteMode::Serial;
        b.enableSpanIndex();
        struct Site {
            u32 rva, size, crc;
        };
        static constexpr Site sites[] = {
            {0x1cf5a84, 56, 0xbc9cd2e9},  {0x1a4d8fe, 78, 0xa05d0a66},  {0x1b68cb0, 506, 0xc7f9a95b},
            {0x1b69c00, 282, 0x7e1e4811}, {0x1b6a368, 28, 0xd1e593eb},  {0x1b41b96, 98, 0xa39a3340},
            {0x1b6a9c0, 34, 0xd91aa833},  {0x1b44c18, 44, 0x38f22fb2},  {0xcd8c08, 30, 0x3bace526},
            {0x13715a4, 408, 0xd6640716}, {0x1b74214, 676, 0xe47bba00}, {0x1b64814, 78, 0xae111b47},
            {0x1b5ba92, 104, 0xaa6cc728}, {0x136c0ba, 50, 0xb05012e2},  {0x136c438, 52, 0xab75d56f},
            {0x136c1fc, 6, 0xad2469eb},   {0x1368a30, 16, 0x4e1f0494},  {0xcd8c8e, 6, 0x8e0b0fb5},
            {0x1b457a8, 94, 0x5f95bbaa},  {0x1b45830, 6, 0x18d74567},   {0x1b73904, 32, 0xe324e4d5},
            {0x1b76ffa, 74, 0x023d18d7},  {0x137527a, 42, 0xe46d5db6},  {0x1b73be4, 24, 0xac98d8ab},
            {0xc339da, 132, 0xcc0cb480},  {0x19ec522, 44, 0x646b1a45},  {0xbcdad4, 110, 0x426004e2},
            {0xbce020, 144, 0xeb73ebd0},  {0x1b6d558, 180, 0xd77776db}, {0xc6981c, 156, 0x4d969ccf},
            {0x1b50604, 88, 0x91c67682},  {0x136c086, 4, 0x6632535c},   {0x19ec46c, 38, 0xd69d5afd},
            {0xc1ff80, 154, 0x29e3633c},  {0x1a1b7d0, 284, 0xef32cd4d}};
        for (auto [pc, n, crc] : sites)
            check(guestBytesMatch(b.require(base + pc, n, RX), n, crc),
                  "unsupported prerequisite code " + hex32(pc));
        const auto verifySlot = [&](u32 vt, u32 slot, u32 target) {
            check(word(b.require(base + vt + slot * 4, 4, 4)) == base + target + 1,
                  "unsupported quest vtable " + hex32(vt));
        };
        verifySlot(0x2c6c048, 30, 0x1b6a9c0);
        verifySlot(0x2c6d308, 5, 0x13715a4);
        verifySlot(0x2d148f8, 5, 0x1b74214);
        verifySlot(0x2d14820, 5, 0x1b73904);
        verifySlot(0x2c6db84, 5, 0x137527a);
        for (u32 vt : {0x2c6c920u, 0x2c6cbb4u, 0x2c6cce8u}) {
            bool basic = vt == 0x2c6c920;
            verifySlot(vt, 14, 0xcd8c08);
            verifySlot(vt, 21, basic ? 0xcd8c22 : 0x136c086);
            verifySlot(vt, 25, basic ? 0x1368a30 : vt == 0x2c6cbb4 ? 0x136c0ba : 0x136c438);
            verifySlot(vt, 47, basic ? 0xcd8c8e : 0x136c1fc);
        }
        b.thumbTrap(base + publishPC, 60);
        b.thumbTrap(base + beginPC, 61);
        b.thumbTrap(base + visitPC, 62);
        b.thumbTrap(base + endPC, 63);
        if (compare) {
            b.thumbTrap(base + firstCall, 64);
            b.thumbTrap(base + firstBranch, 65);
            b.thumbTrap(base + advancePC, 66);
            b.thumbTrap(base + listBranch, 72);
            b.thumbTrap(base + 0x1b68dac, 73);
            b.thumbTrap(base + 0x1b68df8, 74);
            b.thumbTrap(base + 0x1b68dd6, 75);
        }
        if (!serial) worker = make_unique<Worker>();
        if (metrics) {
            trace.open("prerequisites.csv");
            check(trace.good(), "prerequisite log");
            trace
                << "phase,frame,ticket,elapsed_us,entries,targets,rebuild,shortcuts,positive,rejected,verified,dispatch_us,compute_us,lead_us\n";
        }
    }
    void trap(Bus& b, array<u32, 16>& r, u32 base, u32 n, bool main, bool available, u64 current) {
        u32 pc = r[15] - base - 2;
        bool own = main && running && r[13] == stack;
        const bool observing = main && compare && usable && expected != Verdict::Unknown;
        switch (n) {
        case 60:
            check(pc == publishPC, "wrong forecast gate");
            if (main && !retired) publish(b, base, r[4], current, available);
            r[0] = r[4];
            return;
        case 61:
            check(pc == beginPC, "wrong prerequisite start");
            r[6] = b.load<u32>(r[4] + 52);
            r[0] = b.load<u32>(r[4] + 56);
            r[15] += 2;
            if (main && !running && !retired) begin(b, base, r, current, available);
            return;
        case 62:
            check(pc == visitPC, "wrong quest cursor");
            if (own)
                visit(b, base, r);
            else
                r[5] = b.load<u32>(r[6]);
            return;
        case 63:
            check(pc == endPC, "wrong prerequisite end");
            if (own) finish();
            r[0] = b.load<u32>(r[13] + 80);
            return;
        case 64:
            check(compare && pc == firstCall && (r[1] & 1), "unknown predicate dispatch");
            if (observing && r[13] + 928 == stack && last == 0) {
                check(r[0] == expectedReq && r[4] == expectedObj && b.load<u32>(expectedObj + 288) == r[5],
                      "predicate order mismatch");
                last = 1;
            }
            r[14] = base + pc + 3;
            r[15] = r[1] - 1;
            return;
        case 65:
            check(compare && pc == firstBranch, "wrong predicate branch");
            if (observing && r[13] + 928 == stack && last == 1) {
                if (r[0] != u32(expected == Verdict::Pass))
                    throw runtime_error(
                        "prerequisite mismatch quest=" + to_string(b.load<u32>(expectedObj + 76)) +
                        " condition=" + hex32(b.load<u32>(expectedReq) - base));
                ++checkedFirst;
                last = 2;
            }
            if (r[0] != 1) r[15] = base + 0x1b41bea;
            return;
        case 72:
            check(compare && pc == listBranch, "wrong prerequisite list branch");
            if (observing && expected == Verdict::Fail && r[13] + 904 == stack) {
                check(last == 2 && !r[0], "unexpected prerequisite success");
                ++checkedList;
                last = 3;
            }
            if (r[0] != 1) r[15] = base + 0x1b69cd6;
            return;
        case 66:
            check(compare && pc == advancePC, "wrong quest advance");
            if (own && observing && expected == Verdict::Fail) {
                check(last == 3 && b.load<u32>(r[6]) == expectedObj && !b.load<u8>(stack + 108) &&
                          !b.load<u8>(stack + 116) && !b.load<u32>(expectedObj + 428),
                      "unexpected quest effect");
                ++compared;
            } else if (own && observing && expected != Verdict::Pass) {
                check(last == 4, "unexpected room/event path");
                ++compared;
            }
            if (own) expected = Verdict::Unknown;
            r[0] = b.load<u32>(r[4] + 56);
            return;
        case 73:
            check(compare && pc == 0x1b68dac, "wrong room test");
            if (own && observing && expected == Verdict::Outside) {
                check(r[0] == r[1], "room prediction mismatch");
                last = 4;
            }
            if (r[0] == r[1]) r[15] = base + advancePC;
            return;
        case 74:
            check(compare && pc == 0x1b68df8, "wrong event test");
            if (own && observing && expected == Verdict::NoEvent) last = 4;
            r[5] = b.load<u32>(r[6]);
            return;
        case 75:
            check(compare && pc == 0x1b68dd6, "wrong quest call");
            if (own && observing)
                check(expected == Verdict::Fail || expected == Verdict::Pass, "unexpected quest call");
            r[14] = base + pc + 5;
            r[15] = base + 0x1b69c00;
            return;
        default:
            throw runtime_error("unknown prerequisite service");
        }
    }
    void retire() {
        retired = true;
        if (pendingTicket) {
            ++discarded;
            pendingTicket = 0;
        }
        worker.reset();
    }
    void close(bool complete) {
        retire();
        printf("prerequisite_paths conditions=%llu rooms=%llu events=%llu\n", conditions, outside,
               emptyEvents);
        printf("prerequisite_guard guarded=%u inactive=%u event=%u room=%u target=%u\n", guarded, inactive,
               specialEvent, roomChanged, targetChanged);
        if (complete) check(!running, "unfinished prerequisite scan");
        printf(
            "prerequisites submitted=%llu issued=%llu used=%llu scans=%llu idle=%llu late=%llu busy=%llu stale=%llu discarded=%llu interrupted=%llu rebuilt=%llu evaluated=%llu skipped=%llu verified=%llu positive=%llu rejected=%llu publish_us=%llu solve_us=%llu scan_us=%llu pending=%u\n",
            submitted, issued, used, scans, idleFrames, late, busy, stale, discarded, interrupted, rebuilt,
            evaluated, skipped, verified, passed, other, captureNs / 1000, solveNs / 1000, elapsedNs / 1000,
            u32(running));
    }
};
