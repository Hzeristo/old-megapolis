#pragma once
#include "sprites.h"

// Fast path at the client's image quad call, before surf_batching runs its
// texture-selection, vertex assembly and draw code. The previous ordinary
// GLES draw establishes the shader, matrices, index buffer and layout. A
// change outside this packet always goes through ARM first.
struct QuadBridge : GuestFields {
    static constexpr u32 call = 0x1f31336, resume = call + 4, submit = 0x1f36158;
    static constexpr u32 batchSize = 1052, matrixSize = 192, attrSize = 72;
    using Quad = array<u8, 80>;
    u32 batch{}, attributes{}, program{}, material{};
    u64 terrainDraws{};
    array<u8, matrixSize> matrices{};
    array<u8, attrSize> layout{};
    bool compare{};
    u64 attempted{}, eligible{}, checked{}, dispatched{}, drawChecks{}, same{}, hints{};
    array<u64, 8> declined{};
    struct Proof {
        u32 owner{}, sp{}, address{}, dest{}, previous{}, texture{}, indices{}, refs{}, handle{};
        bool flush{}, draw{}, bound{}, sentHint{};
        array<u8, batchSize> after{};
        Quad quad{};
    } test;

    void install(Bus& b, u32 base, bool verify) {
        struct Site {
            u32 start, size, crc;
        };
        static constexpr Site sites[] = {
            {0x01f3126c, 240, 0x86d40630}, {0x01f36158, 60, 0xab4efd00},  {0x01f25808, 312, 0x181dd545},
            {0x01f25940, 68, 0xc59aec40},  {0x01f278e8, 156, 0x8ad18a6d}, {0x01f24f88, 220, 0x2c2940ad},
            {0x01f27674, 272, 0x66191abb}, {0x01f28764, 324, 0x4506a9f4}, {0x01f288e2, 88, 0x6aee2261},
            {0x01f2893a, 258, 0x31474427}, {0x01f97228, 22, 0x99e2096e},  {0x01f27d68, 10, 0x9bedffb2},
            {0x01f28ee0, 920, 0x375852d6}};
        for (auto [p, n, crc] : sites)
            check(guestBytesMatch(b.require(base + p, n, RX), n, crc),
                  "unknown image submission at " + hex32(p));
        compare = verify;
        b.thumbTrap(base + call, 44);
        if (verify) b.thumbTrap(base + resume, 45);
    }
    void prime(Bus& b, u32 addr, bool terrain = false) {
        batch = 0;
        auto p = at(b, addr, 0, batchSize);
        if (!p || word(p + 1048) - word(p + 1044) != attrSize) return;
        material = word(p + 1028);
        if (word(p + 1024) != (terrain ? 0 : addr + 608) || bool(material) != terrain) return;
        auto desc = at(b, word(p + 1044), 0, attrSize);
        auto shader = at(b, word(p + 656), 376, 3);
        if (!desc || !shader || !shader[0] || !shader[1] || !shader[2]) return;
        for (u32 k = 0; k < 3; ++k)
            if (word(desc + 24 * k + 20) != 14) return;
        attributes = word(p + 1044);
        program = word(p + 656);
        memcpy(layout.data(), desc, attrSize);
        memcpy(matrices.data(), p + 408, matrixSize);
        batch = addr;
    }
    bool stable(Bus& b, const u8* p) const {
        if (word(p + 1024) != (material ? 0 : batch + 608) || word(p + 1028) != material ||
            word(p + 656) != program || p[1036] != 1 || p[1038] || word(p + 1044) != attributes ||
            word(p + 1048) != attributes + attrSize)
            return false;
        auto desc = at(b, attributes, 0, attrSize);
        auto shader = at(b, program, 376, 3);
        return desc && shader && shader[0] && shader[1] && shader[2] &&
               memcmp(desc, layout.data(), attrSize) == 0 && memcmp(p + 408, matrices.data(), matrixSize) == 0;
    }
    static void set(u8* p, u32 x) { memcpy(p, &x, sizeof x); }
    // Separate rounded multiplies and adds, in the client's operation order.
    static bool build(Quad& q, const u8* p, const u8* uv, const u8* xy) {
        const float sx = bit_cast<float>(word(p + 4)), sy = bit_cast<float>(word(p + 16));
        const float tx = bit_cast<float>(word(p + 24)), ty = bit_cast<float>(word(p + 28));
        for (u32 i = 0; i < 4; ++i) {
            const float x = bit_cast<float>(word(xy + i * 8)) * sx;
            const float y = bit_cast<float>(word(xy + i * 8 + 4)) * sy;
            const float ox = tx + x, oy = ty + y;
            if (!isfinite(ox) || !isfinite(oy)) return false;
            auto out = q.data() + 20 * i;
            set(out, bit_cast<u32>(ox));
            set(out + 4, bit_cast<u32>(oy));
            memcpy(out + 8, uv + 8 * i, 8);
            memcpy(out + 16, p + 248, 4);
        }
        return true;
    }
    static void commit(u8* p, u32 texture, u32 count, u32 bytes) {
        set(p + 148, count + 4);
        set(p + 172, count / 2 + 2);
        set(p + 224, texture);
        set(p + 404, bytes);
    }
    bool draw(Bus& b, u32 base, const array<u32, 16>& r, Angle& gl, TextureStats& ts, SpriteBatch& sprites,
              bool terrain = false) {
        auto stack = at(b, r[13], 0, 92);
        if (!stack || r[1] != r[13] + 28 || r[2] != r[13] + 60 || word(stack)) {
            ++attempted;
            ++declined[1];
            return false;
        }
        return submitQuad(b, base, r[0], r[3], stack + 28, stack + 60, r[13], gl, ts, sprites, terrain);
    }
    bool submitQuad(Bus& b, u32 base, u32 id, u32 flags, const u8* uv, const u8* xy, u32 sp, Angle& gl,
                    TextureStats& ts, SpriteBatch& sprites, bool terrain = false) {
        ++attempted;
        auto reject = [&](u32 i) {
            ++declined[i];
            return false;
        };
        if (!batch || ts.unit || !SpriteBatch::layout(gl) || bool(material) != terrain) return reject(0);
        if (terrain) {
            if (!sprites.ground || sprites.current != sprites.ground || sprites.commands || sprites.active)
                return reject(0);
        } else if (!sprites.commands || !sprites.original || sprites.current != sprites.original ||
                   sprites.blocked)
            return reject(0);
        auto image = at(b, id, 0, 44);
        if (!image || word(image + 16) != batch || (flags & 3) != word(image + 40)) return reject(1);
        auto handle = word(image + 8);
        auto tex = at(b, handle, 0, 28);
        if (!tex || !word(tex + 4) || word(tex + 4) >= INT32_MAX || !word(tex + 24)) return reject(2);
        auto p = b.locate(batch, batchSize, RW);
        auto vt = p ? at(b, word(p), 36, 60) : nullptr;
        if (!vt || word(vt) != base + 0x1f27675 || word(vt + 12) != base + 0x1f278e9 ||
            word(vt + 56) != base + 0x1f27d69 || !ts.bindings[0] || word(p + 224) != ts.bindings[0] ||
            p[257] != image[12] || p[228] || p[258] || p[284] || p[20])
            return reject(3);
        if (!p[400] || word(p + 156) || word(p + 164) || word(p + 340) || word(p + 376) ||
            word(p + 168) != batch + 176 || word(p + 176) != GL_TRIANGLES || word(p + 180) != 3 ||
            word(p + 188) || word(p + 184) != gl.ibo || word(p + 372) != gl.ibo ||
            word(p + 144) != gl.attribs[0].pointer || !stable(b, p))
            return reject(4);
        const auto previous = word(p + 224), texture = word(tex + 24), vertices = word(p + 148);
        const bool change = previous != texture;
        const auto count = change ? 0u : vertices;
        if (!vertices || vertices > 512 || vertices % 4 || count > 508 || word(p + 172) != vertices / 2)
            return reject(5);
        auto vb = b.locate(word(p + 144), size_t(max(vertices, count + 4)) * 20, 2);
        Quad quad;
        if (!vb || !build(quad, p, uv, xy)) return reject(6);
        auto bytes = word(p + 404);
        bool hint = false;
        const u32 n = change ? vertices / 2 * 3 : 0;
        if (change) {
            auto range = gl.indexRange(0, n, 2);
            if (!range.bytes || range.largest + 1 != vertices) return reject(7);
            bytes += vertices * 20;
            if (bytes > word(p + 108)) {
                hint = p[104] != 0;
                bytes = 0;
            }
            if (!compare) {
                // Consume the *previous* group before reusing its client array.
                if (terrain) {
                    // Same live client array and IBO as the preceding full GLES
                    // draw. Preserve the terrain shader, its extra units and uniforms.
                    GLES(glDrawElements)(GL_TRIANGLES, n, GL_UNSIGNED_SHORT, nullptr);
                    GLES(glBindTexture)(GL_TEXTURE_2D, texture);
                    ++terrainDraws;
                } else {
                    if (!sprites.append(b, gl, ts, GL_TRIANGLES, n, GL_UNSIGNED_SHORT, 0, range))
                        return reject(7);
                    ++dispatched;
                }
                ++gl.draws;
                if (hint) {
                    sprites.needsFlush = true;
                    ++sprites.hints;
                }
                ts.bindings[0] = texture;
            }
        } else
            ++same;
        ++eligible;
        if (hint) ++hints;
        if (compare) {
            check(!test.owner, "nested image call");
            test = {MAIN_THREAD,   sp,     batch, word(p + 144) + 20 * count, previous, texture, n,
                    word(tex + 4), handle, hint};
            memcpy(test.after.data(), p, batchSize);
            commit(test.after.data(), texture, count, bytes);
            test.quad = quad;
            return false;
        }
        commit(p, texture, count, bytes);
        memcpy(vb + count * 20, quad.data(), 80);
        return true;
    }
    void observe(const string& name, u32 a, u32 b, u32 c, u32 d, const TextureStats& ts) {
        if (!test.owner) return;
        if (name == "glDrawElements") {
            check(!test.draw && !test.bound && test.indices && a == GL_TRIANGLES && b == test.indices &&
                      c == GL_UNSIGNED_SHORT && !d && ts.bindings[0] == test.previous,
                  "unexpected quad draw");
            test.draw = true;
        } else if (name == "glFlush") {
            check(test.draw && test.flush && !test.sentHint && !test.bound, "unexpected quad flush");
            test.sentHint = true;
        } else if (name == "glBindTexture") {
            check(test.draw && !test.bound && test.sentHint == test.flush && a == GL_TEXTURE_2D &&
                      b == test.texture,
                  "unexpected quad texture");
            test.bound = true;
        } else
            throw runtime_error("unexpected quad state change " + name);
    }
    void verify(Bus& b, const array<u32, 16>& r, const TextureStats& ts) {
        if (!test.owner) return;
        auto p = b.require(test.address, batchSize, 4);
        check(r[13] == test.sp && test.draw == bool(test.indices) && test.bound == test.draw &&
                  test.sentHint == test.flush && ts.bindings[0] == test.texture &&
                  b.load<u32>(test.handle + 4) == test.refs,
              "quad state mismatch");
        if (memcmp(p, test.after.data(), batchSize)) {
            const auto delta = mismatch(test.after.begin(), test.after.end(), p);
            throw runtime_error("quad batch mismatch at " + to_string(delta.first - test.after.begin()));
        }
        check(!memcmp(b.require(test.dest, 80, 4), test.quad.data(), 80), "quad vertices differ");
        check(!memcmp(b.require(word(p + 1044), attrSize, 4), layout.data(), attrSize),
              "quad attributes differ");
        ++checked;
        drawChecks += test.draw;
        test.owner = 0;
    }
    void report() const {
        check(!test.owner && (compare ? checked == eligible : eligible == same + dispatched + terrainDraws),
              "incomplete quad handoff");
        printf("quads calls=%llu eligible=%llu same=%llu early=%llu terrain=%llu checked=%llu draws=%llu "
               "hints=%llu "
               "rejected=%llu,%llu,%llu,%llu,%llu,%llu,%llu,%llu\n",
               attempted, eligible, same, dispatched, terrainDraws, checked, drawChecks, hints, declined[0],
               declined[1], declined[2], declined[3], declined[4], declined[5], declined[6], declined[7]);
    }
};
