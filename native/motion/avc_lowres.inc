            /* PiPulse 2026-12-26. One P reference, no weighted prediction.
             * Its half-size displacement is exactly representable with the
             * lowres integer and vertical half-pel planes. Measure both this
             * predictor and zero motion instead of running another search. */
            if( !l && !b_bidir && b == p0 + 1 && fenc->opaque && !w[0].weightfn &&
                fenc->i_frame == fref0->i_frame + 1 )
            {
                int code = ((const uint16_t *)fenc->opaque)[i_mb_xy] & 255;
                int dy = code - 128;
                int top = i_mb_y * 16 + dy;
                if( code && top >= 0 && top + 16 <= h->param.i_height )
                {
                    pixel *cur = m[0].p_fenc[0];
                    M32( m[0].mv ) = 0;
                    m[0].cost = h->pixf.mbcmp[PIXEL_8x8]( cur, FENC_STRIDE, m[0].p_fref[0], i_stride );
                    if( dy && m[0].cost >= 64 )
                    {
                        pixel *ref = m[0].p_fref[(dy & 1) * 2] + (dy >> 1) * i_stride;
                        int cost = h->pixf.mbcmp[PIXEL_8x8]( cur, FENC_STRIDE, ref, i_stride ) + 5 * a->i_lambda;
                        if( cost < m[0].cost )
                        {
                            m[0].mv[1] = dy * 2;
                            m[0].cost = cost;
                        }
                    }
                    goto skip_motionest;
                }
            }
