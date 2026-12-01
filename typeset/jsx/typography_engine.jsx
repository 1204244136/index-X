// Shared CJK/Vertical Typography & Fallback Engine (auto-split from run_batch.jsx)

function vertMarkNudge(ch, fontPS, prevCh, nextCh) {
    if (fontPS && typeof VERT_MARK_NUDGE_BY_FONT !== "undefined" && VERT_MARK_NUDGE_BY_FONT.hasOwnProperty(fontPS)) {
        var ntbl = VERT_MARK_NUDGE_BY_FONT[fontPS];
        if (ntbl && ntbl.hasOwnProperty(ch)) {
            var spec = ntbl[ch];
            if (spec.between_fullwidth_letters !== undefined &&
                /^[\u3007\u3400-\u4dbf\u4e00-\u9fff\uff21-\uff3a\uff41-\uff5a]{2}$/.test(prevCh + nextCh)) {
                return { prev: spec.between_fullwidth_letters, self: -spec.between_fullwidth_letters };
            }
            return spec;
        }
    }
    return VERT_MARK_NUDGE.hasOwnProperty(ch) ? VERT_MARK_NUDGE[ch] : { prev: 0, self: 0 };
}

function hasFontExplicitVertNudge(ch, fontPS) {
    if (fontPS && typeof VERT_MARK_NUDGE_BY_FONT !== "undefined" && VERT_MARK_NUDGE_BY_FONT.hasOwnProperty(fontPS)) {
        var ntbl = VERT_MARK_NUDGE_BY_FONT[fontPS];
        if (ntbl && ntbl.hasOwnProperty(ch)) {
            var e = ntbl[ch];
            return !!(e && (e.prev || e.self || e.prev_after_close));
        }
    }
    return false;
}

// ---------------------------------------------------------------------------
// HORIZONTAL CENTERING for ？ ！  (user-locked 2026-11-23)
// ---------------------------------------------------------------------------
// ？ and ！ sit RIGHT of center inside their cell in vertical layout (measured:
// 上？ at 30pt/300dpi -> 上 center 1100.0 vs ？ center 1124.5, i.e. +24.5px
// = +0.2em). Unlike 。，、 (a vertical offset, fixed via tracking trade), this
// is a HORIZONTAL offset, and in vertical text baselineShift moves exactly
// along the horizontal axis - so it is the correct lever here.
// Measured sweep at 30pt (300dpi, 1pt = 4.1667px):
//   shift   0    -2pt   -4pt   -6pt   -8pt   -10pt
//   delta  +24.5 +15.5  +7.5   -0.5   -9.5   -17.5   <- -6pt = -0.2em is best
// Express as em fraction so it scales with font size (7pt body, 24pt titles...).
// ---------------------------------------------------------------------------

function vertMarkHShiftEm(ch, fontPS) {
    if (fontPS && typeof VERT_MARK_HSHIFT_EM_BY_FONT !== "undefined" && VERT_MARK_HSHIFT_EM_BY_FONT.hasOwnProperty(fontPS)) {
        var ftbl = VERT_MARK_HSHIFT_EM_BY_FONT[fontPS];
        if (ftbl && ftbl.hasOwnProperty(ch)) return ftbl[ch];
    }
    return VERT_MARK_HSHIFT_EM.hasOwnProperty(ch) ? VERT_MARK_HSHIFT_EM[ch] : 0.0;
}

function vertPunctTsumeFor(fontPS) {
    if (!fontPS) return VERT_PUNCT_TSUME_DEFAULT;
    if (VERT_PUNCT_TSUME.hasOwnProperty(fontPS)) return VERT_PUNCT_TSUME[fontPS];
    // unknown SourceHan variant -> leave untouched (already half-width)
    if (String(fontPS).indexOf("SourceHan") === 0) return 0.0;
    return VERT_PUNCT_TSUME_DEFAULT;
}

// ---------------------------------------------------------------------------
// MIDDLE DOT (· U+00B7) ADVANCE COMPRESSION SPEC  (measured 2026-11-24)
// ---------------------------------------------------------------------------
// Measured at 20pt/300dpi on "上·上" vs "上上"/"上上上" in real Photoshop:
//   * TTMingSongJ-W9-SemiBlack: V=100% H=100% -> zume=0.55 => 56.0%/56.0% (0.50 => 59.5%/60.7%)
//   * STKaiti:                  V=100% H=100% -> zume=0.45 => ~58.4%/~60.1%
//   * FZFW-ZZABTMC / OldMin-B / OldMin-D: V=100% H=100% -> zume=0.50 => 57.1-59.0%
//   * SourceHanSansCN-Regular/Medium: ALREADY ~50% (V=49.4% H=50.0%) -> 0.0
//   * SourceHanSansCN-Bold:     V=100% H=59.5% -> V=0.50 (59.0%), H=0.0 (untouched)
//   * SourceHanSerifCN-*:       V=100% H=33.3% -> V=0.50 (56.6-57.8%), H=0.0 (untouched)
//   * DengXian:                 V=100% H=22.6% -> V=0.45 (~59%), H=0.0 (untouched)
//   * TsukuMinPro-L:            V=75.9% H=76.2% (off-center +11% em) -> 0.0 (untouched)
// ---------------------------------------------------------------------------

function middleDotTsumeFor(fontPS, orientation) {
    var tbl = (orientation === "vertical") ? MIDDLE_DOT_TSUME_VERT : MIDDLE_DOT_TSUME_HORIZ;
    if (!fontPS) return MIDDLE_DOT_TSUME_DEFAULT;
    if (tbl.hasOwnProperty(fontPS)) return tbl[fontPS];
    if (String(fontPS).indexOf("SourceHan") === 0) return 0.0;
    return MIDDLE_DOT_TSUME_DEFAULT;
}

function horizPunctTsumeFor(fontPS) {
    if (!fontPS || typeof HORIZ_PUNCT_TSUME === "undefined") return 0.0;
    return HORIZ_PUNCT_TSUME.hasOwnProperty(fontPS) ? HORIZ_PUNCT_TSUME[fontPS] : 0.0;
}

function horizQeTsumeFor(fontPS) {
    if (fontPS && typeof HORIZ_QE_TSUME !== "undefined" && HORIZ_QE_TSUME.hasOwnProperty(fontPS)) {
        return HORIZ_QE_TSUME[fontPS];
    }
    return horizPunctTsumeFor(fontPS);
}

function horizCloseQuoteTrkFor(fontPS) {
    if (fontPS && typeof HORIZ_CLOSE_QUOTE_TRK_BY_FONT !== "undefined" && HORIZ_CLOSE_QUOTE_TRK_BY_FONT.hasOwnProperty(fontPS)) {
        return HORIZ_CLOSE_QUOTE_TRK_BY_FONT[fontPS];
    }
    return (typeof HORIZ_CLOSE_QUOTE_TRK !== "undefined") ? HORIZ_CLOSE_QUOTE_TRK : 0;
}

function _hangSpaceTrkLookup(tbl, fontPS) {
    var f = String(fontPS || "");
    if (!tbl) return 0;
    if (f.indexOf("SourceHan") === 0 && tbl.hasOwnProperty("SourceHan*")) return tbl["SourceHan*"];
    if (tbl.hasOwnProperty(f)) return tbl[f];
    return tbl.hasOwnProperty("default") ? tbl["default"] : 0;
}

function vertHangSpaceTrkFor(fontPS) {
    return (typeof VERT_HANG_SPACE_TRK !== "undefined") ? _hangSpaceTrkLookup(VERT_HANG_SPACE_TRK, fontPS) : 0;
}

function horizHangSpaceTrkFor(fontPS) {
    return (typeof HORIZ_HANG_SPACE_TRK !== "undefined") ? _hangSpaceTrkLookup(HORIZ_HANG_SPACE_TRK, fontPS) : 0;
}

function hangSpaceFontFor(fontPS) {
    if (fontPS === "TTMingSongJ-W9-SemiBlack") {
        return resolveFontPS(["SourceHanSerifCN-Heavy", "SourceHanSerifCN-Bold", "SourceHanSansCN-Regular"]);
    }
    return fontPS;
}

function vertColonFontFor(fontPS) {
    var f = String(fontPS || "");
    if (f === "SourceHanSansCN-Bold" || f === "SourceHanSansSC-Bold") {
        return resolveFontPS(["SourceHanSansJP-Bold", "SourceHanSans-Bold", "NotoSansJP-Bold", fontPS]);
    }
    if (f === "SourceHanSansCN-Medium" || f === "SourceHanSansSC-Medium") {
        return resolveFontPS(["NotoSansJP-Medium", "SourceHanSansJP-Normal", fontPS]);
    }
    if (f === "SourceHanSansCN-Regular" || f === "SourceHanSansSC-Regular") {
        return resolveFontPS(["SourceHanSansJP-Normal", "NotoSansJP-Regular", fontPS]);
    }
    return fontPS;
}

function pushHorizontalPunctAware(spans, text, start, end, styleObj, fontPS, boldOverride, opts) {
    if (end <= start) return;
    var o = opts || {};
    var punctZume = (o.punctZume !== undefined && o.punctZume !== null) ? o.punctZume : horizPunctTsumeFor(fontPS);
    var qeZume = (o.qeZume !== undefined && o.qeZume !== null) ? o.qeZume : horizQeTsumeFor(fontPS);
    var qCloseTrk = (o.qCloseTrk !== undefined && o.qCloseTrk !== null) ? o.qCloseTrk : horizCloseQuoteTrkFor(fontPS);
    var dotTz = middleDotTsumeFor(fontPS, "horizontal");
    var hangTrkH = horizHangSpaceTrkFor(fontPS);
    var pChars = (typeof HORIZ_PUNCT_CHARS !== "undefined") ? HORIZ_PUNCT_CHARS : "「」『』（）。，、：；？！";
    var isDialogueStart = (text.charAt(0) === "「" || text.charAt(0) === "『");
    var stHBase = styleObj;
    if (!stHBase.autoKern || stHBase.autoKern === "manual") {
        stHBase = cloneRun(styleObj);
        stHBase.autoKern = "metricsKern";
    }

    var last = start;
    for (var i = start; i < end; i++) {
        var ch = text.charAt(i);
        var isDot = (ch === MIDDLE_DOT_CHAR && dotTz > 0.0001);
        var isDashPairFirst = (fontPS === "TTMingSongJ-W9-SemiBlack" && ch === "—" && i + 1 < end && text.charAt(i + 1) === "—");
        var isHangSpace = (ch === "\u3000" && hangTrkH !== 0 && i > 0 && (text.charAt(i - 1) === "\r" || text.charAt(i - 1) === "\n") && text.charAt(i + 1) !== "\u3000" && isDialogueStart);
        var isQeChar = (ch === "？" || ch === "！");
        var effZume = isQeChar ? qeZume : punctZume;
        var isPunct = (effZume > 0.0001 && pChars.indexOf(ch) >= 0);
        if (!isDot && !isDashPairFirst && !isHangSpace && !isPunct) continue;

        if (i > last) {
            pushSpan(spans, last, i, stHBase, fontPS, boldOverride);
        }
        var stC = cloneRun(stHBase);
        var spanFontH = fontPS;
        if (isDot) {
            stC.mojiZume = dotTz;
        } else if (isDashPairFirst) {
            stC.mojiZume = 0.0;
            stC.tracking = -100;
        } else if (isHangSpace) {
            spanFontH = hangSpaceFontFor(fontPS);
            stC.mojiZume = 0.0;
            stC.tracking = (stHBase.tracking || 0) + hangTrkH;
            stC.nudgeDelta = (stHBase.nudgeDelta || 0) + hangTrkH;
        } else {
            stC.mojiZume = effZume;
            if (isQeChar && qCloseTrk && i + 1 < text.length && (text.charAt(i + 1) === "」" || text.charAt(i + 1) === "』" || text.charAt(i + 1) === "）")) {
                stC.tracking = (stHBase.tracking || 0) + qCloseTrk;
            }
        }
        spans.push((function () {
            var s = cloneRun(stC, spanFontH, boldOverride);
            s.from = i;
            s.to = i + 1;
            return s;
        })());
        last = i + 1;
    }
    if (last < end) {
        pushSpan(spans, last, end, stHBase, fontPS, boldOverride);
    }
}

// ---------------------------------------------------------------------------
// VERTICAL TATE-CHU-YOKO (竖中横排 baselineDirection="cross")  (2026-11-24)
// ---------------------------------------------------------------------------
// Measured at 20pt/300dpi across all series fonts:
//   * SourceHan*: cross uses proportional widths; zume > 0 collides! Use zume=0 + neg tracking.
//   * TsukuMinPro-L: zume > 0 collapses; use zume=0 + neg tracking.
//   * TTMingSongJ-W9-SemiBlack: full-width cell requires zume=1.0; tune trk & ？？ hScale=88.
//   * FZFW-*: native user S3_10/S3_11 style -> zume=1.0, trk=100, hScale=100.
// Adjacent pairs in even runs of 4+ marks (？？！！ / ？？？！！！ / ！！！！！！)
// are separated by ZWSP \u200b (0px in all 6 fonts) in a "rotated" run so Photoshop
// stacks each 2-char pair vertically instead of merging them into a 4/6-char line.
// NEVER apply hShiftEm (baselineShift) to cross runs: in cross mode it shifts Y!
// ---------------------------------------------------------------------------

function vertTcySpecFor(fontPS, pair) {
    var f = String(fontPS || "");
    if (typeof VERT_TCY_SPECS !== "undefined" && VERT_TCY_SPECS) {
        var tbl = null;
        if (f.indexOf("SourceHan") === 0 && VERT_TCY_SPECS["SourceHan*"]) {
            tbl = VERT_TCY_SPECS["SourceHan*"];
        } else if (VERT_TCY_SPECS.hasOwnProperty(f)) {
            tbl = VERT_TCY_SPECS[f];
        } else {
            tbl = VERT_TCY_SPECS["default"];
        }
        if (tbl) {
            if (tbl.hasOwnProperty(pair)) return tbl[pair];
            if (tbl.hasOwnProperty("default")) return tbl["default"];
        }
        if (VERT_TCY_SPECS["default"] && VERT_TCY_SPECS["default"]["default"]) {
            return VERT_TCY_SPECS["default"]["default"];
        }
    }
    return { zume: 1.0, trk: 100, trk2: 100, hScale: 100.0 };
}

function insertVerticalTcyBreaks(text) {
    var clean = String(text).replace(/\u200b/g, "");
    return clean.replace(/[？！]{4,}/g, function (m) {
        if (m.length % 2 !== 0) return m;
        var parts = [];
        for (var k = 0; k < m.length; k += 2) {
            parts.push(m.substr(k, 2));
        }
        return parts.join(ZWSP_CHAR);
    });
}

// Emit [start..end) as spans with each 「」『』。，、：；？！ and middle dot ·
// isolated into its own span carrying the font-specific mojiZume, and consecutive
// 2-char [？！] pairs rendered in native single-layer vertical TCY ("cross").
function pushVerticalPunctAware(spans, text, start, end, styleObj, fontPS, boldOverride, baseDir, tcyFont) {
    if (end <= start) return;
    var tzBase = vertPunctTsumeFor(fontPS);
    var dotTz = middleDotTsumeFor(fontPS, "vertical");
    var hangTrkV = vertHangSpaceTrkFor(fontPS);
    var colonFontV = vertColonFontFor(fontPS);
    var needColonSwap = (colonFontV !== fontPS);
    var stVBase = styleObj;
    if (!stVBase.autoKern || stVBase.autoKern === "manual") {
        stVBase = cloneRun(styleObj);
        stVBase.autoKern = "metricsKern";
    }
    if (tzBase <= 0.0001) {
        var hasSpecial = false;
        for (var qi = start; qi < end; qi++) {
            var qch = text.charAt(qi);
            if (qch === "？" || qch === "！" || qch === ZWSP_CHAR || (qch === MIDDLE_DOT_CHAR && dotTz > 0.0001) || (qch === "\u3000" && hangTrkV !== 0) || (qch === "：" && needColonSwap) || hasFontExplicitVertNudge(qch, fontPS)) {
                hasSpecial = true;
                break;
            }
        }
        if (!hasSpecial) {
            pushSpan(spans, start, end, stVBase, fontPS, boldOverride, baseDir);
            return;
        }
    }
    var last = start;
    for (var i = start; i < end; i++) {
        var ch = text.charAt(i);
        if (ch === ZWSP_CHAR) {
            if (i > last) pushSpan(spans, last, i, stVBase, fontPS, boldOverride, baseDir);
            var stZw = cloneRun(stVBase);
            stZw.mojiZume = 0.0;
            stZw.tracking = 0;
            stZw.hScale = 100.0;
            stZw.hShiftEm = 0.0;
            spans.push((function () {
                var s = cloneRun(stZw, fontPS, boldOverride, "rotated");
                s.from = i;
                s.to = i + 1;
                return s;
            })());
            last = i + 1;
            continue;
        }
        if (ch === "？" || ch === "！") {
            var prevInRange = (i > start) ? text.charAt(i - 1) : "";
            if (prevInRange !== "？" && prevInRange !== "！") {
                var runLen = 1;
                while (i + runLen < end && (text.charAt(i + runLen) === "？" || text.charAt(i + runLen) === "！")) {
                    runLen++;
                }
                if (runLen === 2) {
                    if (i > last) pushSpan(spans, last, i, stVBase, fontPS, boldOverride, baseDir);
                    var pairStr = text.substring(i, i + 2);
                    var effTcyFont = tcyFont || fontPS;
                    var spec = vertTcySpecFor(effTcyFont, pairStr);
                    var stTcy = cloneRun(stVBase);
                    stTcy.mojiZume = spec.zume;
                    stTcy.hScale = spec.hScale;
                    stTcy.hShiftEm = 0.0;
                    var trk2 = (spec.trk2 !== undefined) ? spec.trk2 : spec.trk;
                    var firstTsume = stVBase.tcyFirstTsume;
                    if (trk2 !== spec.trk || (firstTsume !== undefined && firstTsume !== spec.zume)) {
                        spans.push((function () {
                            var s1 = cloneRun(stTcy, effTcyFont, boldOverride, "cross", spec.trk);
                            if (firstTsume !== undefined) s1.mojiZume = firstTsume;
                            s1.from = i;
                            s1.to = i + 1;
                            return s1;
                        })());
                        spans.push((function () {
                            var s2 = cloneRun(stTcy, effTcyFont, boldOverride, "cross", trk2);
                            s2.from = i + 1;
                            s2.to = i + 2;
                            return s2;
                        })());
                    } else {
                        spans.push((function () {
                            var s = cloneRun(stTcy, effTcyFont, boldOverride, "cross", spec.trk);
                            s.from = i;
                            s.to = i + 2;
                            return s;
                        })());
                    }
                    last = i + 2;
                    i = i + 1;
                    continue;
                }
            }
        }
        var isDot = (ch === MIDDLE_DOT_CHAR);
        var isVertColon = (ch === "：" && needColonSwap);
        var isHangSpace = (ch === "\u3000" && hangTrkV !== 0 && i > 0 && (text.charAt(i - 1) === "\r" || text.charAt(i - 1) === "\n") && text.charAt(i + 1) !== "\u3000" && (text.charAt(0) === "「" || text.charAt(0) === "『"));
        if (isDot) {
            if (dotTz <= 0.0001) continue;
        } else {
            if (VERT_PUNCT_CHARS.indexOf(ch) < 0 && !isHangSpace) continue;
            if (tzBase <= 0.0001 && ch !== "？" && ch !== "！" && !isHangSpace && !isVertColon && !hasFontExplicitVertNudge(ch, fontPS)) continue;
        }

        var prevCh = (i > 0) ? text.charAt(i - 1) : "";
        var nextCh = (i + 1 < text.length) ? text.charAt(i + 1) : "";
        var isExplicitNudge = hasFontExplicitVertNudge(ch, fontPS);
        var nd = (isDot || isHangSpace || isVertColon || fontPS === "TsukuMinPro-L" || (tzBase <= 0.0001 && !isExplicitNudge))
            ? { prev: 0, self: 0 }
            : vertMarkNudge(ch, fontPS, prevCh, nextCh);
        var hasNudge = (nd.prev !== 0 || nd.self !== 0 || !!(nd.prev_after_close));
        var isQe = (ch === "？" || ch === "！");
        var prevIsQe = isQe && (prevCh === "？" || prevCh === "！");
        var nextIsQe = isQe && (nextCh === "？" || nextCh === "！");
        var isMultiQe = prevIsQe || nextIsQe;
        var atLineStart = (prevCh === "" || prevCh === "\r" || prevCh === "\n" || prevCh === "\u3000" || prevCh === "\u200b");
        var atLineEnd = (nextCh === "" || nextCh === "\r" || nextCh === "\n");
        var prevIsCloseBracket = (prevCh === "」" || prevCh === "』" || prevCh === "）");
        var prevIsPunct = (VERT_PUNCT_CHARS.indexOf(prevCh) >= 0 || prevCh === "（" || prevCh === "）" || prevCh === MIDDLE_DOT_CHAR);

        // Decouple +prev (applies even at line-end \r/EOF) from -self (only when !atLineEnd).
        // Backtrack into spans[last] for same-font isolated runs (e.g. rotated ASCII before 。」);
        // skip +prev on closing brackets 」』） (already 11-13px below ink) unless explicit prev_after_close.
        var prevSpan = (i === last && spans.length > 0) ? spans[spans.length - 1] : null;
        var sameFontPrevSpan = !!(prevSpan && prevSpan.to === i && prevSpan.font === fontPS && prevSpan.baselineDir !== "cross");
        var effPrev = 0;
        if (!atLineStart) {
            if (prevIsCloseBracket) {
                effPrev = nd.prev_after_close || 0;
            } else if (!prevIsPunct) {
                effPrev = nd.prev || 0;
            }
        }
        var canPrevInRange = hasNudge && (effPrev !== 0) && (i - 1 >= last);
        var canPrevBacktrack = hasNudge && (effPrev !== 0) && sameFontPrevSpan;
        var applyPrev = canPrevInRange || canPrevBacktrack;
        var applySelf = false;
        if (hasNudge && (nd.self !== 0) && !atLineEnd) {
            if (isMultiQe) {
                applySelf = (prevIsQe && !nextIsQe);
            } else {
                applySelf = (applyPrev || (prevIsCloseBracket && (sameFontPrevSpan || (i - 1 >= last))));
            }
        }

        if (i > last) {
            if (canPrevInRange) {
                // split the single preceding char off with +tracking
                if (i - 1 > last) pushSpan(spans, last, i - 1, stVBase, fontPS, boldOverride, baseDir);
                var stPrev = cloneRun(stVBase);
                stPrev.tracking = (stPrev.tracking || 0) + effPrev;
                stPrev.nudgeDelta = (stPrev.nudgeDelta || 0) + effPrev;
                pushSpan(spans, i - 1, i, stPrev, fontPS, boldOverride, baseDir);
            } else {
                pushSpan(spans, last, i, stVBase, fontPS, boldOverride, baseDir);
            }
        } else if (canPrevBacktrack) {
            if (prevSpan.to - prevSpan.from > 1) {
                var lastOne = cloneRun(prevSpan);
                lastOne.from = i - 1;
                lastOne.to = i;
                lastOne.tracking = (lastOne.tracking || 0) + effPrev;
                lastOne.nudgeDelta = (lastOne.nudgeDelta || 0) + effPrev;
                prevSpan.to = i - 1;
                spans.push(lastOne);
            } else {
                prevSpan.tracking = (prevSpan.tracking || 0) + effPrev;
                prevSpan.nudgeDelta = (prevSpan.nudgeDelta || 0) + effPrev;
            }
        }

        var stP = cloneRun(stVBase);
        var spanFontV = fontPS;
        // ？ ！ default to ~99% em even in SourceHan* (where 。，（） are already ~50% em);
        // compress ？ ！ by 0.25 in SourceHan* and 0.40 in ~90% em fonts (0.0 for consecutive non-TCY ？！ runs).
        if (isDot) {
            stP.mojiZume = dotTz;
        } else if (isHangSpace) {
            spanFontV = hangSpaceFontFor(fontPS);
            stP.mojiZume = 0.0;
            stP.tracking = (stVBase.tracking || 0) + hangTrkV;
            stP.nudgeDelta = (stVBase.nudgeDelta || 0) + hangTrkV;
        } else if (isVertColon) {
            spanFontV = colonFontV;
            stP.mojiZume = 0.0;
        } else {
            stP.mojiZume = isQe ? (isMultiQe ? 0.0 : ((tzBase <= 0.0001) ? 0.25 : Math.min(tzBase, 0.40))) : tzBase;
        }
        if (applySelf) {
            stP.tracking = (stP.tracking || 0) + nd.self;
            stP.nudgeDelta = (stP.nudgeDelta || 0) + nd.self;
        }
        // Horizontal centering for ？ ！ via baselineShift (horizontal axis in
        // vertical text). Expressed as an em fraction so it scales with size.
        var hs = (isDot || isHangSpace || isVertColon) ? 0.0 : vertMarkHShiftEm(ch, spanFontV);
        if (hs !== 0) {
            stP.hShiftEm = hs;
        }
        // Push each punctuation/dot char as its OWN span so adjacent marks
        // (e.g. 。」 / 』) never shares a single compressed advance.
        spans.push((function () {
            var s = cloneRun(stP, spanFontV, boldOverride, baseDir);
            s.from = i;
            s.to = i + 1;
            return s;
        })());
        last = i + 1;
    }
    if (last < end) pushSpan(spans, last, end, stVBase, fontPS, boldOverride, baseDir);
}

// Horizontal counterpart: isolate each middle dot · into its own span with
// horizontal mojiZume when the target font does not already compress U+00B7.
function pushHorizontalDotAware(spans, text, start, end, styleObj, fontPS, boldOverride) {
    if (end <= start) return;
    var stDotBase = styleObj;
    if (!stDotBase.autoKern || stDotBase.autoKern === "manual") {
        stDotBase = cloneRun(styleObj);
        stDotBase.autoKern = "metricsKern";
    }
    var dotTz = middleDotTsumeFor(fontPS, "horizontal");
    if (dotTz <= 0.0001 || text.substring(start, end).indexOf(MIDDLE_DOT_CHAR) < 0) {
        pushSpan(spans, start, end, stDotBase, fontPS, boldOverride);
        return;
    }
    var last = start;
    for (var i = start; i < end; i++) {
        if (text.charAt(i) !== MIDDLE_DOT_CHAR) continue;
        if (i > last) pushSpan(spans, last, i, stDotBase, fontPS, boldOverride);
        var stD = cloneRun(stDotBase);
        stD.mojiZume = dotTz;
        spans.push((function () {
            var s = cloneRun(stD, fontPS, boldOverride);
            s.from = i;
            s.to = i + 1;
            return s;
        })());
        last = i + 1;
    }
    if (last < end) pushSpan(spans, last, end, stDotBase, fontPS, boldOverride);
}

// Segment helper: splits text [start..end) by regexes into punctuation, ASCII, and CJK runs
function appendVerticalMixedSpans(spans, text, start, end, baseStyle, cjkFont, puncFont, asciiFont, orientation, boldOverride, tcyFont) {
    var seg = text.substring(start, end);
    var re = /([「」『』（）？！…～—·、。，：；♪☆\u2002\u3000\u200b]+)|([A-Za-z0-9\u0370-\u03FF&.+%-]+)/g;
    var last = 0;
    var m;
    var isVert = (orientation === "vertical");
    var bFlag = (boldOverride !== undefined && boldOverride !== null) ? boldOverride : false;
    while ((m = re.exec(seg)) !== null) {
        if (m.index > last) {
            if (isVert) {
                pushVerticalPunctAware(spans, text, start + last, start + m.index, baseStyle, cjkFont, bFlag, "rotated", cjkFont);
            } else {
                pushHorizontalDotAware(spans, text, start + last, start + m.index, baseStyle, cjkFont, bFlag);
            }
        }
        var fUse = m[1] ? puncFont : asciiFont;
        var bDir = null;
        var trkOvr = null;
        if (isVert) {
            if (m[2] && /[A-Za-z]{2,}/.test(m[2])) {
                bDir = "rotated";
                trkOvr = 0;
            } else if (m[2]) {
                bDir = "withStream";
            } else {
                bDir = "rotated";
            }
        }
        if (m[1] && isVert) {
            pushVerticalPunctAware(spans, text, start + m.index, start + m.index + m[0].length, baseStyle, fUse, bFlag, bDir, tcyFont || cjkFont);
        } else if (m[1]) {
            pushHorizontalDotAware(spans, text, start + m.index, start + m.index + m[0].length, baseStyle, fUse, bFlag);
        } else {
            pushSpan(spans, start + m.index, start + m.index + m[0].length, baseStyle, fUse, bFlag, bDir, trkOvr);
        }
        last = m.index + m[0].length;
    }
    if (last < seg.length) {
        if (isVert) {
            pushVerticalPunctAware(spans, text, start + last, end, baseStyle, cjkFont, bFlag, "rotated", cjkFont);
        } else {
            pushHorizontalDotAware(spans, text, start + last, end, baseStyle, cjkFont, bFlag);
        }
    }
}

function pushVerticalSmartSpans(spans, text, start, end, baseStyle, cjkFont, boldOverride, orientation, asciiFont, allowHorizPunct) {
    var stVsBase = baseStyle;
    if (!stVsBase.autoKern || stVsBase.autoKern === "manual") {
        stVsBase = cloneRun(baseStyle);
        stVsBase.autoKern = "metricsKern";
    }
    if (orientation !== "vertical") {
        if (allowHorizPunct && (horizPunctTsumeFor(cjkFont) > 0.0001 || horizQeTsumeFor(cjkFont) > 0.0001 || horizHangSpaceTrkFor(cjkFont) !== 0)) {
            pushHorizontalPunctAware(spans, text, start, end, stVsBase, cjkFont, boldOverride);
        } else if (cjkFont === "TTMingSongJ-W9-SemiBlack" && text.substring(start, end).indexOf("——") >= 0) {
            var curH = start;
            for (var hi = start; hi < end - 1; hi++) {
                if (text.charAt(hi) === "—" && text.charAt(hi + 1) === "—") {
                    if (hi > curH) pushHorizontalDotAware(spans, text, curH, hi, stVsBase, cjkFont, boldOverride);
                    pushSpan(spans, hi, hi + 1, stVsBase, cjkFont, boldOverride, null, -100);
                    curH = hi + 1;
                }
            }
            if (curH < end) pushHorizontalDotAware(spans, text, curH, end, stVsBase, cjkFont, boldOverride);
        } else {
            pushHorizontalDotAware(spans, text, start, end, stVsBase, cjkFont, boldOverride);
        }
        return;
    }
    var seg = text.substring(start, end);
    var reWord = /([A-Za-z]{2,}(?:[\-&'.][A-Za-z0-9]+)*(?:\s+\d+)?)|([+-]?[\u0370-\u03FF]+)/g;
    var last = 0;
    var m;
    var bFlag = (boldOverride !== undefined && boldOverride !== null) ? boldOverride : false;
    while ((m = reWord.exec(seg)) !== null) {
        if (m.index > last) {
            pushVerticalPunctAware(spans, text, start + last, start + m.index, stVsBase, cjkFont, bFlag, "rotated");
        }
        if (m[2]) {
            var gAbsS = start + m.index;
            var gAbsE = gAbsS + m[0].length;
            if (/^[+\-][\u03B1-\u03C9]+$/.test(m[0]) && String(cjkFont).indexOf("SourceHan") === 0) {
                var afterIsBreak = (gAbsE >= text.length || text.charAt(gAbsE) === "\r" || text.charAt(gAbsE) === "\n");
                pushSpan(spans, gAbsS, gAbsS + 1, stVsBase, cjkFont, bFlag, "withStream", -200);
                pushSpan(spans, gAbsS + 1, gAbsE, stVsBase, cjkFont, bFlag, "withStream", afterIsBreak ? 0 : 200);
            } else {
                pushSpan(spans, gAbsS, gAbsE, stVsBase, cjkFont, bFlag, "withStream", 0);
            }
        } else {
            pushSpan(spans, start + m.index, start + m.index + m[0].length, stVsBase, asciiFont || cjkFont, bFlag, "rotated", 0);
        }
        last = m.index + m[0].length;
    }
    if (last < seg.length) {
        pushVerticalPunctAware(spans, text, start + last, end, stVsBase, cjkFont, bFlag, "rotated");
    }
}

function pushVerticalGlossSpans(spans, text, gStart, gEnd, baseStyle, glossFont, opts) {
    var o = opts || {};
    var isSourceHan = (String(glossFont).indexOf("SourceHan") === 0);
    var nameGloss = glossFont === "FZFW-ZZABTMC--GB1-0" && arrHas(S3_INLINE_NAME_GLOSS.labels, text);
    var sizeRatio = nameGloss ? S3_INLINE_NAME_GLOSS.size_ratio : 0.68;
    var gSz = (o.glossSz !== undefined && o.glossSz !== null) ? o.glossSz : Math.round(baseStyle.sizeVal * sizeRatio * 10.0) / 10.0;
    var gTrk = (o.glossTrk !== undefined && o.glossTrk !== null) ? o.glossTrk : (isSourceHan ? 20 : 0);
    // SourceHan* parentheses in OpenType vpal are ALREADY half-width (~50.6% em);
    // applying mojiZume >= 0.60 produces -5px negative overlap with neighbouring CJK.
    var pTsume = (o.parenTsume !== undefined && o.parenTsume !== null) ? o.parenTsume : (isSourceHan ? 0.0 : 0.78);
    var openTrk = (o.openTrk !== undefined && o.openTrk !== null) ? o.openTrk : (isSourceHan ? 0 : 10);
    var closeTrk = (o.closeTrk !== undefined && o.closeTrk !== null) ? o.closeTrk : (isSourceHan ? 0 : -70);
    var bFlag = (o.bold !== undefined && o.bold !== null) ? o.bold : false;
    var ascF = o.asciiFont || glossFont;

    var stInner = cloneRun(baseStyle);
    stInner.sizeVal = gSz;
    stInner.tracking = gTrk;
    stInner.mojiZume = 0.0;
    if (!stInner.autoKern || stInner.autoKern === "manual") stInner.autoKern = "metricsKern";

    var hasOpen = (gEnd - gStart >= 2 && text.charAt(gStart) === "（");
    var hasClose = (gEnd - gStart >= 2 && text.charAt(gEnd - 1) === "）");
    var innerS = hasOpen ? (gStart + 1) : gStart;
    var innerE = hasClose ? (gEnd - 1) : gEnd;

    if (hasOpen) {
        var stOpen = cloneRun(stInner);
        stOpen.mojiZume = pTsume;
        pushSpan(spans, gStart, gStart + 1, stOpen, glossFont, bFlag, "rotated", openTrk);
    }
    if (innerE > innerS) {
        pushSpan(spans, innerS, innerE, stInner, ascF, bFlag, "rotated", gTrk);
    }
    if (hasClose) {
        var stClose = cloneRun(stInner);
        stClose.mojiZume = pTsume;
        pushSpan(spans, gEnd - 1, gEnd, stClose, glossFont, bFlag, "rotated", closeTrk);
    }
}

function pushVerticalSmartWithGlossSpans(spans, text, start, end, baseStyle, cjkFont, boldOverride, orientation, asciiFont, glossFontOverride, allowCjkGloss) {
    var bFlag = (boldOverride !== undefined && boldOverride !== null) ? boldOverride : false;
    var seg = text.substring(start, end);
    if (orientation !== "vertical") {
        var reHGloss = allowCjkGloss ? /（(?:[A-Za-z][A-Za-z0-9 \-]*|[\u4e00-\u9fff·]{1,10})）/g : /（[A-Za-z][A-Za-z0-9 \-]*）/g;
        var lastH = 0;
        var mh;
        var gFntH = glossFontOverride || cjkFont;
        var gAscH = glossFontOverride || asciiFont || cjkFont;
        var isSH = (String(gFntH).indexOf("SourceHan") === 0);
        var gSzH = Math.round(baseStyle.sizeVal * 0.68 * 10.0) / 10.0;
        var gTrkH = isSH ? 20 : 0;
        var pTsumeH = isSH ? 0.0 : 0.45;
        while ((mh = reHGloss.exec(seg)) !== null) {
            if (mh.index > lastH) {
                pushVerticalSmartSpans(spans, text, start + lastH, start + mh.index, baseStyle, cjkFont, boldOverride, orientation, asciiFont);
            }
            var gS = start + mh.index;
            var gE = gS + mh[0].length;
            var stInnerH = cloneRun(baseStyle);
            stInnerH.sizeVal = gSzH;
            stInnerH.tracking = gTrkH;
            stInnerH.mojiZume = 0.0;
            stInnerH.hShiftEm = 0.0;
            stInnerH.baselineDir = null;
            if (!stInnerH.autoKern || stInnerH.autoKern === "manual") stInnerH.autoKern = "metricsKern";

            var stParenH = cloneRun(stInnerH);
            stParenH.mojiZume = pTsumeH;
            stParenH.tracking = 0;

            pushSpan(spans, gS, gS + 1, stParenH, gFntH, bFlag, null, 0);
            if (gE - 1 > gS + 1) {
                pushSpan(spans, gS + 1, gE - 1, stInnerH, gAscH, bFlag, null, gTrkH);
            }
            pushSpan(spans, gE - 1, gE, stParenH, gFntH, bFlag, null, 0);
            lastH = mh.index + mh[0].length;
        }
        if (lastH < seg.length) {
            pushVerticalSmartSpans(spans, text, start + lastH, end, baseStyle, cjkFont, boldOverride, orientation, asciiFont);
        }
        return;
    }
    var reGloss = allowCjkGloss ? /（(?:[A-Za-z][A-Za-z0-9 \-]*|[\u4e00-\u9fff·]{1,10}|[？！]+)）/g : /（(?:[A-Za-z][A-Za-z0-9 \-]*|[？！]+)）/g;
    var last = 0;
    var m;
    while ((m = reGloss.exec(seg)) !== null) {
        var isParenQe = /^（[？！]+）$/.test(m[0]);
        if (isParenQe) {
            if (m.index > last) {
                if (m.index - 1 > last) {
                    pushVerticalSmartSpans(spans, text, start + last, start + m.index - 1, baseStyle, cjkFont, boldOverride, orientation, asciiFont);
                }
                var stBeforeOpen = cloneRun(baseStyle);
                stBeforeOpen.tracking = 0;
                pushVerticalSmartSpans(spans, text, start + m.index - 1, start + m.index, stBeforeOpen, cjkFont, boldOverride, orientation, asciiFont);
            }
            var gAbsS = start + m.index;
            var gAbsE = gAbsS + m[0].length;
            var stParen = cloneRun(baseStyle);
            stParen.tracking = 0;
            stParen.mojiZume = 0.0;
            stParen.hShiftEm = 0.0;
            pushSpan(spans, gAbsS, gAbsS + 1, stParen, cjkFont, boldOverride, "rotated", 0);
            for (var qi = gAbsS + 1; qi < gAbsE - 1; qi++) {
                var stQe = cloneRun(baseStyle);
                stQe.mojiZume = 0.25;
                stQe.hShiftEm = vertMarkHShiftEm(text.charAt(qi), cjkFont);
                stQe.tracking = -80;
                pushSpan(spans, qi, qi + 1, stQe, cjkFont, boldOverride, "rotated", -80);
            }
            pushSpan(spans, gAbsE - 1, gAbsE, stParen, cjkFont, boldOverride, "rotated", 0);
        } else {
            if (m.index > last) {
                pushVerticalSmartSpans(spans, text, start + last, start + m.index, baseStyle, cjkFont, boldOverride, orientation, asciiFont);
            }
            var gFntV = glossFontOverride || cjkFont;
            pushVerticalGlossSpans(spans, text, start + m.index, start + m.index + m[0].length, baseStyle, gFntV, {
                asciiFont: glossFontOverride || asciiFont || cjkFont,
                bold: boldOverride
            });
        }
        last = m.index + m[0].length;
    }
    if (last < seg.length) {
        pushVerticalSmartSpans(spans, text, start + last, end, baseStyle, cjkFont, boldOverride, orientation, asciiFont);
    }
}

function copyOrigSlice(spans, snap, origText, origStart, origEnd, newStart, stKaiti, bask) {
    for (var i = 0; i < snap.runs.length; i++) {
        var r = snap.runs[i];
        var ovS = Math.max(origStart, r.from);
        var ovE = Math.min(origEnd, r.to);
        if (ovE <= ovS) continue;
        var seg = origText.substring(ovS, ovE);
        var keepFont = r.font;
        if (MISSING_PS_FONTS[keepFont] || !FONT_CACHE[keepFont]) {
            keepFont = /^[\x00-\x7F\r\n]+$/.test(seg) ? bask : stKaiti;
        }
        pushSpan(spans, newStart + (ovS - origStart), newStart + (ovE - origStart), r, keepFont);
    }
}

function buildPreservedS1TocSpans(snap, origText, newText, stKaiti, bask) {
    var origLines = origText.split("\r");
    var lines = newText.split("\r");
    var spans = [];
    var pos = 0, oPos = 0;
    for (var li = 0; li < lines.length; li++) {
        var oLn = origLines[li];
        var ln = lines[li];
        if (ln === oLn) {
            copyOrigSlice(spans, snap, origText, oPos, oPos + oLn.length, pos, stKaiti, bask);
        } else {
            var minLen = Math.min(oLn.length, ln.length);
            var pref = 0;
            while (pref < minLen && oLn.charAt(pref) === ln.charAt(pref)) pref++;
            var suf = 0;
            while (suf < (minLen - pref) && oLn.charAt(oLn.length - 1 - suf) === ln.charAt(ln.length - 1 - suf)) suf++;
            if (pref > 0) {
                copyOrigSlice(spans, snap, origText, oPos, oPos + pref, pos, stKaiti, bask);
            }
            var midLen = ln.length - pref - suf;
            if (midLen > 0) {
                var stMid = pickStyleAt(snap, oPos + Math.min(pref, Math.max(0, oLn.length - 1)));
                var midSeg = ln.substring(pref, pref + midLen);
                var midFont = stMid.font;
                if (MISSING_PS_FONTS[midFont] || !FONT_CACHE[midFont]) {
                    midFont = /^[\x00-\x7F\r\n]+$/.test(midSeg) ? bask : stKaiti;
                }
                pushSpan(spans, pos + pref, pos + pref + midLen, stMid, midFont);
            }
            if (suf > 0) {
                copyOrigSlice(spans, snap, origText, oPos + oLn.length - suf, oPos + oLn.length, pos + ln.length - suf, stKaiti, bask);
            }
        }
        if (li < lines.length - 1) {
            copyOrigSlice(spans, snap, origText, oPos + oLn.length, oPos + oLn.length + 1, pos + ln.length, stKaiti, bask);
        }
        pos += ln.length + 1;
        oPos += oLn.length + 1;
    }
    return spans;
}

function applyMissingGlyphFallbacks(spans, text) {
    if (!spans || spans.length === 0 || !text) return spans;
    var byFont = {};
    var hasAny = false;
    for (var fi = 0; fi < FONT_GLYPH_FALLBACKS.length; fi++) {
        var rule = FONT_GLYPH_FALLBACKS[fi];
        byFont[rule.fontPS] = {
            chars: rule.chars,
            fbFont: resolveFontPS(rule.fallbackCands)
        };
        hasAny = true;
    }
    if (!hasAny) return spans;

    var out = [];
    for (var i = 0; i < spans.length; i++) {
        var sp = spans[i];
        var ruleSpec = byFont[sp.font];
        if (!ruleSpec) {
            out.push(sp);
            continue;
        }
        var spEnd = Math.min(text.length, sp.to);
        var missChars = ruleSpec.chars;
        var hasMiss = false;
        for (var c = sp.from; c < spEnd; c++) {
            if (missChars.indexOf(text.charAt(c)) >= 0) {
                hasMiss = true;
                break;
            }
        }
        if (!hasMiss) {
            out.push(sp);
            continue;
        }

        var runStart = sp.from;
        var runIsMiss = (missChars.indexOf(text.charAt(sp.from)) >= 0);
        for (var k = sp.from + 1; k <= spEnd; k++) {
            var kMiss = (k < spEnd) ? (missChars.indexOf(text.charAt(k)) >= 0) : !runIsMiss;
            if (kMiss !== runIsMiss || k === spEnd) {
                var segEnd = (k === spEnd && sp.to > text.length && i === spans.length - 1) ? sp.to : k;
                var segSt = cloneRun(sp);
                if (runIsMiss) {
                    segSt.font = ruleSpec.fbFont;
                    segSt.mojiZume = 0.0;
                    segSt.hShiftEm = 0.0;
                }
                segSt.from = runStart;
                segSt.to = segEnd;
                out.push(segSt);
                runStart = k;
                runIsMiss = kMiss;
            }
        }
    }
    return out;
}

function spansAlreadyMatch(snap, spans, newText) {
    if (snap.txt !== newText) return false;
    if (snap.runs.length !== spans.length) return false;
    // Check if any run uses a missing font or differs from target font set
    for (var i = 0; i < snap.runs.length; i++) {
        var rf = snap.runs[i].font;
        if (MISSING_PS_FONTS[rf] || !FONT_CACHE[rf]) return false;
    }
    // Check exact per-position font/size/tsume/hShift match at boundaries
    for (var i = 0; i < spans.length; i++) {
        var sp = spans[i];
        if (sp.hShiftEm && Math.abs(sp.hShiftEm) > 0.0001) return false;
        var mid = Math.floor((sp.from + sp.to - 1) * 0.5);
        if (mid >= newText.length) continue;
        var origAtMid = pickStyleAt(snap, mid);
        if (origAtMid.font !== sp.font) return false;
        if (Math.abs((origAtMid.sizeVal || 0) - (sp.sizeVal || 0)) > 0.1) return false;
        if (Math.abs((origAtMid.tracking || 0) - (sp.tracking || 0)) > 1) return false;
        if (Math.abs((origAtMid.mojiZume || 0) - (sp.mojiZume || 0)) > 0.001) return false;
        if (Math.abs((origAtMid.hScale || 100.0) - (sp.hScale || 100.0)) > 0.1) return false;
        if (sp.baselineDir && origAtMid.baselineDir !== sp.baselineDir) return false;
        if (sp.autoKern && origAtMid.autoKern !== sp.autoKern) return false;
        if (sp.autoLeading === false) {
            if (origAtMid.autoLeading !== false) return false;
            var spLeadUnit = sp.leadingUnit || sp.sizeUnit || cID("#Pxl");
            if (origAtMid.leadingUnit !== spLeadUnit) return false;
            if (Math.abs((origAtMid.leadingVal || 0) - (sp.leadingVal || 0)) > 0.2) return false;
        }
    }
    return true;
}

function normalizeAutoKernForSpans(spans, allowExplicitManual) {
    if (!spans || spans.length === 0) return spans;
    for (var i = 0; i < spans.length; i++) {
        var sp = spans[i];
        if (!sp.autoKern || (!allowExplicitManual && sp.autoKern === "manual")) {
            sp.autoKern = "metricsKern";
        }
    }
    return spans;
}

function _findPhaseTextStyleOp(task, layerName, text, orientation) {
    if (!task || !task.layout_ops) return null;
    for (var i = 0; i < task.layout_ops.length; i++) {
        var op = task.layout_ops[i];
        if (!op || op.op !== "phase_text_style") continue;
        if (op.layer_name && layerName !== op.layer_name) continue;
        if (op.needle && text.indexOf(op.needle) < 0 && layerName.indexOf(op.needle) < 0) continue;
        if (op.orientation && orientation !== op.orientation) continue;
        return op;
    }
    return null;
}

function _applyDotTrackingSpans(spans, text, prevTrk, selfTrk) {
    if (!spans || spans.length === 0 || (!prevTrk && !selfTrk)) return spans;
    var out = [];
    var prevAdjustedIdx = -1;
    function _markPrevAdjusted(spRun, charIdx) {
        if (prevAdjustedIdx === charIdx) return;
        spRun.tracking = (spRun.tracking || 0) + prevTrk;
        spRun.nudgeDelta = (spRun.nudgeDelta || 0) + prevTrk;
        prevAdjustedIdx = charIdx;
    }
    for (var i = 0; i < spans.length; i++) {
        var sp = spans[i];
        var sub = text.substring(sp.from, sp.to);
        if (sub.indexOf(MIDDLE_DOT_CHAR) < 0) {
            if (prevTrk && sp.to < text.length && text.charAt(sp.to) === MIDDLE_DOT_CHAR && sp.from < sp.to && prevAdjustedIdx !== sp.to - 1) {
                var prevCh = text.charAt(sp.to - 1);
                if (prevCh !== "\r" && prevCh !== "\n") {
                    if (sp.to - sp.from > 1) {
                        var sHead = cloneRun(sp);
                        sHead.to = sp.to - 1;
                        out.push(sHead);
                    }
                    var sAdj = cloneRun(sp);
                    sAdj.from = sp.to - 1;
                    _markPrevAdjusted(sAdj, sp.to - 1);
                    out.push(sAdj);
                    continue;
                }
            }
            out.push(sp);
            continue;
        }
        var cur = sp.from;
        for (var ci = sp.from; ci < sp.to; ci++) {
            if (text.charAt(ci) !== MIDDLE_DOT_CHAR) continue;
            if (ci > cur) {
                if (prevTrk && text.charAt(ci - 1) !== "\r" && text.charAt(ci - 1) !== "\n" && prevAdjustedIdx !== ci - 1) {
                    if (ci - 1 > cur) {
                        var sPre = cloneRun(sp);
                        sPre.from = cur;
                        sPre.to = ci - 1;
                        out.push(sPre);
                    }
                    var sPrevCh = cloneRun(sp);
                    sPrevCh.from = ci - 1;
                    sPrevCh.to = ci;
                    _markPrevAdjusted(sPrevCh, ci - 1);
                    out.push(sPrevCh);
                } else {
                    var sMid = cloneRun(sp);
                    sMid.from = cur;
                    sMid.to = ci;
                    out.push(sMid);
                }
            } else if (prevTrk && ci === sp.from && out.length > 0 && prevAdjustedIdx !== ci - 1) {
                var lastOut = out[out.length - 1];
                var lch = text.charAt(ci - 1);
                if (lastOut.to === ci && lch !== "\r" && lch !== "\n") {
                    if (lastOut.to - lastOut.from > 1) {
                        var sSplit = cloneRun(lastOut);
                        sSplit.from = ci - 1;
                        _markPrevAdjusted(sSplit, ci - 1);
                        lastOut.to = ci - 1;
                        out.push(sSplit);
                    } else {
                        _markPrevAdjusted(lastOut, ci - 1);
                    }
                }
            }
            var sDot = cloneRun(sp);
            sDot.from = ci;
            sDot.to = ci + 1;
            if (selfTrk) {
                sDot.tracking = (sDot.tracking || 0) + selfTrk;
                sDot.nudgeDelta = (sDot.nudgeDelta || 0) + selfTrk;
            }
            out.push(sDot);
            cur = ci + 1;
        }
        if (cur < sp.to) {
            var sEnd = cloneRun(sp);
            sEnd.from = cur;
            out.push(sEnd);
        }
    }
    return out;
}

function isS3DraftIllustrationDialogue(imgName, text) {
    if (!/^S3_1[2-5]-Illustrations[12]\.jpg$/.test(imgName)) return false;
    var quoted = trimStr(text);
    return /^(?:「[^」]*」|『[^』]*』|（[^）]*）)$/.test(quoted);
}

function buildLayerSpans(task, layer, gp, origText, newText, snap, encFrameObj) {
    var series = task.series;
    var img = task.img_name;
    var lname = trimStr(layer.name);
    var isContents = endsWith(img, "Contents.jpg");
    var isDeputy = img.indexOf("Deputy_cover") >= 0;
    var isPhase = img.indexOf("Phase") >= 0;
    var isS624Illustration = startsWith(img, "S6_24.06.07-Illustrations");
    var preserveS6Contents = img === "S6_24.06.07-Contents.jpg" ||
        (img === "S6_22.06.10-Contents.jpg" && !/^\d{3}$/.test(trimStr(newText)));
    var isS6LargeCaption = img === "S6_24.06.07-Illustrations2.jpg" && lname === "异世界？！";
    var preserveS6Display = img === "S6_24.06.07-Illustrations2.jpg" && (lname === "Level 5" || isS6LargeCaption);
    var preserveS3Caption = img === "S3_11-Illustrations2.jpg" &&
        snap.orientation === "horizontal" && startsWith(trimStr(origText), "预料之外的三人前进着");

    // 1) Never alter protected Logo/Manga/PUA layers if unedited; if somehow edited preserve snap
    var hasProtectedFont = false;
    var isTargetCuteOverride = (img === "S3_02-Illustrations1.jpg" && lname === "操祈");
    for (var r = 0; r < snap.runs.length; r++) {
        var rFnt = snap.runs[r].font;
        var isS303PhaseFix = (startsWith(img, "S3_03-Phase") && rFnt === "FZLTCHJW--GB1-0");
        if (PROTECTED_FONTS[rFnt] && !isTargetCuteOverride && !isS303PhaseFix) {
            if (rFnt.indexOf("JOJOHOT") === 0) {
                var rSub = origText.substring(Math.max(0, snap.runs[r].from), Math.min(origText.length, snap.runs[r].to));
                if (/[^\s\r\n？！!?]/.test(rSub)) { hasProtectedFont = true; break; }
            } else {
                hasProtectedFont = true;
                break;
            }
        }
    }
    if (preserveS3Caption || preserveS6Contents || preserveS6Display ||
        task.skip_fonts || hasProtectedFont || isProtectedLayer(task, layer, gp, origText)) {
        if (newText === origText && !isS6LargeCaption) return null; // SKIP
        var keepSpans = [];
        for (var i = 0; i < snap.runs.length; i++) {
            var r0 = cloneRun(snap.runs[i]);
            if (img === "S6_22.06.10-Contents.jpg" && newText.charAt(r0.from) === "α") r0.baselineDir = "withStream";
            if (isS6LargeCaption && r0.tracking === -25) r0.tracking = 0;
            if (isS6LargeCaption && newText.substring(r0.from, r0.to) === "？！") r0.tracking = -150;
            if (i === snap.runs.length - 1) r0.to = newText.length + 1;
            if (r0.from < newText.length) keepSpans.push(r0);
        }
        return keepSpans;
    }

    var shSansR = resolveFontPS(["SourceHanSansCN-Regular"]);
    var shSansM = resolveFontPS(["SourceHanSansCN-Medium"]);
    var shSansB = resolveFontPS(["SourceHanSansCN-Bold"]);
    var shSerifR = resolveFontPS(["SourceHanSerifCN-Regular"]);
    var shSerifM = resolveFontPS(["SourceHanSerifCN-Medium", "SourceHanSerifCN-Regular"]);
    var shSerifS = resolveFontPS(["SourceHanSerifCN-SemiBold", "SourceHanSerifCN-Bold"]);
    var shSerifB = resolveFontPS(["SourceHanSerifCN-Bold"]);
    var shSerifH = resolveFontPS(["SourceHanSerifCN-Heavy", "SourceHanSerifCN-Bold"]);
    var didot = resolveFontPS(["Didot", "DidotLTStd-Roman", "BodoniModa-Regular", "GFSDidot-Regular"]);
    var itcGarIt = resolveFontPS(["ITCGaramondStd-LtIta", "ITCGaramondStd-BkIta", "GaramondPremrPro-It", "TimesNRSevenMTStd-Italic"]);
    var garIt = resolveFontPS(["GaramondPremrPro-It", "TimesNRSevenMTStd-Italic"]);
    var srcSans3MedIt = resolveFontPS(["SourceSans3Italic-MediumItalic", "SourceSans3Italic-SemiBoldItalic", "SourceSans3Italic-Italic", "Arial-ItalicMT"]);
    var timesIt = resolveFontPS(["TimesNRSevenMTStd-Italic", "TimesNewRomanPS-ItalicMT", "GaramondPremrPro-It"]);
    var bask = resolveFontPS(["Century", "BaskOldFace", "TimesNewRomanPSMT"]);
    var timesRom = resolveFontPS(["Century", "TimesNewRomanPSMT", "BaskOldFace"]);
    var zzabt = resolveFontPS(["FZFW-ZZABTMC--GB1-0", "SourceHanSerifCN-SemiBold"]);
    var oldMinB = resolveFontPS(["FZFW-ZhuZiAOldMin-B--GB1-0", "SourceHanSerifCN-SemiBold"]);
    var oldMinD = resolveFontPS(["FZFW-ZhuZiAOldMin-D--GB1-0", "SourceHanSerifCN-SemiBold"]);
    // Keep the original Garamond page numbers and upright Mincho titles on these contents pages.
    var keepS4TocFonts = series === "S4" && isContents;
    var s4AsciiFont = keepS4TocFonts ? oldMinB : shSansM;
    var minchoS = resolveFontPS(["FZFW-ZhuZiMinchoS-H--GB1-0", "SourceHanSerifCN-Bold"]);
    var guDianS = resolveFontPS(["FZFW-ZhuZiGuDianS-SMC--GB1-0", "SourceHanSerifCN-Regular"]);
    var tsukuL = resolveFontPS(["TsukuMinPro-L", "SourceHanSerifCN-Regular"]);
    // Use the name's own font for its only punctuation mark, the middle dot.
    var s4PunctFont = series === "S4" && snap.orientation === "vertical" &&
        newText === "芙兰达·塞维伦" ? oldMinB : tsukuL;
    var clearS4NameTracking = series === "S4" && snap.orientation === "vertical" &&
        arrHas(["麦野沉利", "绢旗最爱", "芙兰达·塞维伦", "泷壶理后", "华野超美", "木原脑干"], newText);
    var clearS4PunctTracking = img === "S4_05-Illustrations2.jpg" && newText === "「我还是更适合这边，麦野。」";
    // Use the same question-mark face for both single and paired punctuation.
    var s4TcyFont = series === "S4" && snap.orientation === "vertical" ? tsukuL : null;
    var ttMingW9 = resolveFontPS(["TTMingSongJ-W9-SemiBlack", "SourceHanSerifCN-Heavy"]);
    var stKaiti = resolveFontPS(["STKaiti", "KaiTi"]);

    var spans = [];

    // Use the same Latin face and keep Railgun clear of the two adjacent columns.
    if (img === "S6_24.06.07-Illustrations1.jpg" && (lname === "Mental Out" || lname === "Railgun")) {
        for (var ri = 0; ri < snap.runs.length; ri++) {
            var rubyRun = cloneRun(snap.runs[ri]);
            if (lname === "Railgun") {
                rubyRun.sizeVal = 24.5;
                rubyRun.tracking = 130;
            }
            pushSpan(spans, rubyRun.from, Math.min(rubyRun.to, newText.length), rubyRun, shSansM, false, "rotated");
        }
        return spans;
    }

    // CASE 0.5: S3 Deputy_cover Author Bar — swap missing Tensentype-MingSongJ-W9 -> TTMingSongJ-W9-SemiBlack preserving size/tracking/fx and widening line 2 leading on 2-line bars
    if (series === "S3" && isDeputy && newText.indexOf("镰池和马") >= 0 && newText.indexOf("灰村清孝") >= 0) {
        var s3AuthRuns = (snap.runs && snap.runs.length > 0) ? snap.runs : [pickStyleAt(snap, 0)];
        var s3NlIdx = newText.indexOf("\r");
        var s3Line2MaxSz = 0;
        var s3Line2Unit = cID("#Pnt");
        var s3TargetL2Lead = 0;
        if (s3NlIdx >= 0) {
            for (var s3li = 0; s3li < s3AuthRuns.length; s3li++) {
                var lr = s3AuthRuns[s3li];
                var lrS = Math.max(0, lr.from);
                var lrE = (s3li === s3AuthRuns.length - 1) ? newText.length : Math.min(newText.length, lr.to);
                if (lrE > s3NlIdx + 1 && lrS < newText.length && (lr.sizeVal || 0) > s3Line2MaxSz) {
                    s3Line2MaxSz = lr.sizeVal;
                    s3Line2Unit = lr.sizeUnit || cID("#Pnt");
                }
            }
            var s3LeadRatio = (typeof S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO === "number" && S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO > 1.0)
                ? S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO : 1.38;
            if (s3Line2MaxSz > 0) {
                s3TargetL2Lead = Math.round(s3Line2MaxSz * s3LeadRatio * 100.0) / 100.0;
            }
        }
        for (var s3ai = 0; s3ai < s3AuthRuns.length; s3ai++) {
            var ar = s3AuthRuns[s3ai];
            var arS = Math.max(0, ar.from);
            var arE = (s3ai === s3AuthRuns.length - 1) ? newText.length : Math.min(newText.length, ar.to);
            if (arE <= arS) continue;
            if (s3NlIdx >= 0 && s3TargetL2Lead > 0 && arE > s3NlIdx + 1) {
                var stL2 = cloneRun(ar);
                stL2.autoLeading = false;
                stL2.leadingUnit = stL2.sizeUnit || s3Line2Unit || cID("#Pnt");
                stL2.leadingVal = Math.max(stL2.leadingVal || 0, s3TargetL2Lead);
                if (arS < s3NlIdx + 1) {
                    pushSpan(spans, arS, s3NlIdx + 1, ar, ttMingW9);
                    pushSpan(spans, s3NlIdx + 1, arE, stL2, ttMingW9);
                } else {
                    pushSpan(spans, arS, arE, stL2, ttMingW9);
                }
            } else {
                pushSpan(spans, arS, arE, ar, ttMingW9);
            }
        }
    } else if (img === "S3_02-Illustrations1.jpg" && lname === "操祈") {
        var cuteF = resolveFontPS(["FZFW-HuanLeTi--GB1-0", "YouYuan", "SourceHanSansCN-Bold"]);
        var stCute = cloneRun(pickStyleAt(snap, 0));
        pushSpan(spans, 0, newText.length, stCute, cuteF);
    }
    // CASE 1: Merged S1/S2 TOC layer (lname == "目录") — pick distinct original run styles per segment within each line
    else if (isContents && (lname === "目录" || (series === "S1" && startsWith(lname, "c o n t e n t s")))) {
        if (series === "S1" && origText.split("\r").length === newText.split("\r").length) {
            spans = buildPreservedS1TocSpans(snap, origText, newText, stKaiti, bask);
        } else {
        var lines = newText.split("\r");
        var origLines = origText.split("\r");
        var pos = 0, oPos = 0;
        for (var li = 0; li < lines.length; li++) {
            var ln = lines[li];
            var oLn = (li < origLines.length) ? origLines[li] : "";
            var stDef = pickStyleAt(snap, Math.min(oPos, Math.max(0, origText.length - 1)));
            var hdrFont = (FONT_CACHE[stDef.font] && !MISSING_PS_FONTS[stDef.font]) ? stDef.font : timesRom;

            if (/c\s+o\s+n\s+t\s+e\s+n\s+t\s+s/i.test(ln)) {
                pushSpan(spans, pos, pos + ln.length, stDef, hdrFont);
            } else {
                var reToc = /^(\s*\d{1,3})?(\s*(?:序\s*章|第[一二三四五六七八九十百千〇零]+章|终\s*章)\s*)?(.*)$/;
                var reEng = /\s+([A-Za-z][A-Za-z0-9_.,'’"():?!&×≠∞…—=+\-~*\s]*)$/;

                // Resolve exact original offsets inside oLn so pageNum / chap / title / eng keep their own sizes/colors!
                var stNum = stDef, stChap = stDef, stTit = stDef, stEng = stDef;
                var oM = reToc.exec(oLn);
                if (oM) {
                    var oP1 = oM[1] || "", oP2 = oM[2] || "", oRest = oM[3] || "";
                    if (oP1.length > 0) {
                        var dOff = oP1.search(/\d/);
                        stNum = pickStyleAt(snap, oPos + (dOff >= 0 ? dOff : 0));
                    }
                    if (oP2.length > 0) {
                        var cOff = oP2.search(/\S/);
                        stChap = pickStyleAt(snap, oPos + oP1.length + (cOff >= 0 ? cOff : 0));
                    }
                    var oBaseRest = oPos + oP1.length + oP2.length;
                    var oEM = reEng.exec(oRest);
                    var tOff = oRest.search(/\S/);
                    var oTitPos = oBaseRest + (tOff >= 0 ? tOff : 0);
                    if (oEM && /[A-Za-z]{2,}/.test(oEM[1])) {
                        stTit = pickStyleAt(snap, oTitPos);
                        var eOff = oEM.index + (oEM[0].length - oEM[1].length);
                        stEng = pickStyleAt(snap, oBaseRest + eOff);
                    } else if (oRest.length > 0) {
                        stTit = pickStyleAt(snap, oTitPos);
                    }
                }

                var mLead = reToc.exec(ln);
                var p1 = mLead[1] || "";
                var p2 = mLead[2] || "";
                var rest = mLead[3] || "";
                var cur = pos;
                var tocChapFont = (series === "S1") ? stKaiti : ((series === "S2") ? shSerifB : shSerifR);
                var tocTitFont = (series === "S1") ? stKaiti : shSerifB;
                var tocEngKeepF = (FONT_CACHE[stEng.font] && !MISSING_PS_FONTS[stEng.font]) ? stEng.font : ((series === "S1") ? bask : timesIt);
                var tocEngFont = (series === "S1") ? tocEngKeepF : timesIt;
                var tocSymFont = (series === "S1") ? stKaiti : shSerifS;

                if (p1.length > 0) {
                    var numKeepF = (FONT_CACHE[stNum.font] && !MISSING_PS_FONTS[stNum.font]) ? stNum.font : timesRom;
                    pushSpan(spans, cur, cur + p1.length, stNum, numKeepF);
                    cur += p1.length;
                }
                if (p2.length > 0) {
                    var stChapUse = cloneRun(stChap);
                    if (series === "S2") {
                        stChapUse.autoKern = "manual";
                        stChapUse.mojiZume = 0.0;
                        stChapUse.tracking = 0;
                        stChapUse.hScale = 100.0;
                        stChapUse.vScale = 100.0;
                    }
                    pushSpan(spans, cur, cur + p2.length, stChapUse, tocChapFont, false);
                    cur += p2.length;
                }
                var mEng = reEng.exec(rest);
                var stTitUse = cloneRun(stTit);
                if (series === "S2") {
                    stTitUse.autoKern = "manual";
                    stTitUse.mojiZume = 0.0;
                    stTitUse.tracking = 0;
                    stTitUse.hScale = 100.0;
                    stTitUse.vScale = 100.0;
                }
                if (mEng && /[A-Za-z]{2,}/.test(mEng[1])) {
                    var cnPartLen = mEng.index;
                    var spGapLen = mEng[0].length - mEng[1].length;
                    if (cnPartLen + spGapLen > 0) {
                        pushSpan(spans, cur, cur + cnPartLen + spGapLen, stTitUse, tocTitFont, false);
                        cur += cnPartLen + spGapLen;
                    }
                    var subTxt = mEng[1];
                    var reSym = /[×≠∞…—？！]+/g;
                    var sLast = 0, ms;
                    while ((ms = reSym.exec(subTxt)) !== null) {
                        if (ms.index > sLast) pushSpan(spans, cur + sLast, cur + ms.index, stEng, tocEngFont);
                        pushSpan(spans, cur + ms.index, cur + ms.index + ms[0].length, stEng, tocSymFont);
                        sLast = ms.index + ms[0].length;
                    }
                    if (sLast < subTxt.length) pushSpan(spans, cur + sLast, cur + subTxt.length, stEng, tocEngFont);
                } else if (rest.length > 0) {
                    pushSpan(spans, cur, cur + rest.length, stTitUse, tocTitFont, false);
                }
            }
            pos += ln.length + (li < lines.length - 1 ? 1 : 0);
            oPos += oLn.length + (li < origLines.length - 1 ? 1 : 0);
        }
        }
    }
    // CASE 2: Split TOC Page Numbers
    else if (isContents && (lname === "页码" || lname === "页码2" || arrHas(gp, "页码") || /^\d{1,3}(\s+\d{1,3})*$/.test(trimStr(newText)))) {
        // Preserve the original paired number layers and their old-style figures.
        if (keepS4TocFonts && newText === origText) return null;
        var numFont = (img.indexOf("S6_22") >= 0) ? garIt : didot;
        if (series === "S3") numFont = /^S3_0[1-7]-/.test(img) ? itcGarIt : timesIt;
        if (keepS4TocFonts) numFont = resolveFontPS(["GaramondPremrPro", didot]);
        var pLines = newText.split("\r");
        var oPLines = origText.split("\r");
        if (pLines.length === oPLines.length && pLines.length > 1) {
            var posP = 0, oPosP = 0;
            for (var pLi = 0; pLi < pLines.length; pLi++) {
                var pLn = pLines[pLi];
                var oPLn = oPLines[pLi];
                var oPSamp = oPosP;
                var pFirstNs = oPLn.search(/\S/);
                if (pFirstNs >= 0) oPSamp = oPosP + pFirstNs;
                var stPLn = cloneRun(pickStyleAt(snap, Math.min(oPSamp, Math.max(0, origText.length - 1))));
                if (img === "S2_09-Contents.jpg") {
                    if (pLi === 3) { stPLn.autoLeading = false; stPLn.leadingVal = 80.0; }
                    else if (pLi === 4) { stPLn.autoLeading = false; stPLn.leadingVal = 112.17151; }
                }
                pushSpan(spans, posP, posP + pLn.length, stPLn, numFont);
                if (pLi < pLines.length - 1) {
                    var stPCr = cloneRun(pickStyleAt(snap, Math.min(oPosP + oPLn.length, Math.max(0, origText.length - 1))));
                    if (img === "S2_09-Contents.jpg") {
                        if (pLi === 3) { stPCr.autoLeading = false; stPCr.leadingVal = 80.0; }
                        else if (pLi === 4) { stPCr.autoLeading = false; stPCr.leadingVal = 112.17151; }
                    }
                    pushSpan(spans, posP + pLn.length, posP + pLn.length + 1, stPCr, numFont);
                }
                posP += pLn.length + 1;
                oPosP += oPLn.length + 1;
            }
        } else {
            var st0 = pickStyleAt(snap, 0);
            pushSpan(spans, 0, newText.length, st0, numFont);
        }
    }
    // CASE 3: Split TOC English Subtitles
    else if (isContents && (lname === "小标题" || (lname !== "章节" && lname !== "章节2" && lname !== "章节名" && !arrHas(gp, "章节") && !arrHas(gp, "章节名") && /^[A-Za-z0-9_.,'‘’"“”「」():?!&\/×≠∞∴…—\-\r ]+$/.test(newText) && /[A-Za-z]{3,}/.test(newText)))) {
        // This is a chapter title in the Japanese artwork, with the original upright style.
        if (img === "S4_02-Contents.jpg" && newText === "LEVEL5_VS._LITTLE_HONEY_QUEEN." && newText === origText) return null;
        var engF = (series === "S3") ? srcSans3MedIt : ((series === "S5" || img.indexOf("S6_22") >= 0) ? garIt : ((series === "S2") ? didot : timesIt));
        var subEngBold = (series === "S2") ? true : ((series === "S3") ? false : null);
        var subCjkBold = (series === "S2" || series === "S3") ? false : null;
        var subSymF = (series === "S3") ? shSansM : shSerifS;
        var normS2Sub = (series === "S2" && img !== "S2_10-Contents.jpg" && img !== "S2_11-Contents.jpg");
        var docHSub = (app.activeDocument.height.as("px") || 1600.0) / 1600.0;
        var mScSub = (snap.matScale && snap.matScale > 0.05) ? snap.matScale : 1.0;
        var docResSub = (app.activeDocument.resolution > 0) ? app.activeDocument.resolution : 72.0;
        var _applyS2SubSize = function (stObj) {
            if (!normS2Sub || !stObj) return;
            var u = stObj.sizeUnit || cID("#Pnt");
            var ptPerPx = (u === cID("#Pnt")) ? (72.0 / docResSub) : 1.0;
            stObj.sizeUnit = u;
            stObj.sizeVal = ((37.5 * docHSub) / mScSub) * ptPerPx;
        };
        var reSub = /[×≠∞∴…—？！「」『』（）\u3040-\u30FF\u4E00-\u9FFF]+/g;
        var nLinesSub = newText.split("\r");
        var oLinesSub = origText.split("\r");
        if (nLinesSub.length === oLinesSub.length) {
            var posSub = 0, oPosSub = 0;
            for (var sLi = 0; sLi < nLinesSub.length; sLi++) {
                var sLn = nLinesSub[sLi];
                var oSLn = oLinesSub[sLi];
                var oSampleOff = oPosSub;
                var firstNs = oSLn.search(/\S/);
                if (firstNs >= 0) oSampleOff = oPosSub + firstNs;
                var stLn = cloneRun(pickStyleAt(snap, Math.min(oSampleOff, Math.max(0, origText.length - 1))));
                _applyS2SubSize(stLn);
                if (img === "S2_09-Contents.jpg") {
                    if (sLi === 3) { stLn.autoLeading = false; stLn.leadingVal = 80.0; }
                    else if (sLi === 4) { stLn.autoLeading = false; stLn.leadingVal = 112.17151; }
                }
                reSub.lastIndex = 0;
                var lastSL = 0, mSL;
                while ((mSL = reSub.exec(sLn)) !== null) {
                    if (mSL.index > lastSL) pushSpan(spans, posSub + lastSL, posSub + mSL.index, stLn, engF, subEngBold);
                    pushSpan(spans, posSub + mSL.index, posSub + mSL.index + mSL[0].length, stLn, subSymF, subCjkBold);
                    lastSL = mSL.index + mSL[0].length;
                }
                if (lastSL < sLn.length) pushSpan(spans, posSub + lastSL, posSub + sLn.length, stLn, engF, subEngBold);
                if (sLi < nLinesSub.length - 1) {
                    var stCr = cloneRun(pickStyleAt(snap, Math.min(oPosSub + oSLn.length, Math.max(0, origText.length - 1))));
                    _applyS2SubSize(stCr);
                    if (img === "S2_09-Contents.jpg") {
                        if (sLi === 3) { stCr.autoLeading = false; stCr.leadingVal = 80.0; }
                        else if (sLi === 4) { stCr.autoLeading = false; stCr.leadingVal = 112.17151; }
                    }
                    pushSpan(spans, posSub + sLn.length, posSub + sLn.length + 1, stCr, engF, subEngBold);
                }
                posSub += sLn.length + 1;
                oPosSub += oSLn.length + 1;
            }
        } else {
            var stSub = cloneRun(pickStyleAt(snap, 0));
            _applyS2SubSize(stSub);
            var lastS = 0, mS;
            while ((mS = reSub.exec(newText)) !== null) {
                if (mS.index > lastS) pushSpan(spans, lastS, mS.index, stSub, engF, subEngBold);
                pushSpan(spans, mS.index, mS.index + mS[0].length, stSub, subSymF, subCjkBold);
                lastS = mS.index + mS[0].length;
            }
            if (lastS < newText.length) pushSpan(spans, lastS, newText.length, stSub, engF, subEngBold);
        }
    }
    // CASE 3.5: S2_09 vertical ellipsis dividers & S2_10 map place labels
    else if (img === "S2_09-Contents.jpg" && trimStr(newText) === "···") {
        var stDots = cloneRun(pickStyleAt(snap, 0));
        var docResDots = 72.0;
        try { if (app.activeDocument && app.activeDocument.resolution > 0) docResDots = app.activeDocument.resolution; } catch (eDRes) {}
        stDots.sizeVal = (stDots.sizeUnit === cID("#Pnt") && docResDots > 0) ? (22.0 * (72.0 / docResDots)) : 22.0;
        stDots.syntheticBold = false;
        stDots.tracking = 0;
        stDots.autoKern = "metricsKern";
        pushSpan(spans, 0, newText.length, stDots, shSansR, false);
    }
    else if (img === "S2_10-Contents.jpg" && arrHas(["约灵", "伊埃斯科城堡", "奥尔堡", "斯图林", "比隆", "弗雷德里西亚", "欧登塞", "丹麦"], trimStr(newText))) {
        var stMapLbl = cloneRun(pickStyleAt(snap, 0));
        stMapLbl.syntheticBold = false;
        pushSpan(spans, 0, newText.length, stMapLbl, minchoS, false);
    }
    // CASE 4: Split TOC Chapter Headers / Titles
    else if (isContents && (lname === "章节" || lname === "章节2" || lname === "章节名" || arrHas(gp, "章节") || arrHas(gp, "章节名") || /(序\s*章|第[一二三四五六七八九十百千〇零nｎ]+章|终\s*章)/.test(newText) || (series === "S3" && snap.orientation === "horizontal" && newText.indexOf("\r") > 0 && /[\u4e00-\u9fff]/.test(newText)))) {
        var stCh = pickStyleAt(snap, 0);
        var linesCh = newText.split("\r");
        var origLinesCh = origText.split("\r");
        var posCh = 0;
        var oPosCh = 0;
        if (series === "S3" && origLinesCh.length === linesCh.length + 1 && trimStr(origLinesCh[0]) === "") {
            var firstCrCh = origText.indexOf("\r");
            if (firstCrCh >= 0) {
                oPosCh = firstCrCh + 1;
                origLinesCh = origLinesCh.slice(1);
            }
        }
        var titleFont = (series === "S3") ? shSerifH : ((series === "S4") ? oldMinB : shSerifB);
        var codeFont = (series === "S3" || series === "S2") ? shSerifB : ((series === "S4") ? oldMinB : shSerifR);
        var gapFont = (series === "S2" || series === "S3") ? shSansR : codeFont;
        var reTocChLine = /^(\s*)(\d{1,3})?(\s*)(序\s*章|第[一二三四五六七八九十百千〇零nｎ]+章|终\s*章)(\s*)(.*)$/;
        for (var cIdx = 0; cIdx < linesCh.length; cIdx++) {
            var cln = linesCh[cIdx];
            var oCln = (cIdx < origLinesCh.length) ? origLinesCh[cIdx] : "";
            var oLineStart = Math.min(oPosCh, Math.max(0, origText.length - 1));
            var stLead = pickStyleAt(snap, oLineStart);
            var stLine = stLead;
            var stGap = stLine;
            var stTitOrig = stLine;
            var oMCh = reTocChLine.exec(oCln);
            if (oMCh) {
                var oOffLeadNum = oLineStart + (oMCh[1] ? oMCh[1].length : 0);
                var oOffNumEnd = oOffLeadNum + (oMCh[2] ? oMCh[2].length : 0);
                var oOffChap = oOffNumEnd + (oMCh[3] ? oMCh[3].length : 0);
                var oOffGap = oOffChap + (oMCh[4] ? oMCh[4].length : 0);
                var oOffTit = oOffGap + (oMCh[5] ? oMCh[5].length : 0);
                if (oMCh[2] && oMCh[2].length > 0) {
                    stLead = pickStyleAt(snap, Math.min(oOffLeadNum, Math.max(0, origText.length - 1)));
                } else if (oMCh[1] && oMCh[1].length > 0) {
                    stLead = pickStyleAt(snap, Math.min(oLineStart, Math.max(0, origText.length - 1)));
                }
                stLine = pickStyleAt(snap, Math.min(oOffChap, Math.max(0, origText.length - 1)));
                if (oMCh[5] && oMCh[5].length > 0) {
                    stGap = pickStyleAt(snap, Math.min(oOffGap, Math.max(0, origText.length - 1)));
                } else {
                    stGap = stLine;
                }
                if (oMCh[6] && oMCh[6].length > 0) {
                    var tSubNs = oMCh[6].search(/\S/);
                    stTitOrig = pickStyleAt(snap, Math.min(oOffTit + (tSubNs >= 0 ? tSubNs : 0), Math.max(0, origText.length - 1)));
                } else {
                    stTitOrig = stLine;
                }
            } else if (oCln.length > 0) {
                var oFirstNs = oCln.search(/\S/);
                if (oFirstNs >= 0) {
                    stLine = pickStyleAt(snap, Math.min(oPosCh + oFirstNs, Math.max(0, origText.length - 1)));
                    stTitOrig = stLine;
                }
            }
            var mChPre = reTocChLine.exec(cln);
            if (mChPre) {
                var leadSpaceLen = (mChPre[1] || "").length;
                var leadNumLen = (mChPre[2] || "").length;
                var afterNumSpLen = (mChPre[3] || "").length;
                var chapTokenLen = (mChPre[4] || "").length;
                var gapLen = (mChPre[5] || "").length;
                var titStr = mChPre[6] || "";
                var hdrOnlyFont = (titStr.length === 0 && series !== "S3" && series !== "S4") ? shSerifB : codeFont;
                var curCh = posCh;
                if (leadSpaceLen + leadNumLen + afterNumSpLen > 0) {
                    var leadKeepF = (series === "S2") ? didot : ((FONT_CACHE[stLead.font] && !MISSING_PS_FONTS[stLead.font]) ? stLead.font : codeFont);
                    pushSpan(spans, curCh, curCh + leadSpaceLen + leadNumLen + afterNumSpLen, stLead, leadKeepF, false);
                    curCh += leadSpaceLen + leadNumLen + afterNumSpLen;
                }
                var stLineUse = cloneRun(stLine);
                var stGapUse = cloneRun(stGap);
                if (series === "S2" || series === "S3") {
                    stLineUse.autoKern = "manual";
                    stLineUse.mojiZume = 0.0;
                    stLineUse.tracking = 0;
                    stLineUse.hScale = 100.0;
                    stLineUse.vScale = 100.0;
                }
                if (series === "S3") {
                    stGapUse.autoKern = "manual";
                    stGapUse.mojiZume = 0.0;
                    stGapUse.tracking = 0;
                }
                if (img === "S2_09-Contents.jpg") {
                    if (cIdx === 4) {
                        stLineUse.autoLeading = false; stLineUse.leadingVal = 80.0;
                        stGapUse.autoLeading = false; stGapUse.leadingVal = 80.0;
                    } else if (cIdx === 5) {
                        stLineUse.autoLeading = false; stLineUse.leadingVal = 112.17151;
                        stGapUse.autoLeading = false; stGapUse.leadingVal = 112.17151;
                    }
                }
                if (chapTokenLen > 0) {
                    pushSpan(spans, curCh, curCh + chapTokenLen, stLineUse, hdrOnlyFont, false);
                    curCh += chapTokenLen;
                }
                if (gapLen > 0) {
                    pushSpan(spans, curCh, curCh + gapLen, stGapUse, gapFont, false);
                    curCh += gapLen;
                }
                if (titStr.length > 0) {
                    var stT = cloneRun(oMCh ? stTitOrig : stLine);
                    if (series === "S2") {
                        stT.autoKern = "manual";
                        stT.mojiZume = 0.0;
                        stT.tracking = 0;
                        stT.hScale = 100.0;
                        stT.vScale = 100.0;
                    }
                    if (img === "S2_09-Contents.jpg") {
                        if (cIdx === 4) { stT.autoLeading = false; stT.leadingVal = 80.0; }
                        else if (cIdx === 5) { stT.autoLeading = false; stT.leadingVal = 112.17151; }
                    }
                    if (series === "S4") {
                        appendVerticalMixedSpans(spans, newText, curCh, posCh + cln.length, stT, titleFont, tsukuL, titleFont, snap.orientation, false);
                    } else {
                        pushSpan(spans, curCh, posCh + cln.length, stT, titleFont, false);
                    }
                }
            } else {
                var stElse = cloneRun(stLine);
                if (series === "S2" && /\S/.test(cln)) {
                    stElse.autoKern = "manual";
                    stElse.mojiZume = 0.0;
                    stElse.tracking = 0;
                    stElse.hScale = 100.0;
                    stElse.vScale = 100.0;
                }
                if (img === "S2_22-Contents.jpg" && cln.indexOf("的男子人生") >= 0) {
                    stElse.autoLeading = false;
                    stElse.leadingVal = Math.round(stElse.sizeVal * 1.32 * 10.0) / 10.0;
                } else if (img === "S2_10-Contents.jpg" && cIdx >= 1) {
                    stElse.autoLeading = false;
                    stElse.leadingVal = Math.round(stElse.sizeVal * 1.375 * 10.0) / 10.0;
                }
                if (series === "S4") {
                    appendVerticalMixedSpans(spans, newText, posCh, posCh + cln.length, stElse, titleFont, tsukuL, titleFont, snap.orientation, false);
                } else {
                    pushSpan(spans, posCh, posCh + cln.length, stElse, titleFont, false);
                }
            }
            posCh += cln.length;
            oPosCh += oCln.length;
            if (cIdx < linesCh.length - 1) posCh += 1;
            if (cIdx < origLinesCh.length - 1) oPosCh += 1;
        }
    }
    // CASE 5: S1_18 Diagonal Chapter Ribbons
    else if (startsWith(img, "S1_18-") && /^第[一二三四五六七八九十]+章/.test(newText)) {
        var stRib = pickStyleAt(snap, 0);
        var ribKeepF = (FONT_CACHE[stRib.font] && !MISSING_PS_FONTS[stRib.font]) ? stRib.font : stKaiti;
        var nlRib = newText.indexOf("\r");
        if (nlRib > 0) {
            pushSpan(spans, 0, nlRib, stRib, ribKeepF);
            var origNlRib = origText.indexOf("\r");
            var stDate = (origNlRib >= 0) ? pickStyleAt(snap, origNlRib + 1) : stRib;
            var dateKeepF = (FONT_CACHE[stDate.font] && !MISSING_PS_FONTS[stDate.font]) ? stDate.font : ribKeepF;
            pushSpan(spans, nlRib, newText.length, stDate, dateKeepF);
        } else {
            pushSpan(spans, 0, newText.length, stRib, ribKeepF);
        }
    }
    // CASE 6: Phase Diagrams (S1_16-Phase1..5 org charts vs S2_04-Phase Cards)
    else if (isPhase) {
        var stP0 = pickStyleAt(snap, 0);
        if (startsWith(img, "S1_16-Phase")) {
            var dfZongYi = resolveFontPS(["DFZongYiGB-W7", "DFZongYiGB-W9", "SourceHanSansCN-Bold"]);
            var stPh = cloneRun(stP0);
            stPh.sizeUnit = cID("#Pxl");
            stPh.hScale = 100.0;
            stPh.vScale = 100.0;
            stPh.tracking = 0;
            stPh.syntheticBold = false;
            stPh.syntheticItalic = false;
            stPh.mojiZume = 0.0;
            var phTrim = trimStr(newText);
            var isPhOrgHdr = (phTrim === "集团" || phTrim === "学校" || phTrim === "道具" || phTrim === "人员" || phTrim === "区块" || phTrim === "龙");
            if (isPhOrgHdr) {
                stPh.sizeVal = 29.0;
                if (newText.length === 2) {
                    pushSpan(spans, 0, 1, stPh, dfZongYi, false, null, 240);
                    pushSpan(spans, 1, 2, stPh, dfZongYi, false, null, 0);
                } else {
                    pushSpan(spans, 0, newText.length, stPh, dfZongYi, false, null, 0);
                }
            } else if (phTrim.toUpperCase() === "UNKNOWN") {
                stPh.sizeVal = 22.0;
                if (newText.length > 1) {
                    pushSpan(spans, 0, newText.length - 1, stPh, dfZongYi, false, null, 135);
                    pushSpan(spans, newText.length - 1, newText.length, stPh, dfZongYi, false, null, 0);
                } else {
                    pushSpan(spans, 0, newText.length, stPh, dfZongYi, false, null, 0);
                }
            } else {
                var nameSize = 22.0;
                stPh.sizeVal = nameSize;
                var parenIdx = newText.indexOf("（");
                if (parenIdx < 0) parenIdx = newText.indexOf("(");
                if (parenIdx > 0) {
                    if (parenIdx > 1) pushSpan(spans, 0, parenIdx - 1, stPh, dfZongYi, false, null, 0);
                    pushSpan(spans, parenIdx - 1, parenIdx, stPh, dfZongYi, false, null, -70);
                    var subPart = newText.substring(parenIdx);
                    var subSize = (subPart.indexOf("首领") >= 0) ? (nameSize * 0.74) : (nameSize * 0.88);
                    for (var pi = parenIdx; pi < newText.length; pi++) {
                        var chP = newText.charAt(pi);
                        var stSub = cloneRun(stPh);
                        stSub.sizeVal = subSize;
                        stSub.mojiZume = (chP === "（" || chP === "）") ? 0.45 : 0.0;
                        pushSpan(spans, pi, pi + 1, stSub, dfZongYi, false, null, 0);
                    }
                } else {
                    pushSpan(spans, 0, newText.length, stPh, dfZongYi, false, null, 0);
                }
            }
        } else if (startsWith(img, "S3_03-Phase")) {
            var phStyleOp = _findPhaseTextStyleOp(task, lname, newText, snap.orientation);
            var stPh3 = cloneRun(stP0);
            stPh3.syntheticBold = false;
            if (phStyleOp) {
                if (phStyleOp.size_scale > 0) {
                    stPh3.sizeVal = stPh3.sizeVal * phStyleOp.size_scale;
                }
                if (!stPh3.autoLeading && stPh3.leadingVal > 0 && (phStyleOp.lead_scale || phStyleOp.size_scale)) {
                    stPh3.leadingVal = stPh3.leadingVal * (phStyleOp.lead_scale || phStyleOp.size_scale);
                }
            }
            var ph3NeedSans = (stP0.font === "FZLTCHJW--GB1-0" || !!MISSING_PS_FONTS[stP0.font] || !FONT_CACHE[stP0.font]);
            var ph3Font = ph3NeedSans ? shSansB : shSerifB;
            pushVerticalSmartSpans(spans, newText, 0, newText.length, stPh3, ph3Font, false, snap.orientation, ph3Font);
            if (phStyleOp && (phStyleOp.dot_prev_trk || phStyleOp.dot_self_trk)) {
                spans = _applyDotTrackingSpans(spans, newText, phStyleOp.dot_prev_trk || 0, phStyleOp.dot_self_trk || 0);
            }
        } else {
            var nlNew = newText.indexOf("\r");
            var nlOrig = origText.indexOf("\r");
            if (nlNew > 0) {
                pushVerticalSmartSpans(spans, newText, 0, nlNew, stP0, shSansR, false, snap.orientation, shSansR);
                var stP1 = (nlOrig >= 0 && nlOrig + 1 < origText.length) ? pickStyleAt(snap, nlOrig + 1) : stP0;
                pushVerticalSmartSpans(spans, newText, nlNew, newText.length, stP1, shSansB, false, snap.orientation, shSansB);
            } else {
                var soloPhaseF = (trimStr(newText) === "头盔男") ? shSansR : shSansB;
                pushVerticalSmartSpans(spans, newText, 0, newText.length, stP0, soloPhaseF, false, snap.orientation, soloPhaseF);
            }
        }
    }
    // CASE 7: Deputy_cover Long Glossary Blurps (incl. S2_09-Contents & S2_10-Deputy_cover title)
    else if (
        (isDeputy && lname !== "正文" && newText.length > 60) ||
        (series === "S3" && isDeputy && arrHas(gp, "介绍")) ||
        (img === "S2_09-Contents.jpg" && newText.length > 60) ||
        (img === "S2_10-Deputy_cover.jpg" && trimStr(newText) === "「密米尔之泉」")
    ) {
        var nlDNew = newText.indexOf("\r");
        var nlDOrig = origText.indexOf("\r");
        var stD0 = pickStyleAt(snap, 0);
        if (series === "S3") {
            if (nlDNew > 0 && nlDNew <= 40) {
                pushSpan(spans, 0, nlDNew, stD0, ttMingW9, false);
                var stS3D1 = (nlDOrig >= 0 && nlDOrig + 1 < origText.length) ? pickStyleAt(snap, nlDOrig + 1) : stD0;
                pushSpan(spans, nlDNew, newText.length, stS3D1, shSansB, false);
            } else if (newText.length <= 20 && nlDNew < 0) {
                pushSpan(spans, 0, newText.length, stD0, ttMingW9, false);
            } else {
                pushSpan(spans, 0, newText.length, stD0, shSansB, false);
            }
        } else {
            var depTitFont = (series === "S1") ? shSerifM : shSerifB;
            var depBodyFont = (series === "S2") ? shSansM : shSerifR;
            if (nlDNew > 0 && nlDNew <= 40) {
                var line1 = newText.substring(0, nlDNew);
                var subIdx = line1.indexOf("（");
                if (subIdx < 0) subIdx = line1.indexOf("(");
                if (subIdx > 0 && line1.charAt(subIdx - 1) === "】") {
                    pushSpan(spans, 0, subIdx, stD0, depTitFont, false);
                    var stSub = cloneRun(stD0);
                    stSub.sizeVal = Math.max(16, Math.round(stD0.sizeVal * 0.72));
                    stSub.tracking = 0;
                    pushSpan(spans, subIdx, nlDNew, stSub, depBodyFont, false);
                } else {
                    pushSpan(spans, 0, nlDNew, stD0, depTitFont, false);
                }
                var stD1 = (nlDOrig >= 0 && nlDOrig + 1 < origText.length) ? pickStyleAt(snap, nlDOrig + 1) : stD0;
                pushSpan(spans, nlDNew, newText.length, stD1, depBodyFont, false);
            } else {
                pushSpan(spans, 0, newText.length, stD0, depBodyFont, false);
            }
        }
    }
    // CASE 7.5: S1_19 St. George & Dragon Storybook Narration (must run BEFORE CASE 8 due to "——" inside story prose)
    else if (img === "S1_19-Illustrations1.jpg" || img === "S1_19-Illustrations2.jpg") {
        var stStory = cloneRun(pickStyleAt(snap, 0));
        var storyUnit = stStory.sizeUnit || cID("#Pnt");
        var storyPtPerPx = (storyUnit === cID("#Pnt") && app.activeDocument.resolution > 0) ? (72.0 / app.activeDocument.resolution) : 1.0;
        stStory.sizeUnit = storyUnit;
        stStory.sizeVal = 45.83 * storyPtPerPx;
        // Compensate STKAITI.TTF's tall 1.301em vertical advance (hhea asc=986, desc=-315) back to ~1.00em pitch.
        stStory.tracking = -300;
        stStory.syntheticBold = false;
        stStory.syntheticItalic = false;
        pushVerticalSmartSpans(spans, newText, 0, newText.length, stStory, stKaiti, false, "vertical", stKaiti);
    }
    // Keep both dashes in the same vertical font run as the closing narration.
    else if (img === "S6_24.06.07-Illustrations1.jpg" && startsWith(newText, "学园都市的名门，")) {
        var narration = pickStyleAt(snap, 0);
        narration.tracking = 0;
        var closingLine = newText.lastIndexOf("\r", newText.indexOf("——")) + 1;
        appendVerticalMixedSpans(spans, newText, 0, closingLine, narration, oldMinD, tsukuL, shSansM, snap.orientation, false);
        pushSpan(spans, closingLine, newText.length, narration, oldMinD, false, "rotated");
    }
    // CASE 8: Character Intro Boxes ("——" / 名称 / 名字 / 称呼 / 中 / S1_18 Boxes / S3 Black Boxes)
    else if (
        !isS624Illustration && img !== "S2_18-Illustrations2.jpg" && (
            (newText.indexOf("——") > 0 && lname !== "正文" && lname !== "右" && !startsWith(lname, "右 ") && !startsWith(trimStr(newText), "「") && !startsWith(trimStr(newText), "『") && !startsWith(trimStr(newText), "（")) ||
            lname === "名称" || lname === "名字" || lname === "左" || startsWith(lname, "左 ") || lname === "下" || startsWith(lname, "下 ") ||
            lname === "称呼" || lname === "中" || startsWith(lname, "中 ") ||
            (img === "S2_23-Illustrations2.jpg" && (lname === "【龙】" || lname.indexOf("地底") >= 0)) ||
            (startsWith(img, "S1_18-") && !/^第[一二三四五六七八九十]+章/.test(newText) && !/^\d{2,3}$/.test(trimStr(newText))) ||
            (img === "S3_06-Contents.jpg" && lname.indexOf("桥架结社") >= 0) ||
            (series === "S3" && !isS3DraftIllustrationDialogue(img, newText) && (
                (encFrameObj && encFrameObj.layer && encFrameObj.layer.kind === LayerKind.SOLIDFILL &&
                    (startsWith(trimStr(encFrameObj.layer.name), "矩形") || trimStr(encFrameObj.layer.name) === "框" || startsWith(trimStr(encFrameObj.layer.name), "框 "))) ||
                (snap.runs && snap.runs.length > 0 && (snap.runs[0].font === "HYb2gj" || snap.runs[0].font === "HYCuYuanS"))
            ))
        )
    ) {
        var boxPreF = (series === "S4") ? oldMinB : ((img.indexOf("S6_24") >= 0) ? oldMinD : ((series === "S2") ? shSansB : shSansR));
        var boxBodyF = (series === "S4") ? oldMinB : ((img.indexOf("S6_24") >= 0) ? oldMinD : ((series === "S2") ? shSansB : shSansM));
        var boxNameF = (series === "S1") ? ttMingW9 : ((series === "S2") ? minchoS : ((series === "S4") ? oldMinB : ((img.indexOf("S6_24") >= 0) ? oldMinD : shSansB)));
        var docHNorm = (app.activeDocument.height.as("px") || 1600.0) / 1600.0;
        var s2MatScale = (snap.matScale && snap.matScale > 0.05) ? snap.matScale : 1.0;

        var dashNew = newText.indexOf("——");
        if (series === "S3" && dashNew < 0) {
            var stS3Box = cloneRun(pickStyleAt(snap, 0));
            var s3BUnit = stS3Box.sizeUnit || cID("#Pnt");
            var s3PtPerPx = (s3BUnit === cID("#Pnt") && app.activeDocument.resolution > 0) ? (72.0 / app.activeDocument.resolution) : 1.0;
            var s3OldSz = stS3Box.sizeVal || 1.0;
            var s3NewSz = ((30.0 * docHNorm) / s2MatScale) * s3PtPerPx;
            if (!stS3Box.autoLeading && stS3Box.leadingVal > 0) {
                stS3Box.leadingVal = Math.max(s3NewSz * 1.25, stS3Box.leadingVal * (s3NewSz / s3OldSz));
            } else {
                stS3Box.autoLeading = false;
                stS3Box.leadingVal = s3NewSz * 1.32;
                stS3Box.leadingUnit = s3BUnit;
            }
            stS3Box.sizeUnit = s3BUnit;
            stS3Box.sizeVal = s3NewSz;
            stS3Box.tracking = 0;
            stS3Box.baselineShift = 0;
            stS3Box.syntheticBold = false;
            pushVerticalSmartWithGlossSpans(spans, newText, 0, newText.length, stS3Box, shSansB, false, snap.orientation, shSansB);
        } else if (dashNew > 0 && lname !== "正文" && lname !== "右" && !(series === "S2" && (lname === "称呼" || lname === "中" || startsWith(lname, "中 ")))) {
            var dashOrig = origText.indexOf("——");
            var stPre = pickStyleAt(snap, 0);
            var stNam = (dashOrig > 0 && dashOrig + 2 < origText.length) ? pickStyleAt(snap, dashOrig + 2) : stPre;
            pushVerticalSmartWithGlossSpans(spans, newText, 0, dashNew, stPre, boxPreF, false, snap.orientation, boxPreF);
            if ((stPre.tracking || 0) > 0) {
                pushSpan(spans, dashNew, dashNew + 1, stPre, boxPreF, false, (snap.orientation === "vertical") ? "rotated" : null, -10);
                pushSpan(spans, dashNew + 1, dashNew + 2, stPre, boxPreF, false, (snap.orientation === "vertical") ? "rotated" : null);
            } else {
                pushVerticalSmartSpans(spans, newText, dashNew, dashNew + 2, stPre, boxPreF, false, snap.orientation, boxPreF);
            }
            if (img === "S4_01-Illustrations2.jpg" && gp.join("/") === "组 1/3" && s4TcyFont) {
                pushVerticalPunctAware(spans, newText, dashNew + 2, newText.length, stNam, boxNameF, false, "rotated", s4TcyFont);
            } else {
                pushVerticalSmartWithGlossSpans(spans, newText, dashNew + 2, newText.length, stNam, boxNameF, false, snap.orientation, boxNameF, (series === "S1") ? boxPreF : null, true);
            }
        } else if (lname === "名字" || lname === "左" || startsWith(lname, "左 ") || lname === "下" || startsWith(lname, "下 ") || lname === "「古老善良的玛利亚」" || (img === "S2_23-Illustrations2.jpg" && lname === "【龙】")) {
            var firstNsNam = origText.search(/\S/);
            var stNamOnly = cloneRun(pickStyleAt(snap, firstNsNam >= 0 ? firstNsNam : 0));
            stNamOnly.baselineShift = 0;
            if (series === "S2") {
                var nUnit = stNamOnly.sizeUnit || cID("#Pnt");
                var nPtPerPx = (nUnit === cID("#Pnt") && app.activeDocument.resolution > 0) ? (72.0 / app.activeDocument.resolution) : 1.0;
                stNamOnly.sizeUnit = nUnit;
                stNamOnly.sizeVal = ((32.0 * docHNorm) / s2MatScale) * nPtPerPx;
                stNamOnly.tracking = 0;
                stNamOnly.syntheticBold = false;
            }
            pushVerticalSmartWithGlossSpans(spans, newText, 0, newText.length, stNamOnly, boxNameF, false, snap.orientation, boxNameF, (series === "S2") ? shSerifS : null, true);
        } else if ((startsWith(img, "S1_18-") || img.indexOf("S2_") >= 0 || series === "S3" || series === "S6") && newText.lastIndexOf("\r") > 0 && !(series === "S2" && (lname === "称呼" || lname === "中" || startsWith(lname, "中 ")))) {
            var lastNlNew = newText.lastIndexOf("\r");
            var lastNlOrig = origText.lastIndexOf("\r");
            var stTop = pickStyleAt(snap, 0);
            var stBot = (lastNlOrig >= 0 && lastNlOrig + 1 < origText.length) ? pickStyleAt(snap, lastNlOrig + 1) : cloneRun(stTop);
            if (startsWith(img, "S1_18-")) {
                stTop.sizeVal = 25.0;
                stTop.autoLeading = false;
                stTop.leadingVal = 30.0;
                if (lastNlNew >= 16) stTop.tracking = 0;
                stBot = cloneRun(stBot);
                stBot.sizeVal = 33.0;
                stBot.autoLeading = false;
                stBot.leadingVal = 37.0;
                stBot.tracking = 40;
            }
            if (series === "S4" || img.indexOf("S6_24") >= 0) {
                appendVerticalMixedSpans(spans, newText, 0, lastNlNew + 1, stTop, boxBodyF, tsukuL, shSansM, snap.orientation, false);
                appendVerticalMixedSpans(spans, newText, lastNlNew + 1, newText.length, stBot, boxNameF, tsukuL, shSansM, snap.orientation, false);
            } else {
                var topFontUse = (series === "S1") ? boxPreF : boxBodyF;
                pushVerticalSmartWithGlossSpans(spans, newText, 0, lastNlNew + 1, stTop, topFontUse, false, snap.orientation, topFontUse);
                pushVerticalSmartSpans(spans, newText, lastNlNew + 1, newText.length, stBot, boxNameF, false, snap.orientation, boxNameF);
            }
        } else {
            var stBox = cloneRun(pickStyleAt(snap, 0));
            stBox.baselineShift = 0;
            if (series === "S2" && (lname === "称呼" || lname === "中" || startsWith(lname, "中 ") || (img === "S2_23-Illustrations2.jpg" && lname.indexOf("地底") >= 0))) {
                var bUnit = stBox.sizeUnit || cID("#Pnt");
                var bPtPerPx = (bUnit === cID("#Pnt") && app.activeDocument.resolution > 0) ? (72.0 / app.activeDocument.resolution) : 1.0;
                var oldBoxSz = stBox.sizeVal || 1.0;
                var newBoxSz = ((25.0 * docHNorm) / s2MatScale) * bPtPerPx;
                if (!stBox.autoLeading && stBox.leadingVal > 0) {
                    stBox.leadingVal = Math.max(newBoxSz * 1.2, stBox.leadingVal * (newBoxSz / oldBoxSz));
                }
                stBox.sizeUnit = bUnit;
                stBox.sizeVal = newBoxSz;
                stBox.tracking = 0;
                stBox.syntheticBold = false;
            }
            if (series === "S4" || img.indexOf("S6_24") >= 0) {
                appendVerticalMixedSpans(spans, newText, 0, newText.length, stBox, boxBodyF, tsukuL, shSansM, snap.orientation, false);
            } else {
                var plainBoxF = (series === "S1") ? boxPreF : boxBodyF;
                pushVerticalSmartWithGlossSpans(spans, newText, 0, newText.length, stBox, plainBoxF, false, snap.orientation, plainBoxF);
            }
        }
    }
    // CASE 9: Dialogue / Monologue / Main Copy Bubbles
    else {
        var uniformDlg = (series === "S1" || series === "S2" || series === "S3" || series === "S5" || img.indexOf("S6_22") >= 0);
        if (uniformDlg && snap.runs.length > 1) {
            var baseU = snap.runs[0].sizeVal;
            for (var uIdx = 1; uIdx < snap.runs.length; uIdx++) {
                if ((series === "S2" || series === "S3") && baseU > 0) {
                    var uRatio = snap.runs[uIdx].sizeVal / baseU;
                    if (uRatio < 0.85 || uRatio > 1.15) {
                        uniformDlg = false;
                        break;
                    }
                } else if (Math.abs(snap.runs[uIdx].sizeVal - baseU) > 0.8) {
                    uniformDlg = false;
                    break;
                }
            }
        }
        var hasVertTcy = (snap.orientation === "vertical" && /[？！]{2}/.test(newText));
        var unifyVertTcyDlg = false;
        var stDlgIdx = 0;
        if (hasVertTcy) {
            var cjkPos = origText.search(/[\u4e00-\u9fff]/);
            if (cjkPos >= 0) stDlgIdx = cjkPos;
            var baseSt = pickStyleAt(snap, stDlgIdx);
            if (snap.runs.length > 1) {
                unifyVertTcyDlg = true;
                for (var tIdx = 0; tIdx < snap.runs.length; tIdx++) {
                    var tr = snap.runs[tIdx];
                    var ratio = (baseSt.sizeVal > 0) ? (tr.sizeVal / baseSt.sizeVal) : 1.0;
                    if (ratio < 0.85 || ratio > 1.15) {
                        unifyVertTcyDlg = false;
                        break;
                    }
                }
            }
        } else if (uniformDlg) {
            var bodyPos = origText.search(/[^\s「」『』]/);
            if (bodyPos >= 0) stDlgIdx = bodyPos;
        }
        if (newText === origText && snap.runs.length > 1 && !uniformDlg && !unifyVertTcyDlg) {
            for (var rIdx = 0; rIdx < snap.runs.length; rIdx++) {
                var rRun = snap.runs[rIdx];
                var rStart = Math.max(0, rRun.from);
                var rEnd = Math.min(newText.length, rRun.to);
                if (rEnd <= rStart) continue;
                var rSt = cloneRun(rRun);
                if (series === "S2" || (isS624Illustration && rSt.tracking === -25)) {
                    rSt.baselineShift = 0;
                    rSt.tracking = 0;
                }
                if (clearS4NameTracking) rSt.tracking = 0;
                if (clearS4PunctTracking && /^[，。]+$/.test(newText.substring(rStart, rEnd))) rSt.tracking = 0;
                if (series === "S1") pushVerticalSmartSpans(spans, newText, rStart, rEnd, rSt, ttMingW9, false, snap.orientation, ttMingW9, true);
                else if (series === "S2") {
                    var s2DlgF = (img === "S2_18-Illustrations2.jpg") ? guDianS : minchoS;
                    pushVerticalSmartSpans(spans, newText, rStart, rEnd, rSt, s2DlgF, false, snap.orientation, s2DlgF, true);
                }
                else if (series === "S3") {
                    rSt.baselineShift = 0;
                    rSt.tracking = 0;
                    pushVerticalSmartSpans(spans, newText, rStart, rEnd, rSt, zzabt, false, snap.orientation, zzabt, false);
                }
                else if (series === "S4") appendVerticalMixedSpans(spans, newText, rStart, rEnd, rSt, oldMinB, s4PunctFont, s4AsciiFont, snap.orientation, false, s4TcyFont);
                else if (img.indexOf("S6_24") >= 0) appendVerticalMixedSpans(spans, newText, rStart, rEnd, rSt, oldMinD, tsukuL, shSansM, snap.orientation, false);
                else {
                    var dlgF = rRun.syntheticBold ? shSansB : shSansM;
                    pushVerticalSmartSpans(spans, newText, rStart, rEnd, rSt, dlgF, false, snap.orientation, dlgF);
                }
            }
        } else {
            var stDlg = cloneRun(pickStyleAt(snap, stDlgIdx));
            stDlg.baselineShift = 0;
            if (clearS4NameTracking) stDlg.tracking = 0;
            if (isS624Illustration && stDlg.tracking === -25) stDlg.tracking = 0;
            if ((uniformDlg || unifyVertTcyDlg) && snap.runs.length > 1) {
                if (Math.abs(stDlg.tracking || 0) >= 80 || (uniformDlg && (series === "S1" || series === "S2" || series === "S3"))) stDlg.tracking = 0;
            }
            if (series === "S1") {
                pushVerticalSmartSpans(spans, newText, 0, newText.length, stDlg, ttMingW9, false, snap.orientation, ttMingW9, true);
            } else if (series === "S2") {
                if (uniformDlg && img !== "S2_18-Illustrations2.jpg") {
                    var docHDlg = (app.activeDocument.height.as("px") || 1600.0) / 1600.0;
                    var mScDlg = (snap.matScale && snap.matScale > 0.05) ? snap.matScale : 1.0;
                    var dUnit = stDlg.sizeUnit || cID("#Pnt");
                    var dPtPerPx = (dUnit === cID("#Pnt") && app.activeDocument.resolution > 0) ? (72.0 / app.activeDocument.resolution) : 1.0;
                    var oldDlgSz = stDlg.sizeVal || 1.0;
                    var newDlgSz = ((35.0 * docHDlg) / mScDlg) * dPtPerPx;
                    if (!stDlg.autoLeading && stDlg.leadingVal > 0) {
                        stDlg.leadingVal = Math.max(newDlgSz * 1.22, stDlg.leadingVal * (newDlgSz / oldDlgSz));
                    }
                    stDlg.sizeUnit = dUnit;
                    stDlg.sizeVal = newDlgSz;
                }
                stDlg.tracking = 0;
                stDlg.syntheticBold = false;
                var s2DlgF0 = (img === "S2_18-Illustrations2.jpg") ? guDianS : minchoS;
                pushVerticalSmartSpans(spans, newText, 0, newText.length, stDlg, s2DlgF0, false, snap.orientation, s2DlgF0, true);
            } else if (series === "S3") {
                stDlg.tracking = 0;
                stDlg.syntheticBold = false;
                if (img === "S3_04-Illustrations1.jpg" && newText.indexOf("老板娘") >= 0 && newText.indexOf("\r") > 0) {
                    var nlK = newText.indexOf("\r");
                    var oNlK = origText.indexOf("\r");
                    var stK1 = cloneRun(pickStyleAt(snap, 1));
                    stK1.hScale = 100.0;
                    stK1.vScale = 100.0;
                    stK1.tracking = 0;
                    stK1.baselineShift = 0;
                    stK1.syntheticBold = false;
                    stK1.autoLeading = false;
                    stK1.leadingUnit = stK1.sizeUnit || cID("#Pnt");
                    stK1.leadingVal = Math.max(stK1.leadingVal || 0, Math.round(stK1.sizeVal * 1.3333 * 100.0) / 100.0);
                    pushVerticalSmartSpans(spans, newText, 0, nlK + 1, stK1, zzabt, false, snap.orientation, zzabt, false);
                    var stK2 = cloneRun(pickStyleAt(snap, (oNlK >= 0 && oNlK + 2 < origText.length) ? (oNlK + 2) : 1));
                    if (stK2.sizeVal > stK1.sizeVal * 0.8) {
                        stK2.sizeVal = Math.round(stK1.sizeVal * 0.5833 * 100.0) / 100.0;
                    }
                    stK2.autoLeading = false;
                    stK2.leadingUnit = stK1.leadingUnit;
                    stK2.leadingVal = stK1.leadingVal;
                    stK2.hScale = 100.0;
                    stK2.vScale = 100.0;
                    stK2.tracking = 0;
                    stK2.baselineShift = 0;
                    stK2.syntheticBold = false;
                    pushVerticalSmartSpans(spans, newText, nlK + 1, newText.length, stK2, zzabt, false, snap.orientation, zzabt, false);
                } else if (snap.orientation === "vertical" && arrHas(S3_INLINE_NAME_GLOSS.labels, newText)) {
                    pushVerticalSmartWithGlossSpans(spans, newText, 0, newText.length, stDlg, zzabt, false, snap.orientation, zzabt);
                } else if (snap.orientation === "vertical" && newText === "H.T.特利斯墨吉斯忒斯") {
                    var initialsEnd = "H.T.".length;
                    var dotStyle = cloneRun(stDlg);
                    dotStyle.mojiZume = 0.65;
                    for (var k = 0; k < initialsEnd; k++) {
                        pushSpan(spans, k, k + 1, newText.charAt(k) === "." ? dotStyle : stDlg, zzabt, false, "withStream", 0);
                    }
                    pushVerticalSmartSpans(spans, newText, initialsEnd, newText.length, stDlg, zzabt, false, snap.orientation, zzabt, false);
                } else {
                    pushVerticalSmartSpans(spans, newText, 0, newText.length, stDlg, zzabt, false, snap.orientation, zzabt, false);
                }
            } else if (series === "S4") {
                appendVerticalMixedSpans(spans, newText, 0, newText.length, stDlg, oldMinB, s4PunctFont, s4AsciiFont, snap.orientation, false, s4TcyFont);
            } else if (img.indexOf("S6_24") >= 0) {
                appendVerticalMixedSpans(spans, newText, 0, newText.length, stDlg, oldMinD, tsukuL, shSansM, snap.orientation, false);
            } else {
                var dlgF0 = stDlg.syntheticBold ? shSansB : shSansM;
                pushVerticalSmartSpans(spans, newText, 0, newText.length, stDlg, dlgF0, false, snap.orientation, dlgF0);
            }
        }
    }

    if (spans.length === 0) return null;
    var isS2ContentsChapterManual = (
        (series === "S2" || series === "S3") &&
        isContents &&
        (
            lname === "目录" ||
            lname === "章节" ||
            lname === "章节2" ||
            lname === "章节名" ||
            arrHas(gp, "章节") ||
            arrHas(gp, "章节名") ||
            /(序\s*章|第[一二三四五六七八九十百千〇零]+章|终\s*章)/.test(newText)
        )
    );
    normalizeAutoKernForSpans(spans, isS2ContentsChapterManual);
    var bLeadRatio = getBoutenMinLeadRatio(task, newText);
    if (bLeadRatio > 0 && snap.orientation === "vertical" && newText.indexOf("\r") >= 0) {
        for (var bi = 0; bi < spans.length; bi++) {
            var bsp = spans[bi];
            var targetLead = Math.round(bsp.sizeVal * bLeadRatio * 100.0) / 100.0;
            var curLeadCmp = bsp.leadingVal || 0;
            if (curLeadCmp > 0 && bsp.leadingUnit && bsp.sizeUnit && bsp.leadingUnit !== bsp.sizeUnit) {
                var ppi = 72.0;
                try { ppi = app.activeDocument.resolution || 72.0; } catch (eppi) {}
                if (bsp.leadingUnit === cID("#Pnt") && bsp.sizeUnit === cID("#Pxl")) curLeadCmp = curLeadCmp * ppi / 72.0;
                else if (bsp.leadingUnit === cID("#Pxl") && bsp.sizeUnit === cID("#Pnt")) curLeadCmp = curLeadCmp * 72.0 / ppi;
            }
            if (bsp.autoLeading !== false || curLeadCmp < targetLead - 0.05) {
                bsp.autoLeading = false;
                bsp.leadingVal = targetLead;
                bsp.leadingUnit = bsp.sizeUnit || cID("#Pxl");
            }
        }
    }
    spans = applyMissingGlyphFallbacks(spans, newText);
    if (spansAlreadyMatch(snap, spans, newText)) return null;
    return spans;
}
