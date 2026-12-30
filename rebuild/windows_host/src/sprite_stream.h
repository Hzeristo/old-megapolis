#pragma once
#include "angle.h"

// Build the actual guest winding once. If an irregular range joins a
// batch, materialize its regular prefix before appending arbitrary indices.
struct SpriteIndices {
    static constexpr u32 capacity = 32768;
    vector<u16> pattern, mixed;
    u32 count{};
    bool regular() const { return mixed.empty(); }
    void clear() {
        count = 0;
        mixed.clear();
    }
    void append(u32 start, u32 n, IndexRange source) {
        if (regular() && source.quads && start == count / 6 * 4) {
            if (pattern.empty()) {
                pattern.resize(capacity / 4 * 6);
                memcpy(pattern.data(), source.bytes, 12);
                for (u32 i = 6; i < pattern.size(); ++i) pattern[i] = u16(pattern[i - 6] + 4);
            }
            if (memcmp(pattern.data(), source.bytes, 12) == 0) {
                count += n;
                return;
            }
        }
        if (regular() && count) mixed.assign(pattern.begin(), pattern.begin() + count);
        mixed.resize(size_t(count) + n);
        for (u32 i = 0; i < n; ++i) {
            u16 idx;
            memcpy(&idx, source.bytes + 2 * i, 2);
            mixed[count + i] = u16(start + idx);
        }
        count += n;
    }
};

// A streaming VAO uses fixed attribute pointers. Move the index range
// instead of changing every pointer per draw. Never overwrite storage
// still referenced by a queued draw: orphan the store only on wrap.
struct SpriteStream {
    GLuint vbo{}, fixed{}, dynamic{}, reference{}, bound{};
    bool streaming{}, uploaded{};
    u32 cursor{};
    const void* offset{};
    u64 writes{}, allocations{}, vertexBytes{}, regular{}, irregular{}, indexBytes{};
    void open(Angle& gl, bool stream, bool verify) {
        streaming = stream;
        GLES(glGenBuffers)(1, &vbo);
        GLES(glGenBuffers)(1, &fixed);
        GLES(glGenBuffers)(1, &dynamic);
        if (verify) GLES(glGenBuffers)(1, &reference);
        check(vbo && fixed && dynamic && (!verify || reference), "sprite buffers");
        GLES(glBindBuffer)(GL_ARRAY_BUFFER, vbo);
        GLES(glBindBuffer)(GL_ELEMENT_ARRAY_BUFFER, fixed);
        bound = fixed;
    }
    void upload(Angle& gl, const void* src, u32 count, u32 stride, SpriteIndices& indices) {
        const auto bytes = GLsizeiptr(count * stride);
        ++writes;
        vertexBytes += bytes;
        if (streaming) {
            if (!allocations || cursor + count > SpriteIndices::capacity) {
                GLES(glBufferData)
                (GL_ARRAY_BUFFER, SpriteIndices::capacity * stride, nullptr, GL_STREAM_DRAW);
                ++allocations;
                cursor = 0;
            }
            GLES(glBufferSubData)(GL_ARRAY_BUFFER, cursor * stride, bytes, src);
        } else {
            GLES(glBufferData)(GL_ARRAY_BUFFER, bytes, src, GL_STREAM_DRAW);
            ++allocations;
        }
        const GLuint buffer = indices.regular() ? fixed : dynamic;
        if (bound != buffer) GLES(glBindBuffer)(GL_ELEMENT_ARRAY_BUFFER, buffer);
        bound = buffer;
        if (indices.regular()) {
            if (!uploaded) {
                const auto length = GLsizeiptr(indices.pattern.size() * sizeof(u16));
                GLES(glBufferData)(GL_ELEMENT_ARRAY_BUFFER, length, indices.pattern.data(), GL_STATIC_DRAW);
                uploaded = true;
                indexBytes += length;
            }
            offset = reinterpret_cast<const void*>(uintptr_t(cursor / 4 * 6 * sizeof(u16)));
            ++regular;
        } else {
            for (auto& idx : indices.mixed) idx = u16(idx + cursor);
            const auto length = GLsizeiptr(indices.mixed.size() * sizeof(u16));
            GLES(glBufferData)(GL_ELEMENT_ARRAY_BUFFER, length, indices.mixed.data(), GL_STREAM_DRAW);
            indexBytes += length;
            offset = nullptr;
            ++irregular;
        }
        if (streaming) cursor = (cursor + count + 3) & ~3u;
    }
    void close(Angle& gl) {
        const GLuint buffers[] = {vbo, fixed, dynamic, reference};
        GLES(glDeleteBuffers)(4, buffers);
        printf("sprite buffers stream=%u writes=%llu allocations=%llu vertex_bytes=%llu regular=%llu "
               "irregular=%llu index_bytes=%llu cache=%llu patterns=%llu scans=%llu\n",
               streaming, writes, allocations, vertexBytes, regular, irregular, indexBytes,
               gl.indexStats.hits, gl.indexStats.regular, gl.indexStats.scans);
    }
};
