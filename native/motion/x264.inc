            /* PiPulse 2026-12-26. Private 8-bit encoder only. The input opaque
             * pointer is a picture-local table of RGB-verified integer MVs.
             * Reuse the normal x264 prediction, residual and CAVLC paths. */
            if( h->fenc->opaque && h->i_thread_frames == 1 && !SLICE_MBAFF &&
                !h->sh.b_weighted_pred && h->mb.pic.i_fref[0] == 1 &&
                (h->fdec->i_frame - h->fref[0][0]->i_frame) == 1 )
            {
                uint16_t *entry = (uint16_t *)h->fenc->opaque + h->mb.i_mb_xy;
                int code = *entry & 255;
                int dy = code - 128;
                int src = h->mb.i_mb_y * 16 + dy;
                int refine = (*entry & 0x100) && h->fdec->mb_info &&
                             h->fref[0][0]->effective_qp[h->mb.i_mb_xy] > h->mb.i_qp;
                if( code && (dy || refine) && src >= 0 && src + 16 <= h->param.i_height &&
                    dy * 4 >= h->mb.mv_min_spel[1] && dy * 4 <= h->mb.mv_max_spel[1] )
                {
                    h->mb.i_type = P_L0;
                    h->mb.i_partition = D_16x16;
                    analysis.l0.me16x16.i_ref = 0;
                    analysis.l0.me16x16.mv[0] = 0;
                    analysis.l0.me16x16.mv[1] = dy * 4;
                    /* A legal P_SKIP must yield this exact motion vector.
                     * Check all three reconstructed planes before omitting
                     * the residual. Reuse the prediction in either case. */
                    if( !h->mb.cache.pskip_mv[0] && h->mb.cache.pskip_mv[1] == dy * 4 &&
                        !h->mb.b_lossless && CHROMA_420 && h->mb.i_qp > 0 )
                    {
                        h->mc.mc_luma( h->mb.pic.p_fdec[0], FDEC_STRIDE,
                            &h->mb.pic.p_fref[0][0][0], h->mb.pic.i_stride[0],
                            0, dy * 4, 16, 16, &h->sh.weight[0][0] );
                        h->mc.mc_chroma( h->mb.pic.p_fdec[1], h->mb.pic.p_fdec[2], FDEC_STRIDE,
                            h->mb.pic.p_fref[0][0][4], h->mb.pic.i_stride[1], 0, dy * 4, 8, 8 );
                        h->mb.b_skip_mc = 1;
                        int reuse = 1;
                        for( int p = 0; p < 3 && reuse; p++ )
                        {
                            int error = h->pixf.ssd[p ? PIXEL_8x8 : PIXEL_16x16](
                                h->mb.pic.p_fenc[p], FENC_STRIDE, h->mb.pic.p_fdec[p], FDEC_STRIDE );
                            int limit = p ? ((dy & 1) ? 64 : 4 * 64) : 3 * 256;
                            reuse = error <= (refine ? (p ? 64 : 256) : limit);
                        }
                        if( reuse )
                        {
                            h->mb.i_type = P_SKIP;
                            *entry |= 0x4000;
                        }
                    }
                    *entry |= 0x8000;
                    goto skip_analysis;
                }
            }
