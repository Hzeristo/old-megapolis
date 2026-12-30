#pragma once
#include "decode.h"
#include <algorithm>
#include <stdexcept>
#include <atomic>
#include <chrono>
#include <condition_variable>
#include <deque>
#include <memory>
#include <mutex>
#include <span>
#include <thread>
#include <vector>

// Value-only boundary. A worker owns its buffers. It has neither a Bus nor
// a pointer to a guest stream, a live texture, the VM, or a GL context.
namespace decoding {
enum class Kind { Png, Deflate, Lz4 };
using Lz4 = int (*)(const char*, char*, int, int);
struct Request {
    Kind kind{};
    uint32_t capacity{}, width{}, height{}, pitch{};
    Lz4 lz4{};
};
struct Job {
    Request request;
    std::vector<uint8_t> input, output;
    size_t used{};
    uint64_t micros{};
    bool success{};
    std::atomic_bool complete{false};

    Job(Request spec, std::span<const uint8_t> bytes)
        : request(spec), input(bytes.begin(), bytes.end()), output(spec.capacity) {}
    bool ready() const { return complete.load(std::memory_order_acquire); }
    void wait() const { complete.wait(false, std::memory_order_acquire); }
    void run() {
        const auto begin = std::chrono::steady_clock::now();
        switch (request.kind) {
        case Kind::Png:
            success = decodePng(input.data(), uint32_t(input.size()), request.width, request.height,
                                request.pitch, output.data(), &used);
            break;
        case Kind::Deflate:
            success =
                decodeDeflateBlock(input.data(), uint32_t(input.size()), output.data(), request.capacity);
            break;
        case Kind::Lz4:
            success = request.lz4 && request.lz4(reinterpret_cast<const char*>(input.data()),
                                                 reinterpret_cast<char*>(output.data()), int(input.size()),
                                                 int(output.size())) == int(output.size());
            break;
        }
        micros =
            std::chrono::duration_cast<std::chrono::microseconds>(std::chrono::steady_clock::now() - begin)
                .count();
        complete.store(true, std::memory_order_release);
        complete.notify_all();
    }
};
using Ticket = std::shared_ptr<Job>;
struct Executor {
    virtual ~Executor() = default;
    virtual Ticket submit(Request, std::span<const uint8_t>) = 0;
};

class Pool final : public Executor {
    std::mutex lock;
    std::condition_variable pending;
    std::deque<Ticket> queue;
    std::vector<std::thread> workers;
    bool stopping{};
    unsigned busy{};
    // Charge completed but unconsumed results too. Tickets may outlive the pool.
    std::shared_ptr<std::atomic_size_t> bytes = std::make_shared<std::atomic_size_t>(0);
    const size_t limit;
    void loop() {
        for (;;) {
            Ticket work;
            {
                std::unique_lock guard(lock);
                pending.wait(guard, [&] { return stopping || !queue.empty(); });
                if (queue.empty()) return;
                work = std::move(queue.front());
                queue.pop_front();
                peak = std::max(peak, ++busy);
            }
            work->run();
            std::lock_guard guard(lock);
            --busy;
            ++finished;
            failed += !work->success;
            elapsed += work->micros;
        }
    }

public:
    // Read after stop() on the owner.
    uint64_t accepted{}, refused{}, finished{}, failed{}, elapsed{};
    unsigned peak{};
    size_t highWater{};
    explicit Pool(unsigned count, size_t budget = 64u << 20) : limit(budget) {
        if (!count || count > 4) throw std::invalid_argument("decode worker count");
        try {
            for (unsigned i = 0; i < count; ++i) workers.emplace_back([this] { loop(); });
        } catch (...) {
            stop();
            throw;
        }
    }
    Ticket submit(Request spec, std::span<const uint8_t> input) override {
        std::unique_lock guard(lock);
        const auto charge = input.size() + spec.capacity;
        if (stopping || input.empty() || !spec.capacity || input.size() > limit || charge > limit ||
            bytes->load() > limit - charge || queue.size() >= 16 ||
            (spec.kind == Kind::Png &&
             (!spec.width || !spec.height ||
              (spec.pitch != uint64_t(spec.width) * 3 && spec.pitch != uint64_t(spec.width) * 4) ||
              uint64_t(spec.pitch) * spec.height != spec.capacity))) {
            ++refused;
            return {};
        }
        auto* raw = new Job(spec, input);
        highWater = std::max(highWater, bytes->fetch_add(charge) + charge);
        Ticket job(raw, [memory = bytes, charge](Job* value) {
            delete value;
            memory->fetch_sub(charge);
        });
        // A waiting PNG reader takes priority over speculative cache work.
        if (spec.kind == Kind::Png)
            queue.push_front(job);
        else
            queue.push_back(job);
        ++accepted;
        guard.unlock();
        pending.notify_one();
        return job;
    }
    void stop() {
        {
            std::lock_guard guard(lock);
            stopping = true;
        }
        pending.notify_all();
        for (auto& t : workers)
            if (t.joinable()) t.join();
    }
    ~Pool() override { stop(); }
};
} // namespace decoding
