#pragma once
#include "angle.h"
#include "texture.h"
#include "sprite_stream.h"

// Only the measured ordinary SQ 2D pipeline (not water, masks, alpha-test,
// fonts or models). Preserve triangle order even when a texture repeats.
// State changes and every readback are hard batch boundaries.
struct SpriteBatch {
    static constexpr u32 slots = 8, limit = 8192;
    struct Vertex {
        u8 raw[20];
        float slot;
    };
    static_assert(sizeof(Vertex) == 24);
    static_assert(limit * sizeof(Vertex) <= numeric_limits<GLsizeiptr>::max());
    static_assert(limit * 6 * sizeof(u16) <= numeric_limits<GLsizeiptr>::max());
    struct Reference {
        u32 texture, count, offset;
        vector<u8> raw;
    };
    vector<Vertex> vertices;
    SpriteIndices indices;
    SpriteStream stream;
    struct Range {
        array<GLuint, slots> sheets;
        u32 units, end;
    };
    vector<Range> ranges;
    bool combineUploads{};
    u64 uploads{};
    vector<Reference> reference;
    array<u32, slots> names{}, deviceBindings{};
    u32 units{}, commands{}, original{}, ground{}, current{}, program{}, vao{};
    u32 fbo{}, surface{};
    GLint transform = -1, fromMatrix = -1, fromTexture = -1;
    bool compare{}, blocked{}, matrixDirty = true, needsFlush{}, active{};
    GLfloat matrix[16]{};
    u64 hints{}, flushes{};
    u64 grouped{}, submitted{}, verified{}, nonempty{}, lastGrouped{}, lastSubmitted{};
    ofstream stats;
    string vertexSource() const {
        return R"(attribute highp vec2 position;
attribute mediump vec2 uv;
attribute lowp vec4 tint;
attribute mediump float layer;
uniform highp mat4 projection;
varying mediump vec2 coord;
varying lowp vec4 shade;
varying mediump float choice;
void main() {
    gl_Position=projection*vec4(position,0.0,1.0);
    coord=uv; shade=tint; choice=layer;
})";
    }
    static string sampler(u32 i) { return "sheet" + to_string(i); }
    static string fragmentSource() {
        string s = "precision mediump float;\nvarying mediump vec2 coord;\nvarying lowp vec4 shade;\nvarying "
                   "mediump float choice;\n";
        for (u32 i = 0; i < slots; ++i)
            s += "uniform lowp sampler2D " + sampler(i) + ";\n";
        s += "void main(){\n";
        for (u32 i = 0; i < slots; ++i) {
            if (i + 1 < slots) s += "if(choice < " + to_string(i) + ".5) ";
            s += "gl_FragColor=shade*texture2D(" + sampler(i) + ",coord);\n";
            if (i + 1 < slots) s += "else ";
        }
        return s + "}\n";
    }
    static bool match(Angle& gl, GLuint id, bool& terrain) {
        GLint ok{};
        GLES(glGetProgramiv)(id, GL_LINK_STATUS, &ok);
        if (!ok) return false;
        GLuint shaders[3]{};
        GLsizei count{};
        GLES(glGetAttachedShaders)(id, 3, &count, shaders);
        if (count != 2) return false;
        bool vert = false, frag = false, layerVertex = false, layerFragment = false;
        // Match the loaded sources rather than hard-coding GL object names.
        for (GLsizei i = 0; i < count; ++i) {
            char source[2048]{};
            GLsizei n = 0;
            GLES(glGetShaderSource)(shaders[i], sizeof source, &n, source);
            auto text = reinterpret_cast<const u8*>(source);
            vert |= n == 290 && guestBytesMatch(text, n, 0x38715a32);
            frag |= n == 177 && guestBytesMatch(text, n, 0x1d73c5b7);
            layerVertex |= n == 902 && guestBytesMatch(text, n, 0x496c7cd6);
            layerFragment |= n == 1661 && guestBytesMatch(text, n, 0xc5bda2b1);
        }
        terrain = layerVertex && layerFragment;
        return ((vert && frag) || terrain) && GLES(glGetAttribLocation)(id, "vPosition") == 0 &&
               GLES(glGetAttribLocation)(id, "tPosition") == 1 &&
               GLES(glGetAttribLocation)(id, "vColor") == 2;
    }
    void linked(Angle& gl, GLuint id) {
        if (!program) return;
        if (id == original) original = 0;
        if (id == ground) ground = 0;
        bool terrain = false;
        if (!match(gl, id, terrain)) return;
        if (terrain) {
            ground = id; // never substitute the sprite program for the original terrain material
            return;
        }
        fromMatrix = GLES(glGetUniformLocation)(id, "vpMatrix");
        fromTexture = GLES(glGetUniformLocation)(id, "tex0");
        if (fromMatrix >= 0 && fromTexture >= 0) {
            original = id;
            blocked = false;
            matrixDirty = true;
            printf("sprite source matched program=%u\n", id);
        }
    }
    void open(Angle& gl, bool verify, bool metrics, bool streaming = true, bool combine = true) {
        combineUploads = combine;
        compare = verify;
        if (metrics) {
            stats.open("batches.csv");
            check(stats.good(), "batch log");
            stats << "frame,original,grouped,batches,submitted,upstream,gles,terrain\n";
        }
        GLint maxUnits{};
        GLES(glGetIntegerv)(GL_MAX_TEXTURE_IMAGE_UNITS, &maxUnits);
        if (!gl.genArrays || !gl.bindArray || !gl.deleteArrays || maxUnits < int(slots)) {
            puts("sprite batch unavailable; using original submission");
            return;
        }
        auto link = GLES(glCreateProgram)();
        auto add = [&](GLenum type, const string& code) {
            GLuint shader = GLES(glCreateShader)(type);
            auto p = code.c_str();
            GLES(glShaderSource)(shader, 1, &p, nullptr);
            GLES(glCompileShader)(shader);
            GLint compiled = 0;
            GLES(glGetShaderiv)(shader, GL_COMPILE_STATUS, &compiled);
            if (compiled)
                GLES(glAttachShader)(link, shader);
            else {
                char error[512]{};
                GLES(glGetShaderInfoLog)(shader, sizeof error, nullptr, error);
                fprintf(stderr, "batch shader compile: %s\n", error);
            }
            GLES(glDeleteShader)(shader);
            return compiled != 0;
        };
        if (add(GL_VERTEX_SHADER, vertexSource()) && add(GL_FRAGMENT_SHADER, fragmentSource())) {
            const char* attributes[] = {"position", "uv", "tint", "layer"};
            for (u32 i = 0; i < 4; i++)
                GLES(glBindAttribLocation)(link, i, attributes[i]);
            GLES(glLinkProgram)(link);
            GLint status{};
            GLES(glGetProgramiv)(link, GL_LINK_STATUS, &status);
            if (status) program = link;
        }
        if (!program) {
            GLES(glDeleteProgram)(link);
            puts("sprite batch shader unavailable; using original submission");
            return;
        }
        transform = GLES(glGetUniformLocation)(program, "projection");
        check(transform >= 0, "sprite projection");
        GLES(glUseProgram)(program);
        for (u32 i = 0; i < slots; ++i) {
            auto loc = GLES(glGetUniformLocation)(program, sampler(i).c_str());
            check(loc >= 0, "sprite sampler");
            GLES(glUniform1i)(loc, i);
        }
        GLES(glUseProgram)(0);
        gl.genArrays(1, &vao);
        check(vao != 0, "sprite VAO");
        gl.bindArray(vao);
        stream.open(gl, streaming, compare);
        vertices.reserve(limit);
        pointers(gl, sizeof(Vertex), true);
        gl.bindArray(0);
        GLES(glBindBuffer)(GL_ARRAY_BUFFER, 0);
        if (compare) openTarget(gl);
    }
    static bool layout(const Angle& gl) {
        if (gl.vbo || !gl.ibo) return false;
        const auto base = gl.attribs[0].pointer;
        if (!base || base > 0xffffffe0) return false;
        for (u32 i = 0; i < gl.attribs.size(); i++) {
            auto& a = gl.attribs[i];
            if (a.enabled != (i < 3)) return false;
            if (i >= 3) continue;
            if (a.vbo || a.stride != 20 || a.pointer != base + i * 8 || a.size != (i == 2 ? 4u : 2u) ||
                a.type != u32(i == 2 ? GL_UNSIGNED_BYTE : GL_FLOAT) || a.norm != (i == 2 ? 1u : 0u))
                return false;
        }
        return true;
    }
    void sendFlush(Angle& gl) {
        if (needsFlush) {
            GLES(glFlush)();
            ++flushes;
            needsFlush = false;
        }
    }
    bool state(Angle& gl, TextureStats& ts, const string& name, u32 a, u32 b, u32 caller, bool frame) {
        if (!program) return false;
        // This one flush is the old mobile vertex-byte threshold. All
        // client arrays are consumed or copied before the guest resumes.
        // Retire the hints together before presenting the single context.
        if (frame && caller == 0x1f27775 && name == "glFlush") {
            needsFlush = true;
            ++hints;
            return true;
        }
        if (name == "glBindTexture" && a == GL_TEXTURE_2D && !ts.unit) {
            if (!commands) return false;
            ts.bindings[0] = b;
            return true;
        }
        if (name == "glDrawElements") return false;
        flush(gl, ts);
        if (name == "glReadPixels" || name == "glFlush" || name == "glCopyTexSubImage2D") sendFlush(gl);
        if (name == "glUseProgram") current = a;
        if (name == "glDeleteProgram" && a == original) original = 0;
        if (name == "glDeleteProgram" && a == ground) ground = 0;
        if (name == "glUniform1i" && current == original && GLint(a) == fromTexture) blocked = b != 0;
        if (name == "glUniformMatrix4fv" && current == original) matrixDirty = true;
        return false;
    }
    bool append(Bus& bus, Angle& gl, TextureStats& ts, u32 mode, u32 n, u32 type, u32 offset,
                IndexRange source) {
        const u32 largest = source.largest;
        if (!original || current != original || blocked || ts.unit || !ts.bindings[0] || mode != GL_TRIANGLES ||
            type != GL_UNSIGNED_SHORT || n % 3 || offset % 2 || largest >= limit || n > limit * 6 ||
            !layout(gl))
            return false;
        auto texture = ts.bindings[0];
        auto slot = u32(find(names.begin(), names.begin() + units, texture) - names.begin());
        const auto count = largest + 1;
        if (vertices.size() + count > limit || indices.count + n > limit * 6 ||
            (slot == slots && !combineUploads)) {
            flush(gl, ts, true);
            slot = 0;
        } else if (slot == slots) {
            // A slot rollover ends a draw but need not end the vertex upload.
            ranges.push_back({names, units, indices.count});
            slot = units = 0;
        }
        if (slot == units) names[units++] = texture;
        // Client pointers are scratch storage. The very next guest draw can
        // already have overwritten it, even when no new pointer was specified.
        auto input = bus.require(gl.attribs[0].pointer, size_t(count) * 20, 4);
        auto start = vertices.size();
        vertices.resize(start + count);
        for (u32 i = 0; i < count; i++) {
            auto& vertex = vertices[start + i];
            memcpy(vertex.raw, input + i * 20, 20);
            vertex.slot = float(slot);
        }
        indices.append(u32(start), n, source);
        if (checking()) reference.push_back({texture, n, offset, vector<u8>(input, input + 20 * count)});
        ++commands;
        return true;
    }
    static void pointers(Angle& gl, u32 stride, bool multi) {
        for (u32 i = 0; i < 3; i++)
            GLES(glEnableVertexAttribArray)(i);
        if (multi)
            GLES(glEnableVertexAttribArray)(3);
        else
            GLES(glDisableVertexAttribArray)(3);
        auto offset = [](uintptr_t n) { return reinterpret_cast<const void*>(n); };
        GLES(glVertexAttribPointer)(0, 2, GL_FLOAT, GL_FALSE, stride, nullptr);
        GLES(glVertexAttribPointer)(1, 2, GL_FLOAT, GL_FALSE, stride, offset(8));
        GLES(glVertexAttribPointer)(2, 4, GL_UNSIGNED_BYTE, GL_TRUE, stride, offset(16));
        if (multi) GLES(glVertexAttribPointer)(3, 1, GL_FLOAT, GL_FALSE, stride, offset(20));
    }
    void drawRanges(Angle& gl) {
        u32 first = 0;
        for (const auto& range : ranges) {
            for (u32 i = 0; i < range.units; ++i) {
                const auto name = range.sheets[i];
                if (name == deviceBindings[i]) continue;
                GLES(glActiveTexture)(GL_TEXTURE0 + i);
                GLES(glBindTexture)(GL_TEXTURE_2D, name);
                deviceBindings[i] = name;
            }
            const auto pos = reinterpret_cast<uintptr_t>(stream.offset) + first * sizeof(u16);
            GLES(glDrawElements)
            (GL_TRIANGLES, GLsizei(range.end - first), GL_UNSIGNED_SHORT, reinterpret_cast<const void*>(pos));
            first = range.end;
        }
    }
    void flush(Angle& gl, TextureStats& ts, bool more = false) {
        if (!commands) return;
        check(!ts.unit && current == original && gl.ibo && !gl.vbo, "sprite state changed before flush");
        // Texture-slot rollover does not require returning to the guest
        // program or rebinding the previous VAO. Only do that at a barrier.
        if (!active) {
            copy_n(ts.bindings.begin(), slots, deviceBindings.begin());
            deviceBindings[0] = UINT32_MAX; // a bind to unit zero may have been deferred
            gl.bindArray(vao);
            GLES(glBindBuffer)(GL_ARRAY_BUFFER, stream.vbo);
            if (matrixDirty) GLES(glGetUniformfv)(original, fromMatrix, matrix);
        }
        if (checking()) {
            GLES(glActiveTexture)(GL_TEXTURE0);
            GLES(glUseProgram)(original);
            GLES(glBindBuffer)(GL_ARRAY_BUFFER, stream.reference);
            beginCompare(gl);
            deviceBindings[0] = UINT32_MAX;
            GLES(glBindBuffer)(GL_ARRAY_BUFFER, stream.vbo);
            stream.bound = 0;
        }
        stream.upload(gl, vertices.data(), u32(vertices.size()), sizeof(Vertex), indices);
        if (checking()) pointers(gl, sizeof(Vertex), true);
        if (!active || checking()) GLES(glUseProgram)(program);
        if (matrixDirty) GLES(glUniformMatrix4fv)(transform, 1, GL_FALSE, matrix);
        matrixDirty = false;
        ranges.push_back({names, units, indices.count});
        if (compare) endCompare(gl);
        drawRanges(gl);
        active = more;
        if (!more) {
            for (u32 i = slots; i-- > 0;) {
                if (deviceBindings[i] == ts.bindings[i]) continue;
                GLES(glActiveTexture)(GL_TEXTURE0 + i);
                GLES(glBindTexture)(GL_TEXTURE_2D, ts.bindings[i]);
            }
            GLES(glActiveTexture)(GL_TEXTURE0);
            gl.bindArray(0);
            GLES(glBindBuffer)(GL_ARRAY_BUFFER, 0);
            GLES(glUseProgram)(current);
        }
        grouped += commands;
        submitted += ranges.size();
        ++uploads;
        ranges.clear();
        commands = units = 0;
        vertices.clear();
        indices.clear();
        reference.clear();
    }
    void finishFrame(Angle& gl, TextureStats& ts, u64 frame, u64 originalDraws, u64 early = 0,
                     u64 terrain = 0) {
        flush(gl, ts);
        sendFlush(gl);
        if (stats.is_open()) {
            const auto count = grouped - lastGrouped, batches = submitted - lastSubmitted;
            check(early <= count && count + terrain <= originalDraws && batches <= count,
                  "sprite accounting");
            stats << frame << ',' << originalDraws << ',' << count << ',' << batches << ','
                  << originalDraws - count + batches << ',' << early << ',' << originalDraws - early - terrain
                  << ',' << terrain << '\n';
            if (frame % 60 == 0) stats.flush();
            lastGrouped = grouped;
            lastSubmitted = submitted;
        }
    }
    void close(Angle& gl, TextureStats& ts) {
        flush(gl, ts);
        sendFlush(gl);
        if (fbo) GLES(glDeleteFramebuffers)(1, &fbo);
        if (surface) GLES(glDeleteTextures)(1, &surface);
        if (vao) gl.deleteArrays(1, &vao);
        stream.close(gl);
        if (program) GLES(glDeleteProgram)(program);
        printf("draw batch grouped=%llu submitted=%llu verified=%llu nonempty=%llu hints=%llu flushes=%llu\n",
               grouped, submitted, verified, nonempty, hints, flushes);
    }

    // Comparison mode renders the original sequence (original program,
    // independent client bytes and original index buffer) and the combined
    // draw into the same scratch target, before touching the actual frame.
    static constexpr int W = 512, H = 288;
    GLint previousFbo{}, viewport[4]{};
    GLfloat clear[4]{};
    GLboolean mask[4]{}, scissor{};
    vector<u8> expected, actual;
    bool checking() const { return compare && (uploads < 8 || uploads % 257 == 0); }
    void openTarget(Angle& gl) {
        GLES(glGenTextures)(1, &surface);
        GLES(glBindTexture)(GL_TEXTURE_2D, surface);
        GLES(glTexParameteri)(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_NEAREST);
        GLES(glTexImage2D)(GL_TEXTURE_2D, 0, GL_RGBA, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
        GLES(glBindTexture)(GL_TEXTURE_2D, 0);
        GLES(glGenFramebuffers)(1, &fbo);
        GLES(glBindFramebuffer)(GL_FRAMEBUFFER, fbo);
        GLES(glFramebufferTexture2D)(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, surface, 0);
        check(GLES(glCheckFramebufferStatus)(GL_FRAMEBUFFER) == GL_FRAMEBUFFER_COMPLETE,
              "sprite comparison target");
        GLES(glBindFramebuffer)(GL_FRAMEBUFFER, 0);
        expected.resize(W * H * 4);
        actual.resize(expected.size());
    }
    void beginCompare(Angle& gl) {
        if (!checking()) return;
        GLES(glGetIntegerv)(GL_FRAMEBUFFER_BINDING, &previousFbo);
        GLES(glGetIntegerv)(GL_VIEWPORT, viewport);
        GLES(glGetFloatv)(GL_COLOR_CLEAR_VALUE, clear);
        GLES(glGetBooleanv)(GL_COLOR_WRITEMASK, mask);
        scissor = GLES(glIsEnabled)(GL_SCISSOR_TEST);
        if (scissor) GLES(glDisable)(GL_SCISSOR_TEST);
        GLES(glColorMask)(GL_TRUE, GL_TRUE, GL_TRUE, GL_TRUE);
        GLES(glBindFramebuffer)(GL_FRAMEBUFFER, fbo);
        GLES(glViewport)(0, 0, W, H);
        GLES(glClearColor)(0, 0, 0, 0);
        GLES(glClear)(GL_COLOR_BUFFER_BIT);
        GLES(glBindBuffer)(GL_ELEMENT_ARRAY_BUFFER, gl.ibo);
        pointers(gl, 20, false);
        for (auto& item : reference) {
            GLES(glBindTexture)(GL_TEXTURE_2D, item.texture);
            GLES(glBufferData)(GL_ARRAY_BUFFER, GLsizeiptr(item.raw.size()), item.raw.data(), GL_STREAM_DRAW);
            GLES(glDrawElements)
            (GL_TRIANGLES, item.count, GL_UNSIGNED_SHORT,
             reinterpret_cast<const void*>(uintptr_t(item.offset)));
        }
        GLES(glReadPixels)(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, expected.data());
        GLES(glClear)(GL_COLOR_BUFFER_BIT);
    }
    void endCompare(Angle& gl) {
        if (!checking()) return;
        drawRanges(gl);
        GLES(glReadPixels)(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, actual.data());
        GLES(glBindFramebuffer)(GL_FRAMEBUFFER, previousFbo);
        GLES(glViewport)(viewport[0], viewport[1], viewport[2], viewport[3]);
        GLES(glClearColor)(clear[0], clear[1], clear[2], clear[3]);
        GLES(glColorMask)(mask[0], mask[1], mask[2], mask[3]);
        if (scissor) GLES(glEnable)(GL_SCISSOR_TEST);
        check(!GLES(glGetError)(), "sprite comparison GL error");
        if (expected != actual) {
            u32 changed = 0, maxDelta = 0;
            for (size_t i = 0; i < actual.size(); ++i) {
                changed += actual[i] != expected[i];
                maxDelta = max(maxDelta, u32(abs(int(actual[i]) - expected[i])));
            }
            throw runtime_error("different sprite output at batch " + to_string(submitted) + ", channels " +
                                to_string(changed) + ", max change " + to_string(maxDelta));
        }
        ++verified;
        if (any_of(actual.begin(), actual.end(), [](u8 c) { return c != 0; })) ++nonempty;
    }
};
