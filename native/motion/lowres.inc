    /* PiPulse 2026-12-26. Hint storage lives through this synchronous encode.
     * One entry for a 32x32 CTU, four 8x8 motion-estimation units at half
     * resolution. Reference frames never read from this table. */
    const uint16_t *ppVectors;
    inline int ppCode(int x, int y, int widthInCU) const
    {
        return ppVectors ? ppVectors[(y >> 1) * ((widthInCU + 1) >> 1) + (x >> 1)] & 255 : 0;
    }
