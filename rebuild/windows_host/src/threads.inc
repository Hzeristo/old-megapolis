// Context transfers happen at dispatch boundaries, never inside a JIT callback.
bool Machine::dispatchWorker(const PngBridge::Job& job) {
    if (!workerCore || workerCore->id || refresh.occupied() || prerequisites.occupied() ||
        spatial.occupied() || spriteRuns.occupied() || threadId == MAIN_THREAD ||
        threads.at(MAIN_THREAD).wait != Wait::Ready)
        return false;
    auto& t = threads.at(threadId);
    check(t.wait == Wait::Ready && !t.pendingSvc && !pendingSvc, "invalid dispatch state");
    Pending saved{cpu.Regs(), cpu.ExtRegs(), cpu.Cpsr(), cpu.Fpscr(), 0};
    if (job.input && opt.verifyPng) {
        saved.gpr[14] = PngBridge::GATES + 9;
        saved.gpr[15] = imageBase + 0x1fa0ff8;
    }
    workerCore->submit(bus, threadId, saved, job, costs.frameTag);
    t.wait = Wait::Running;
    yielding = true;
    return true;
}

bool Machine::collectWorker(bool block) {
    if (!workerCore || !workerCore->id) return false;
    const auto id = workerCore->id;
    if (!workerCore->collect(block)) return false;
    auto& t = threads.at(id);
    check(t.wait == Wait::Running && !t.pendingSvc, "invalid worker completion");
    const auto& job = workerCore->result;
    t.cpu = job.context;
    t.pendingSvc = workerCore->svc();
    if (opt.metrics) {
        costs.auxiliary << job.frame << ',' << 407 + (id - MAIN_THREAD) / 4096 << ',' << t.pendingSvc << ','
                        << job.ticks << ',' << job.jitNs << ',' << job.decodeUs << '\n';
        workerCore->sampler.drain(costs.hotspots, imageBase, "secondary");
    }
    if (job.png.input) {
        auto& c = png.active.at(id);
        png.hostUs += job.decodeUs;
        if (job.decoded && opt.verifyPng) {
            c.expectedOffset = job.offset;
        } else if (job.decoded) {
            ++png.native;
            ++textures.decoded;
            textures.decodeUs += job.decodeUs;
            png.active.erase(id);
        } else {
            ++png.fallback;
            c.expected.clear();
            t.cpu.gpr[14] = PngBridge::GATES + 9;
            t.cpu.gpr[15] = imageBase + 0x1fa0ff8;
            c.entry = chrono::steady_clock::now();
        }
    }
    t.wait = Wait::Ready;
    return true;
}

void Machine::save(GuestThread& t) {
    t.cpu = {cpu.Regs(), cpu.ExtRegs(), cpu.Cpsr(), cpu.Fpscr(), 0};
    t.nesting = move(suspended);
}
void Machine::switchTo(GuestThread& t) {
    cpu.ClearExclusiveState();
    monitor.ClearProcessor(0);
    cpu.Regs() = t.cpu.gpr;
    cpu.ExtRegs() = t.cpu.ext;
    cpu.SetCpsr(t.cpu.cpsr);
    cpu.SetFpscr(t.cpu.fpscr);
    suspended = move(t.nesting);
    pendingSvc = exchange(t.pendingSvc, 0);
    threadId = t.id;
    ++switches;
}
bool Machine::collectImages(bool block) {
    if (images.reads.empty() || (workerCore && workerCore->id)) return false;
    bool collected = false;
    for (auto it = images.reads.begin(); it != images.reads.end();) {
        auto& [id, item] = *it;
        if (!item.job->ready()) {
            if (!block) {
                ++it;
                continue;
            }
            const auto begin = chrono::steady_clock::now();
            item.job->wait();
            images.waitedUs +=
                chrono::duration_cast<chrono::microseconds>(chrono::steady_clock::now() - begin).count();
        }
        auto& t = threads.at(id);
        check(t.wait == Wait::Decode, "PNG reader resumed twice");
        images.finish(bus, item, png, textures, id, t.cpu.gpr, imageBase, opt.verifyPng);
        t.wait = Wait::Ready;
        it = images.reads.erase(it);
        collected = true;
        if (block) break;
    }
    return collected;
}

void Machine::schedule() {
    yielding = false;
    lastSlice = runs;
    if (threads.empty()) return;
    const auto wait = threads.at(threadId).wait;
    const bool handedOff = wait == Wait::Running || wait == Wait::Decode;
    save(threads.at(threadId));
    const auto limit = utcMicros() + 2000000;
    for (;;) {
        if (workerCore) collectWorker(false);
        if (!images.reads.empty()) collectImages(false);
        const auto now = utcMicros();
        bool timer = false;
        auto it = threads.upper_bound(threadId);
        for (size_t n = 0; n < threads.size(); ++n) {
            if (it == threads.end()) it = threads.begin();
            auto& t = (it++)->second;
            if (t.wake && (t.wait == Wait::Sleep || t.wait == Wait::Condition)) {
                timer = true;
                if (t.wake <= now) {
                    t.wake = 0;
                    t.cpu.gpr[0] = t.wait == Wait::Sleep ? 0u : 110u;
                    t.wait = t.mutex ? Wait::Lock : Wait::Ready;
                }
            }
            if (t.wait == Wait::Join) {
                auto& target = threads.at(t.waitOn);
                if (target.wait == Wait::Finished) {
                    if (t.joinResult) bus.store(t.joinResult, target.result);
                    target.reaped = true;
                    t.wait = Wait::Ready;
                }
            }
            if (t.wait == Wait::Lock && !mutexOwner.contains(t.mutex)) {
                mutexOwner[t.mutex] = t.id;
                bus.store(t.mutex, 1u);
                t.mutex = 0;
                t.wait = Wait::Ready;
            }
            if (t.wait == Wait::Ready) {
                if (t.id == threadId && !handedOff)
                    suspended = move(t.nesting);
                else
                    switchTo(t);
                return;
            }
        }
        if (collectWorker(true) || collectImages(true)) continue;
        if (!timer || now > limit) {
            for (auto& [id, t] : threads)
                printf("blocked thread=%08x wait=%d target=%08x mutex=%08x lr=%08x\n", id, int(t.wait),
                       t.waitOn, t.mutex, t.cpu.gpr[14]);
            throw runtime_error("no runnable guest threads");
        }
        Sleep(1);
    }
}

void Machine::threadExit(u32 value) {
    auto& t = threads.at(threadId);
    check(cpu.Regs()[13] == t.stackTop, "unbalanced worker SP");
    if (!t.exiting) {
        t.exiting = true;
        t.result = value;
    }
    for (auto& [key, p] : t.values) {
        if (!p || !tls.contains(key) || !tls.at(key).first) continue;
        check(++t.exitCalls <= 4 * tls.size(), "TLS destructor limit");
        printf("thread destructor tid=%u fn=%08x\n", tid(), tls.at(key).first);
        cpu.Regs()[0] = exchange(p, 0u);
        enter(tls.at(key).first);
        return;
    }
    t.wait = Wait::Finished;
    printf("worker exit %08x\n", threadId);
}

bool Machine::threadCall(const string& name) {
    auto& r = cpu.Regs();
    auto unlock = [&](u32 mutex) {
        check(mutexOwner.contains(mutex) && mutexOwner.at(mutex) == threadId, "unlock by non-owner");
        mutexOwner.erase(mutex);
        bus.store(mutex, 0u);
    };
    auto& self = threads.try_emplace(threadId).first->second;
    self.id = threadId;
    if (name == "pthread_mutex_init" || name == "pthread_cond_init") {
        check(!(r[0] & 3) && !r[1] && bus.locate(r[0], 4, RW), "pthread attributes or alignment");
        bus.store(r[0], 0u);
    } else if (name == "pthread_mutex_destroy" || name == "pthread_cond_destroy") {
        check(!mutexOwner.contains(r[0]), "destroy locked mutex");
        bus.store<u32>(r[0], 0xffff);
    } else if (name == "pthread_mutex_lock") {
        u32 addr = r[0];
        check(!(addr & 3) && bus.locate(addr, 4, RW), "bad mutex");
        if (mutexOwner.contains(addr)) {
            check(mutexOwner.at(addr) != threadId, "recursive lock");
            self.wait = Wait::Lock;
            self.mutex = addr;
            yielding = true;
        } else {
            if (u32 m = bus.load<u32>(addr)) throw runtime_error("non-normal mutex " + hex32(m));
            mutexOwner[addr] = threadId;
            bus.store(addr, 1u);
        }
    } else if (name == "pthread_mutex_unlock") {
        unlock(r[0]);
    } else if (name == "pthread_key_create") {
        check(!(r[0] & 3) && bus.locate(r[0], 4, RW), "bad key storage");
        check(!r[1] || bus.locate(r[1] & ~1u, 2, 1), "TLS destructor");
        u32 key = 0x80000000;
        while (tls.contains(key))
            ++key;
        check(key < 0x80000080, "TLS budget");
        tls[key] = {r[1], 0};
        bus.store(r[0], key);
    } else if (name == "pthread_key_delete") {
        check(tls.erase(r[0]) == 1, "unknown TLS key");
        for (auto& [id, t] : threads)
            t.values.erase(r[0]);
    } else if (name == "pthread_setspecific") {
        check(tls.contains(r[0]), "unknown TLS key");
        self.values[r[0]] = r[1];
    } else if (name == "pthread_getspecific") {
        check(tls.contains(r[0]), "unknown TLS key");
        r[0] = self.values[r[0]];
        return true;
    } else if (name == "pthread_create") {
        check(!r[1] && bus.locate(r[2] & ~1u, 2, 1) && bus.locate(r[0], 4, 2), "thread attributes or entry");
        u32 id = 0;
        for (const auto& [key, t] : threads) {
            if (key != threadId && t.wait == Wait::Finished && (t.detached || t.reaped)) {
                id = key;
                break;
            }
        }
        if (id) {
            auto oldStack = threads.at(id).stackTop;
            threads.at(id) = GuestThread{};
            threads.at(id).stackTop = oldStack;
            memset(bus.require(id, 4096, 2), 0, 4096);
            memset(bus.require(oldStack - 0x100000, 0x100000, 2), 0, 0x100000);
        } else {
            check(nextWorker < 96, "too many unreaped threads");
            id = MAIN_THREAD + 4096 * nextWorker;
            auto top = 0x71000000 + 0x200000 * nextWorker++;
            bus.map(id, RW, vector<u8>(4096));
            bus.map(top - 0x100000, RW, vector<u8>(0x100000));
            threads[id].stackTop = top;
        }
        auto& t = threads[id];
        t.id = id;
        t.cpu.cpsr = 0x10 | ((r[2] & 1) << 5);
        t.cpu.gpr[15] = r[2] & ~1u;
        t.cpu.gpr[13] = t.stackTop;
        t.cpu.gpr[14] = RET;
        t.cpu.gpr[0] = r[3];
        bus.store(r[0], id);
        printf("worker create %08x entry=%08x arg=%08x\n", id, r[2], r[3]);
        bus.slice = 350000;
        yielding = true;
    } else if (name == "pthread_getschedparam") {
        check(threads.contains(r[0]), "scheduler query for unknown thread");
        bus.store(r[1], 0u);
        bus.store(r[2], 0u);
    } else if (name == "pthread_setschedparam") {
        check(threads.contains(r[0]), "scheduler update for unknown thread");
        if (r[1] != 0 || bus.load<u32>(r[2]) != 0) {
            r[0] = 1;
            return true;
        }
    } else if (name == "pthread_detach") {
        threads.at(r[0]).detached = true;
    } else if (name == "pthread_join") {
        auto& target = threads.at(r[0]);
        check(!target.detached && !target.reaped && target.id != threadId, "invalid join");
        self.wait = Wait::Join;
        self.waitOn = r[0];
        self.joinResult = r[1];
        yielding = true;
    } else if (name == "pthread_cond_wait" || name == "pthread_cond_timedwait") {
        self.wait = Wait::Condition;
        self.waitOn = r[0];
        self.mutex = r[1];
        self.wake = 0;
        if (name == "pthread_cond_timedwait") {
            self.wake = Micros(bus.load<u32>(r[2])) * 1000000 + bus.load<u32>(r[2] + 4) / 1000;
            if (!self.wake) self.wake = 1;
        }
        unlock(self.mutex);
        yielding = true;
    } else if (name == "pthread_cond_signal" || name == "pthread_cond_broadcast") {
        for (auto& [id, t] : threads)
            if (t.wait == Wait::Condition && t.waitOn == r[0]) {
                t.wait = Wait::Lock;
                t.wake = 0;
                yielding = true;
                if (name == "pthread_cond_signal") break;
            }
    } else if (name == "usleep") {
        self.wait = Wait::Sleep;
        self.wake = utcMicros() + r[0];
        yielding = true;
    } else
        return false;
    r[0] = 0;
    return true;
}

void Machine::idle(chrono::steady_clock::time_point deadline) {
    // Each scheduling pass has its own budget. The wall deadline governs idle work.
    // An occluded swapchain can spend a full refresh interval in Present.
    // Do not starve the loader in that case. Break as soon as everyone waits.
    const auto workUntil =
        max(deadline, chrono::steady_clock::now() + chrono::microseconds(inScene ? 500 : 8000));
    while (chrono::steady_clock::now() < workUntil && threads.size() > 1) {
        schedule();
        if (threadId == MAIN_THREAD) {
            // A completed decode can unblock another loader before the next
            // frame. Don't sleep for a refresh interval after every image.
            if (workerCore && workerCore->id && chrono::steady_clock::now() < deadline && collectWorker(true))
                continue;
            break;
        }
        bus.ticks = 2000000000;
        drive(false, true);
        check(threadId == MAIN_THREAD && suspended.empty(), "did not return to foreground");
    }
    limiter.waitUntil(deadline);
}
