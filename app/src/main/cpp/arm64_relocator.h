#pragma once
#include <array>
#include <cstdint>
#include <cstddef>

namespace guest::arm64 {
inline std::int64_t signed_bits(std::uint32_t value, unsigned bits) {
    const auto sign = std::uint64_t{1} << (bits - 1);
    return static_cast<std::int64_t>((std::uint64_t{value} ^ sign) - sign);
}
inline bool branch(std::uintptr_t from, std::uintptr_t to, std::uint32_t& word) {
    if((from|to)&3) return false;
    const bool forward=to>=from;
    const auto distance=forward?to-from:from-to;
    if(forward?distance>=0x8000000ULL:distance>0x8000000ULL) return false;
    auto words=static_cast<std::uint32_t>(distance/4);
    if(!forward) words=0U-words;
    word = 0x14000000U | (words & 0x03ffffffU);
    return true;
}
struct Relocated {
    std::array<std::uint32_t, 12> words{};
    std::size_t count{};
    const char* error{};
    explicit operator bool() const { return error == nullptr; }
};
// One instruction only. A direct branch back preserves every guest register.
// Calls, BTI/PAC entry points and unhandled encodings fail before a code write.
inline Relocated relocate(std::uint32_t word, std::uintptr_t pc, std::uintptr_t output) {
    Relocated result;
    auto emit = [&](std::uint32_t v) { result.words[result.count++] = v; };
    auto jump = [&](std::uintptr_t target) {
        std::uint32_t instruction;
        if (!branch(output + result.count * 4, target, instruction)) {
            result.error = "Relocated branch is out of range"; return;
        }
        emit(instruction);
    };
    auto absolute = [&](unsigned reg, std::uintptr_t value) {
        emit(0xd2800000U | ((value & 0xffffU) << 5) | reg);
        for (unsigned i = 1; i < 4; ++i)
            emit(0xf2800000U | (i << 21) | (((value >> (i * 16)) & 0xffffU) << 5) | reg);
    };
    const auto rd = word & 31;
    if ((word & 0x9f000000U) == 0x10000000U || (word & 0x9f000000U) == 0x90000000U) {
        if (rd == 31) { result.error = "Reserved ADR destination"; return result; }
        auto immediate = signed_bits(((word >> 5) & 0x7ffffU) * 4 + ((word >> 29) & 3), 21);
        const auto value = (word & 0x80000000U) ? (pc & ~std::uintptr_t{4095}) + immediate * 4096 : pc + immediate;
        absolute(rd, value);
    } else if ((word & 0xfc000000U) == 0x14000000U) {
        auto target = pc + signed_bits(word & 0x03ffffffU, 26) * 4;
        if (target == pc) result.error = "Self-branch entry is unsupported";
        else jump(target);
        return result;
    } else if ((word & 0xfc000000U) == 0x94000000U || (word & 0xfffffc1fU) == 0xd63f0000U) {
        result.error = "Call instruction at entry is unsupported"; return result;
    } else if ((word & 0xff000010U) == 0x54000000U ||
               (word & 0x7e000000U) == 0x34000000U || (word & 0x7e000000U) == 0x36000000U) {
        bool test_bit = (word & 0x7e000000U) == 0x36000000U;
        unsigned bits = test_bit ? 14 : 19;
        auto mask = ((1U << bits) - 1) << 5;
        auto target = pc + signed_bits((word & mask) >> 5, bits) * 4;
        if (target == pc) { result.error = "Self-branch entry is unsupported"; return result; }
        emit((word & ~mask) | (2U << 5));
        jump(pc + 4);
        if (!result.error) jump(target);
        return result;
    } else if ((word & 0x3b000000U) == 0x18000000U) {
        const unsigned opc = word >> 30;
        if ((word & 0x04000000U) || opc == 3 || rd == 31) {
            result.error = "SIMD/prefetch/discard literal entry is unsupported"; return result;
        }
        auto source = pc + signed_bits((word >> 5) & 0x7ffffU, 19) * 4;
        absolute(rd, source);
        const std::uint32_t op[] = {0xb9400000U, 0xf9400000U, 0xb9800000U};
        emit(op[opc] | (rd << 5) | rd);
    } else {
        const unsigned group = (word >> 25) & 15;
        const bool data = group == 4 || group == 5 || group == 6 || group == 7 ||
                          group == 8 || group == 9 || group == 12 || group == 13 || group == 14 || group == 15;
        const bool terminal = (word & 0xfffffc1fU) == 0xd61f0000U || (word & 0xfffffc1fU) == 0xd65f0000U;
        if (!data && !terminal && word != 0xd503201fU) {
            result.error = "Unsupported system, authenticated, BTI or reserved entry instruction"; return result;
        }
        emit(word);
        if (terminal) return result;
    }
    jump(pc + 4);
    return result;
}
} // namespace guest::arm64
