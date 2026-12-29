        /* PiPulse 2026-12-26. Reuse the verified full-resolution vector
         * for the very same P reference. Still measure the actual SATD on
         * half-size input for the VBV model, including odd-line shifts. */
        if (!hme && !bBidir && !i && listDist[0] == 1 && fenc->frameNum == fref0->frameNum + 1)
        {
            int code = fenc->ppCode(cuX, cuY, widthInCU);
            if (code)
            {
                *fencMV = MV(0, (code - 128) * 2);
                ALIGN_VAR_32(pixel, tmp[X265_LOWRES_CU_SIZE * X265_LOWRES_CU_SIZE]);
                intptr_t pitch = X265_LOWRES_CU_SIZE;
                pixel *pred = fref->lowresMC(pelOffset, *fencMV, tmp, pitch, false);
                fencCost = tld.me.bufSATD(pred, pitch);
                COPY2_IF_LT(bcost, fencCost, listused, 1);
                continue;
            }
        }
