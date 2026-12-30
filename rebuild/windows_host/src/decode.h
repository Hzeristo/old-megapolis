#pragma once
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#ifdef __cplusplus
extern "C" {
#endif

bool guestBytesMatch(const uint8_t* bytes, size_t size, uint32_t expected);
// One complete raw DEFLATE stream. The destination must be scratch space.
bool decodeDeflateBlock(const uint8_t* source, uint32_t size, uint8_t* scratch, uint32_t capacity);

// Decode only the memory-backed, contiguous 4.07 PNG layout. The caller
// retains responsibility for guest addresses, row pointers and postprocessing.
bool decodePng(const uint8_t* bytes, size_t length, uint32_t width, uint32_t height, uint32_t stride,
               uint8_t* output, size_t* consumed);
#ifdef __cplusplus
}
#endif
