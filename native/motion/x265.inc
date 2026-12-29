    /* PiPulse 2026-12-26. Private encoder, single P reference, no frame
     * reordering. One entry per 32x32 CTU. Four independently verified
     * 16x16 V3D votes must agree. Retain x265's own merge/AMVP predictors,
     * compensation, residual coding, reference reconstruction and CABAC.
     * Return to normal analysis for all other blocks or configurations. */
    if (frame.m_userData && m_slice->isInterP() && m_slice->m_numRefIdx[0] == 1 &&
        m_slice->m_refFrameList[0][0]->m_poc + 1 == frame.m_poc &&
        !m_bFrameParallel && m_param->maxSlices == 1 && !m_param->bIntraRefresh &&
        !m_param->bEnableWeightedPred && !m_param->bEnableTemporalMvp &&
        m_param->rdLevel == 1 && !m_param->bLossless && m_csp == X265_CSP_I420 &&
        m_param->minCUSize == 32 && m_param->maxCUSize == 32 && cuGeom.log2CUSize == 5 &&
        (m_param->maxTUSize == 32 || m_param->maxTUSize == 16) && !m_param->bEnableTransformSkip &&
        m_param->maxNumMergeCand == 1 && !m_param->bEnableLoopFilter && !m_param->bEnableSAO)
    {
        uint16_t& entry = ((uint16_t*)frame.m_userData)[ctu.m_cuAddr];
        int code = entry & 255;
        int dy = code - 128;
        int top = (int)ctu.m_cuPelY + dy;
        if (code && top >= 0 && top + 32 <= m_param->sourceHeight)
        {
            ModeDepth& md = m_modeDepth[0];
            Mode& mode = md.pred[PRED_2Nx2N];
            mode.initCosts();
            CUData& cu = mode.cu;
            cu.initSubCU(ctu, cuGeom, qp);
            cu.setPartSizeSubParts(SIZE_2Nx2N);
            cu.setPredModeSubParts(MODE_INTER);
            const MV move(0, dy * 4);
            MVField candidates[MRG_MAX_NUM_CANDS][2];
            uint8_t dirs[MRG_MAX_NUM_CANDS];
            uint32_t count = cu.getInterMergeCandidates(0, 0, candidates, dirs);
            bool merge = count && dirs[0] == 1 && candidates[0][0].refIdx == 0 &&
                         candidates[0][0].mv == move;
            cu.m_mergeFlag[0] = merge;
            cu.m_mvpIdx[0][0] = 0;
            if (!merge)
            {
                MV mvc[16];
                cu.getNeighbourMV(0, 0, mode.interNeighbours);
#if (ENABLE_MULTIVIEW || ENABLE_SCC_EXT)
                cu.getPMV(mode.interNeighbours, 0, 0, mode.amvpCand[0][0], mvc, 0, 0);
#else
                cu.getPMV(mode.interNeighbours, 0, 0, mode.amvpCand[0][0], mvc);
#endif
                const MV* amvp = mode.amvpCand[0][0];
                int ix = amvp[1] == move && amvp[0] != move;
                cu.m_mvpIdx[0][0] = (uint8_t)ix;
                cu.m_mvd[0][0] = move - amvp[ix];
            }
            cu.setPUInterDir(1, 0, 0);
            cu.setPUMv(0, move, 0, 0);
            cu.setPURefIdx(0, 0, 0, 0);
            cu.setPUMv(1, MV(0, 0), 0, 0);
            cu.setPURefIdx(1, REF_NOT_VALID, 0, 0);
            PredictionUnit pu(cu, cuGeom, 0);
            motionCompensation(cu, pu, mode.predYuv, true, true);
            // An odd-line scroll can have an exact luma predictor but
            // need chroma corrections. Bound each plane against the actual
            // reconstructed prediction. Reuse x265's quantizer and inverse
            // transform only where the error warrants a residual.
            const int split = m_param->maxTUSize == 16;
            cu.clearCbf();
            cu.setTUDepthSubParts((uint8_t)split, 0, 0);
            bool reuse = true;
            for (int p = 0; p < 3; p++)
            {
                const int log2N = (p ? 4 : 5) - split;
                const int n = 1 << log2N;
                const int stride = n << split;
                const EncoderPrimitives::CU& block = primitives.cu[log2N - 2];
                const TextType plane = (TextType)p;
                const unsigned int limit = (p ? 8u : 5u) * n * n;
                for (int q = 0; q < (split ? 4 : 1); q++)
                {
                    const int idx = q * 16;
                    const int off = (q >> 1) * n * stride + (q & 1) * n;
                    pixel *src = md.fencYuv.m_buf[p] + off;
                    pixel *pred = mode.predYuv.m_buf[p] + off;
                    pixel *dest = mode.reconYuv.m_buf[p] + off;
                    if (qp <= 0 || block.sse_pp(src, stride, pred, stride) > limit)
                    {
                        reuse = false;
                        int16_t *error = m_rqt[0].tmpResiYuv.m_buf[p] + off;
                        block.sub_ps(error, stride, src, pred, stride, stride);
                        coeff_t *coeff = cu.m_trCoeff[p] + q * n * n;
                        uint32_t countSig = m_quant.transformNxN(cu, src, stride, error,
                            stride, coeff, log2N, plane, idx, false);
                        if (countSig)
                        {
                            m_quant.invtransformNxN(cu, error, stride, coeff, log2N,
                                plane, false, false, countSig);
                            block.add_ps[0](dest, stride, pred, error, stride, stride);
                            cu.setCbfSubParts((uint8_t)(1 << split), plane, idx, split);
                            cu.m_cbf[p][0] |= 1;
                            continue;
                        }
                    }
                    block.copy_pp(dest, stride, pred, stride);
                }
            }
            if (reuse) entry |= 0x4000;
            if (merge && !cu.getQtRootCbf(0)) cu.setPredModeSubParts(MODE_SKIP);
            checkDQP(mode, cuGeom);
            md.bestMode = &mode;
            cu.copyToPic(0);
            mode.reconYuv.copyToPicYuv(*m_frame->m_reconPic[0], ctu.m_cuAddr, 0);
            entry |= 0x8000;
            return mode;
        }
    }
