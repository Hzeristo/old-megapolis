// One entry from the dispatcher owns the bridge. Object traversal supplies
// plain packets and does not depend on ANGLE, a JIT or a window.
void Machine::spriteTrap(u32 n) {
    auto& r = cpu.Regs();
    const bool main = threadId == MAIN_THREAD;
    const bool allowed =
        main && stage == "nativeGLRender" && !(workerCore && workerCore->id) && !(cpu.Fpscr() & 0x01c00000);
    auto accept = [&](const SpriteRuns::Packet& packet) {
        return quads.submitQuad(bus, imageBase, packet.image, 0, packet.texcoords(), packet.coords(), 0, gl,
                                textures, sprites, !packet.road);
    };
    check(cpu.Cpsr() & 32, "sprite trap outside Thumb");
    if (n == 82 || n == 84) {
        check(n != 84 || spriteRuns.compare, "road observation in native mode");
        spriteRuns.walk(bus, imageBase, r, allowed, n == 84, accept);
        return;
    }
    if (n == 83 || n == 85) {
        spriteRuns.finish(bus, imageBase, r, n == 85);
        return;
    }
    if (n == 45) {
        check(opt.verifySprites && r[15] == imageBase + QuadBridge::resume + 2, "unexpected quad return");
        if (main) quads.verify(bus, r, textures);
        r[0] = bus.load<u32>(imageBase + 0x1f31358);
        return;
    }
    check(n == 44 && r[15] == imageBase + QuadBridge::call + 2, "unexpected quad call");
    if (main && spriteRuns.occupied()) spriteRuns.observe(bus, imageBase, r);
    const bool ground = spriteRuns.occupied() && !spriteRuns.pending.road;
    if (allowed && quads.draw(bus, imageBase, r, gl, textures, sprites, ground)) {
        if (spriteRuns.enabled) {
            SpriteRuns::Registers outer{};
            if (RoadSprites::caller(bus, imageBase, r, outer))
                spriteRuns.walk(bus, imageBase, outer, true, true, accept);
        }
        r[15] = imageBase + QuadBridge::resume;
    } else {
        r[14] = imageBase + QuadBridge::resume + 1;
        r[15] = imageBase + QuadBridge::submit;
    }
}
