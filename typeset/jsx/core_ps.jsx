// Shared Photoshop ActionManager & TextSnapshot Core (auto-split from run_batch.jsx)

var FONT_CACHE = {};
var FONT_LIST = [];
var RESOLVED_FONT_CACHE = {};

function cID(s) { return charIDToTypeID(s); }
function sID(s) { return stringIDToTypeID(s); }

function trimStr(s) {
    return String(s).replace(/^[\s\r\n\u3000\u2002]+|[\s\r\n\u3000\u2002]+$/g, "");
}

function startsWith(s, pre) {
    return String(s).indexOf(pre) === 0;
}

function endsWith(s, suf) {
    s = String(s);
    return s.length >= suf.length && s.substr(s.length - suf.length) === suf;
}

function arrHas(arr, v) {
    for (var i = 0; i < arr.length; i++) {
        if (arr[i] === v) return true;
    }
    return false;
}

function arrJoin(arr, sep) {
    return arr.join(sep);
}

function logLine(msg) {
    if (typeof LOG_FILE === "undefined" || !LOG_FILE) return;
    try {
        LOG_FILE.encoding = "UTF-8";
        LOG_FILE.open("a");
        LOG_FILE.writeln(msg);
        LOG_FILE.close();
    } catch (e) {}
}

function initFontCache() {
    try { app.refreshFonts(); } catch (eRf) {}
    for (var i = 0; i < app.fonts.length; i++) {
        var f = app.fonts[i];
        var ps = f.postScriptName;
        FONT_CACHE[ps] = true;
        FONT_LIST.push(ps);
    }
}

function resolveFontPS(cands) {
    var list = (typeof cands === "string") ? [cands] : cands;
    var key = list.join("|");
    if (RESOLVED_FONT_CACHE[key]) return RESOLVED_FONT_CACHE[key];
    for (var i = 0; i < list.length; i++) {
        var c = list[i];
        if (FONT_CACHE[c]) {
            RESOLVED_FONT_CACHE[key] = c;
            return c;
        }
    }
    // Fuzzy match for variable/system fonts (e.g. SourceSans3-Italic, BodoniModa)
    for (var i = 0; i < list.length; i++) {
        var tok = list[i].split("-")[0];
        var wantIt = list[i].indexOf("It") >= 0;
        var wantBold = list[i].indexOf("Bold") >= 0 || list[i].indexOf("Smbd") >= 0;
        for (var j = 0; j < FONT_LIST.length; j++) {
            var ps = FONT_LIST[j];
            if (ps.indexOf(tok) >= 0) {
                if (wantIt && ps.indexOf("It") < 0) continue;
                if (wantBold && ps.indexOf("Bold") < 0 && ps.indexOf("Smbd") < 0 && ps.indexOf("Heavy") < 0) continue;
                RESOLVED_FONT_CACHE[key] = ps;
                return ps;
            }
        }
    }
    var fb = FONT_CACHE["SourceHanSansCN-Medium"] ? "SourceHanSansCN-Medium" : "SimHei";
    RESOLVED_FONT_CACHE[key] = fb;
    logLine("FONT_FALLBACK: [" + key + "] -> " + fb);
    return fb;
}

function getLayerBBox(layer) {
    var b = layer.bounds;
    var l = b[0].as("px");
    var t = b[1].as("px");
    var r = b[2].as("px");
    var bt = b[3].as("px");
    return {
        left: l,
        top: t,
        right: r,
        bottom: bt,
        w: r - l,
        h: bt - t,
        cx: (l + r) * 0.5,
        cy: (t + bt) * 0.5
    };
}

function getLayerBBoxNoEffects(layer) {
    var b = null;
    try {
        b = layer.boundsNoEffects;
    } catch (eNoFx) {
        b = null;
    }
    if (!b || b.length < 4) return getLayerBBox(layer);
    var l = b[0].as("px");
    var t = b[1].as("px");
    var r = b[2].as("px");
    var bt = b[3].as("px");
    return {
        left: l,
        top: t,
        right: r,
        bottom: bt,
        w: r - l,
        h: bt - t,
        cx: (l + r) * 0.5,
        cy: (t + bt) * 0.5
    };
}

function safeTranslate(layer, dx, dy) {
    if (Math.abs(dx) < 0.4 && Math.abs(dy) < 0.4) return;
    layer.translate(UnitValue(dx, "px"), UnitValue(dy, "px"));
}

function collectLayers(container, gp, out, idxCounter) {
    for (var i = 0; i < container.layers.length; i++) {
        var ly = container.layers[i];
        var nextGp = gp.slice(0);
        if (ly.typename === "LayerSet") {
            nextGp.push(ly.name);
            collectLayers(ly, nextGp, out, idxCounter);
        } else {
            out.push({
                layer: ly,
                groupPath: gp.slice(0),
                stackIdx: idxCounter.val++,
                visible: ly.visible,
                isText: (ly.kind === LayerKind.TEXT)
            });
        }
    }
}

function isProtectedLayer(task, ly, gp, txt) {
    if (!ly.visible) return true;
    var gpStr = gp.join("/");
    var skipGroups = ["去字", "素材", "参考", "日文", "原图", "INDEX", "设计", "某魔法的禁书目录", "禁书目录", "某科学的超电磁炮", "新约", "创约"];
    for (var i = 0; i < skipGroups.length; i++) {
        if (gpStr.indexOf(skipGroups[i]) >= 0) return true;
    }
    if (/[\uE000-\uF8FF]/.test(txt) && !(task.img_name === "S2_10-Contents.jpg" && txt === "\uF64404")) return true;
    var nm = trimStr(ly.name);
    var raw = txt.replace(/[\r\n\s]+/g, "");
    if (task.img_name === "S4_03-Illustrations2.jpg" && gpStr === "嵌字/2" && raw === "浪漫") return true;
    if (task.img_name === "S4_05-Illustrations1.jpg" && gpStr === "组 2/麦野沉利" && startsWith(txt, "「吊你老母")) return true;
    if (task.img_name === "S4_05-Illustrations1.jpg" && gpStr === "组 2/芙兰达·塞维伦" && txt === "「真——可——爱——哇——") return true;
    if (nm === "c o n t e n t s" || nm === "CONTENTS" || nm === "contents" || nm === "C O N T E N T S" || nm === "REVERSE" || raw === "REVERSE") return true;
    if (raw.indexOf("Designedby") >= 0 || raw.indexOf("2725Inc") >= 0 || raw.indexOf("Hirokazu") >= 0 || raw.indexOf("镰池和马") >= 0 || raw.indexOf("灰村清孝") >= 0) {
        if (task.series === "S3" && task.img_name.indexOf("Deputy_cover") >= 0 && raw.indexOf("镰池和马") >= 0 && raw.indexOf("灰村清孝") >= 0) return false;
        return true;
    }
    if ((task.img_name.indexOf("Deputy_cover") >= 0 || task.img_name.indexOf("Kamijou") >= 0 || task.img_name.indexOf("Uiharu") >= 0) && /^[彔彐目乃中為禁SPINDEXRS0-9]+$/.test(raw)) return true;
    if (task.img_name === "S1_18-Deputy_cover.jpg" && (nm === "魔" || nm === "禁书目录" || nm === "SS2" || nm === "10" || raw === "10" || raw.indexOf("禁书目录") >= 0 || raw.indexOf("某魔法") >= 0)) return true;
    if (task.img_name === "S3_11-Illustrations1.jpg" && (raw === "死" || raw === "不" || raw === "点" || txt.indexOf("猪排盖饭") >= 0)) return true;
    if (task.img_name === "S2_06-Illustrations1.jpg" && raw === "打一架") return false; // allow metric preserve, keep font!
    if (task.img_name === "S6_22.06.10-Contents.jpg" && nm === "☆") return true;
    if (task.img_name === "S6_24.06.07-Deputy_cover.jpg" && gpStr === "组 1" &&
        (nm === "某魔法的禁书目录外传" || startsWith(nm, "王牌御坂美琴") || startsWith(nm, "插画／"))) return true;
    if (task.img_name === "S1_18-Illustrations3.jpg" && /^(121|128|136|144|156|166|174|184)$/.test(raw)) return true;
    if (task.img_name.indexOf("S1_18-Illustrations") === 0 && /^\d{2,3}$/.test(raw)) return true;
    return false;
}

function selectSingleLayer(doc, layer) {
    // Photoshop DOM `doc.activeLayer = layer` is a silent no-op when `layer` is already
    // the primary active layer inside a multi-layer selection (e.g. S2_12-Illustrations1.psd
    // saved with 6 layers selected), causing ActionManager `setd` on Ordn/Trgt to fail.
    try {
        var sdesc = new ActionDescriptor();
        var sref = new ActionReference();
        sref.putIdentifier(cID("Lyr "), layer.id);
        sdesc.putReference(cID("null"), sref);
        sdesc.putBoolean(cID("MkVs"), false);
        executeAction(cID("slct"), sdesc, DialogModes.NO);
        return;
    } catch (e) {}
    doc.activeLayer = layer;
}

function readTextSnapshot(doc, layer) {
    selectSingleLayer(doc, layer);
    var ref = new ActionReference();
    ref.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var desc = executeActionGet(ref);
    var txKey = desc.getObjectValue(cID("Txt "));
    var txt = txKey.getString(cID("Txt "));

    var domSzPx = 24;
    var domFont = "";
    var domColor = [0, 0, 0];
    try {
        domSzPx = layer.textItem.size.as("px");
    } catch (e) {}
    try {
        domFont = layer.textItem.font;
    } catch (e) {}
    try {
        var c = layer.textItem.color.rgb;
        domColor = [c.red, c.green, c.blue];
    } catch (e) {}

    var orientation = "horizontal";
    try {
        if (layer.textItem.direction === Direction.VERTICAL) orientation = "vertical";
    } catch (e) {}

    var matScale = 1.0;
    var isRotated = false;
    if (txKey.hasKey(sID("transform"))) {
        var tr = txKey.getObjectValue(sID("transform"));
        var xy = tr.hasKey(sID("xy")) ? tr.getDouble(sID("xy")) : 0.0;
        var yx = tr.hasKey(sID("yx")) ? tr.getDouble(sID("yx")) : 0.0;
        var yy = tr.hasKey(sID("yy")) ? tr.getDouble(sID("yy")) : 1.0;
        var ms = Math.sqrt(yx * yx + yy * yy);
        if (ms > 0.05) matScale = ms;
        if (Math.abs(xy) > 0.02 || Math.abs(yx) > 0.02) isRotated = true;
    }

    var justification = "LEFT";
    var hasParaList = txKey.hasKey(sID("paragraphStyleRange"));
    var paraRanges = [];
    if (hasParaList) {
        var pList = txKey.getList(sID("paragraphStyleRange"));
        for (var pi = 0; pi < pList.count; pi++) {
            var pd = pList.getObjectValue(pi);
            var pStObj = pd.hasKey(sID("paragraphStyle")) ? pd.getObjectValue(sID("paragraphStyle")) : null;
            paraRanges.push({
                from: pd.hasKey(cID("From")) ? pd.getInteger(cID("From")) : 0,
                to: pd.hasKey(cID("T   ")) ? pd.getInteger(cID("T   ")) : (txt.length + 1),
                pStyleDesc: pStObj
            });
            if (pi === 0 && pStObj && pStObj.hasKey(sID("align"))) {
                var alId = pStObj.getEnumerationValue(sID("align"));
                if (alId === cID("Rght")) justification = "RIGHT";
                else if (alId === cID("Cntr")) justification = "CENTER";
            }
        }
    }

    var runs = [];
    if (txKey.hasKey(cID("Txtt"))) {
        var srList = txKey.getList(cID("Txtt"));
        for (var i = 0; i < srList.count; i++) {
            var rDesc = srList.getObjectValue(i);
            var ts = rDesc.getObjectValue(cID("TxtS"));
            var font = domFont;
            if (ts.hasKey(sID("fontPostScriptName"))) font = ts.getString(sID("fontPostScriptName"));
            var szVal = domSzPx;
            var szUnit = cID("#Pxl");
            if (ts.hasKey(sID("impliedFontSize"))) {
                szUnit = ts.getUnitDoubleType(sID("impliedFontSize"));
                szVal = ts.getUnitDoubleValue(sID("impliedFontSize"));
            } else if (ts.hasKey(cID("Sz  "))) {
                szUnit = ts.getUnitDoubleType(cID("Sz  "));
                szVal = ts.getUnitDoubleValue(cID("Sz  ")) * matScale;
            }
            var trk = 0;
            if (ts.hasKey(cID("Trck"))) trk = ts.getInteger(cID("Trck"));
            var autoL = true;
            var leadVal = 0;
            var leadUnit = szUnit;
            if (ts.hasKey(sID("autoLeading"))) autoL = ts.getBoolean(sID("autoLeading"));
            if (!autoL) {
                if (ts.hasKey(sID("impliedLeading"))) {
                    leadUnit = ts.getUnitDoubleType(sID("impliedLeading"));
                    leadVal = ts.getUnitDoubleValue(sID("impliedLeading"));
                } else if (ts.hasKey(cID("Ldng"))) {
                    leadUnit = ts.getUnitDoubleType(cID("Ldng"));
                    leadVal = ts.getUnitDoubleValue(cID("Ldng")) * matScale;
                }
            }
            var rgb = domColor.slice(0);
            if (ts.hasKey(cID("Clr "))) {
                var cObj = ts.getObjectValue(cID("Clr "));
                if (cObj.hasKey(cID("Rd  "))) {
                    rgb = [cObj.getDouble(cID("Rd  ")), cObj.getDouble(cID("Grn ")), cObj.getDouble(cID("Bl  "))];
                }
            }
            var sBold = ts.hasKey(sID("syntheticBold")) ? ts.getBoolean(sID("syntheticBold")) : false;
            var sItal = ts.hasKey(sID("syntheticItalic")) ? ts.getBoolean(sID("syntheticItalic")) : false;
            var hSc = ts.hasKey(cID("HrzS")) ? ts.getDouble(cID("HrzS")) : 100.0;
            var vSc = ts.hasKey(cID("VrtS")) ? ts.getDouble(cID("VrtS")) : 100.0;
            var mZume = ts.hasKey(sID("mojiZume")) ? ts.getDouble(sID("mojiZume")) : 0.0;
            var bDirVal = null;
            if (ts.hasKey(sID("baselineDirection"))) {
                var bId = ts.getEnumerationValue(sID("baselineDirection"));
                if (bId === sID("withStream")) bDirVal = "withStream";
                else if (bId === sID("rotated")) bDirVal = "rotated";
                else if (bId === sID("cross")) bDirVal = "cross";
            }
            var autoKernVal = null;
            if (ts.hasKey(sID("autoKern"))) {
                var akId = ts.getEnumerationValue(sID("autoKern"));
                if (akId === sID("manual")) autoKernVal = "manual";
                else if (akId === sID("opticalKern")) autoKernVal = "opticalKern";
                else if (akId === sID("metricsKern")) autoKernVal = "metricsKern";
            }

            runs.push({
                from: rDesc.getInteger(cID("From")),
                to: rDesc.getInteger(cID("T   ")),
                font: font,
                sizeVal: szVal,
                sizeUnit: szUnit,
                tracking: trk,
                autoLeading: autoL,
                leadingVal: leadVal,
                leadingUnit: leadUnit,
                colorRGB: rgb,
                syntheticBold: sBold,
                syntheticItalic: sItal,
                hScale: hSc,
                vScale: vSc,
                mojiZume: mZume,
                baselineDir: bDirVal,
                autoKern: autoKernVal
            });
        }
    }

    if (runs.length === 0) {
        runs.push({
            from: 0,
            to: txt.length + 1,
            font: domFont || "SourceHanSansCN-Medium",
            sizeVal: domSzPx,
            sizeUnit: cID("#Pxl"),
            tracking: 0,
            autoLeading: true,
            leadingVal: 0,
            leadingUnit: cID("#Pxl"),
            colorRGB: domColor,
            syntheticBold: false,
            syntheticItalic: false,
            hScale: 100.0,
            vScale: 100.0,
            mojiZume: 0.0,
            baselineDir: null,
            autoKern: null
        });
    }

    return {
        txt: txt,
        runs: runs,
        transformScale: matScale,
        orientation: orientation,
        justification: justification,
        rotated: isRotated,
        paraRanges: paraRanges
    };
}

function cloneRun(r, fontOverride, boldOverride, baseDirOverride, trkOverride) {
    return {
        from: r.from || 0,
        to: r.to || 0,
        font: fontOverride || r.font,
        sizeVal: r.sizeVal,
        sizeUnit: r.sizeUnit || cID("#Pnt"),
        tracking: (trkOverride !== undefined && trkOverride !== null) ? trkOverride : (r.tracking || 0),
        autoLeading: (r.autoLeading !== undefined) ? r.autoLeading : true,
        leadingVal: r.leadingVal || 0,
        leadingUnit: r.leadingUnit || r.sizeUnit || cID("#Pnt"),
        colorRGB: r.colorRGB ? [r.colorRGB[0], r.colorRGB[1], r.colorRGB[2]] : [0, 0, 0],
        syntheticBold: (boldOverride !== undefined && boldOverride !== null) ? boldOverride : !!r.syntheticBold,
        syntheticItalic: !!r.syntheticItalic,
        hScale: (r.hScale !== undefined) ? r.hScale : 100.0,
        vScale: (r.vScale !== undefined) ? r.vScale : 100.0,
        mojiZume: (r.mojiZume !== undefined && r.mojiZume !== null) ? r.mojiZume : 0.0,
        tcyFirstTsume: r.tcyFirstTsume,
        hShiftEm: (r.hShiftEm !== undefined && r.hShiftEm !== null) ? r.hShiftEm : 0.0,
        nudgeDelta: (r.nudgeDelta !== undefined && r.nudgeDelta !== null) ? r.nudgeDelta : 0,
        baselineDir: (baseDirOverride !== undefined && baseDirOverride !== null) ? baseDirOverride : (r.baselineDir || null),
        autoKern: (r.autoKern !== undefined) ? r.autoKern : null
    };
}

function pickStyleAt(snap, pos) {
    if (pos < 0) pos = 0;
    for (var i = 0; i < snap.runs.length; i++) {
        var r = snap.runs[i];
        if (pos >= r.from && pos < r.to) return cloneRun(r);
    }
    return cloneRun(snap.runs[snap.runs.length - 1]);
}

function pushSpan(spans, fromIdx, toIdx, styleObj, fontOverride, boldOverride, baseDirOverride, trkOverride) {
    if (toIdx <= fromIdx) return;
    var s = cloneRun(styleObj, fontOverride, boldOverride, baseDirOverride, trkOverride);
    s.from = fromIdx;
    s.to = toIdx;
    if (spans.length > 0) {
        var prev = spans[spans.length - 1];
        if (
            prev.to === s.from &&
            prev.font === s.font &&
            Math.abs(prev.sizeVal - s.sizeVal) < 0.01 &&
            prev.tracking === s.tracking &&
            prev.autoLeading === s.autoLeading &&
            Math.abs((prev.leadingVal || 0) - (s.leadingVal || 0)) < 0.05 &&
            prev.syntheticBold === s.syntheticBold &&
            prev.baselineDir === s.baselineDir &&
            (prev.autoKern || null) === (s.autoKern || null) &&
            Math.abs((prev.hScale || 100.0) - (s.hScale || 100.0)) < 0.1 &&
            Math.abs((prev.mojiZume || 0.0) - (s.mojiZume || 0.0)) < 0.001 &&
            Math.abs((prev.hShiftEm || 0.0) - (s.hShiftEm || 0.0)) < 0.001 &&
            (prev.nudgeDelta || 0) === (s.nudgeDelta || 0) &&
            Math.abs(prev.colorRGB[0] - s.colorRGB[0]) < 1 &&
            Math.abs(prev.colorRGB[1] - s.colorRGB[1]) < 1 &&
            Math.abs(prev.colorRGB[2] - s.colorRGB[2]) < 1
        ) {
            prev.to = s.to;
            return;
        }
    }
    spans.push(s);
}

function buildTextStyleRangeList(newText, spans, defaultUnit) {
    var srList = new ActionList();
    for (var i = 0; i < spans.length; i++) {
        var sp = spans[i];
        var rDesc = new ActionDescriptor();
        rDesc.putInteger(cID("From"), sp.from);
        rDesc.putInteger(cID("T   "), (i === spans.length - 1) ? (newText.length + 1) : sp.to);

        var ts = new ActionDescriptor();
        ts.putString(sID("fontPostScriptName"), sp.font);
        ts.putUnitDouble(cID("Sz  "), sp.sizeUnit || defaultUnit, sp.sizeVal);
        ts.putInteger(cID("Trck"), Math.round(sp.tracking || 0));
        if (sp.autoLeading === false && sp.leadingVal > 0) {
            ts.putBoolean(sID("autoLeading"), false);
            ts.putUnitDouble(cID("Ldng"), sp.leadingUnit || sp.sizeUnit || defaultUnit, sp.leadingVal);
        } else {
            ts.putBoolean(sID("autoLeading"), true);
        }
        if (sp.colorRGB) {
            var col = new ActionDescriptor();
            col.putDouble(cID("Rd  "), sp.colorRGB[0]);
            col.putDouble(cID("Grn "), sp.colorRGB[1]);
            col.putDouble(cID("Bl  "), sp.colorRGB[2]);
            ts.putObject(cID("Clr "), cID("RGBC"), col);
        }
        ts.putBoolean(sID("syntheticBold"), !!sp.syntheticBold);
        ts.putBoolean(sID("syntheticItalic"), !!sp.syntheticItalic);
        if (sp.baselineDir === "withStream") {
            ts.putEnumerated(sID("baselineDirection"), sID("baselineDirection"), sID("withStream"));
        } else if (sp.baselineDir === "rotated") {
            ts.putEnumerated(sID("baselineDirection"), sID("baselineDirection"), sID("rotated"));
        } else if (sp.baselineDir === "cross") {
            ts.putEnumerated(sID("baselineDirection"), sID("baselineDirection"), sID("cross"));
        }
        if (sp.hScale && Math.abs(sp.hScale - 100.0) > 0.1) ts.putDouble(cID("HrzS"), sp.hScale);
        if (sp.vScale && Math.abs(sp.vScale - 100.0) > 0.1) ts.putDouble(cID("VrtS"), sp.vScale);
        if (sp.mojiZume && Math.abs(sp.mojiZume) > 0.001) ts.putDouble(sID("mojiZume"), sp.mojiZume);
        if (sp.autoKern === "manual") {
            ts.putEnumerated(sID("autoKern"), sID("autoKern"), sID("manual"));
        } else if (sp.autoKern === "metricsKern") {
            ts.putEnumerated(sID("autoKern"), sID("autoKern"), sID("metricsKern"));
        } else if (sp.autoKern === "opticalKern") {
            ts.putEnumerated(sID("autoKern"), sID("autoKern"), sID("opticalKern"));
        }
        // hShiftEm: horizontal centering for ？ ！ (baselineShift runs along the
        // horizontal axis in vertical text). Convert em fraction -> points so it
        // scales with the run's own size.
        if (sp.baselineDir !== "cross" && sp.hShiftEm && Math.abs(sp.hShiftEm) > 0.0001) {
            ts.putUnitDouble(sID("baselineShift"), sp.sizeUnit || defaultUnit, sp.hShiftEm * sp.sizeVal);
        }

        rDesc.putObject(cID("TxtS"), cID("TxtS"), ts);
        srList.putObject(sID("textStyleRange"), rDesc);
    }
    return srList;
}

function writePlanStyledSpans(doc, layer, newText, spans, paraOpts) {
    selectSingleLayer(doc, layer);
    if (typeof normalizeAutoKernForSpans === "function") {
        normalizeAutoKernForSpans(spans, false);
    }
    var txlr = new ActionDescriptor();
    txlr.putString(cID("Txt "), newText);
    txlr.putList(cID("Txtt"), buildTextStyleRangeList(newText, spans, cID("#Pnt")));

    var pOut = new ActionList();
    var p0 = new ActionDescriptor();
    p0.putInteger(cID("From"), 0);
    p0.putInteger(cID("T   "), newText.length + 1);
    var pDesc = new ActionDescriptor();
    var al = (paraOpts && paraOpts.align) ? paraOpts.align : "LEFT";
    if (al === "CENTER") pDesc.putEnumerated(sID("align"), sID("align"), cID("Cntr"));
    else if (al === "RIGHT") pDesc.putEnumerated(sID("align"), sID("align"), cID("Rght"));
    else pDesc.putEnumerated(sID("align"), sID("align"), cID("Left"));

    if (paraOpts && paraOpts.leadingAbove) {
        pDesc.putEnumerated(sID("leadingType"), sID("leadingType"), sID("leadingAbove"));
    }
    if (paraOpts && paraOpts.kinsoku) {
        try { pDesc.putString(sID("kinsokuSetName"), "PhotoshopKinsokuSoft"); } catch (ek1) {}
        try { pDesc.putBoolean(sID("textEveryLineComposer"), true); } catch (ek2) {}
    }
    p0.putObject(sID("paragraphStyle"), sID("paragraphStyle"), pDesc);
    pOut.putObject(sID("paragraphStyleRange"), p0);
    txlr.putList(sID("paragraphStyleRange"), pOut);

    var setDesc = new ActionDescriptor();
    var tRef = new ActionReference();
    tRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    setDesc.putReference(cID("null"), tRef);
    setDesc.putObject(cID("T   "), cID("TxLr"), txlr);
    executeAction(cID("setd"), setDesc, DialogModes.NO);
}

function writeStyledSpans(doc, layer, newText, spans, snap) {
    selectSingleLayer(doc, layer);
    var ref = new ActionReference();
    ref.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var desc = executeActionGet(ref);
    var txlr = new ActionDescriptor();
    txlr.putString(cID("Txt "), newText);
    txlr.putList(cID("Txtt"), buildTextStyleRangeList(newText, spans, cID("#Pxl")));

    if (snap.paraRanges && snap.paraRanges.length > 0) {
        var pOut = new ActionList();
        var oLinesP = snap.txt.split("\r");
        var nLinesP = newText.split("\r");
        if (snap.paraRanges.length > 1 && oLinesP.length === nLinesP.length) {
            var oStarts = [], curO = 0;
            for (var oi = 0; oi < oLinesP.length; oi++) {
                oStarts.push(curO);
                curO += oLinesP[oi].length + 1;
            }
            var curN = 0;
            for (var ni = 0; ni < nLinesP.length; ni++) {
                var nFrom = curN;
                var nTo = (ni === nLinesP.length - 1) ? (newText.length + 1) : (curN + nLinesP[ni].length + 1);
                var oIdx = oStarts[ni];
                var matchP = snap.paraRanges[snap.paraRanges.length - 1];
                for (var pk = 0; pk < snap.paraRanges.length; pk++) {
                    if (oIdx >= snap.paraRanges[pk].from && oIdx < snap.paraRanges[pk].to) {
                        matchP = snap.paraRanges[pk];
                        break;
                    }
                }
                var pItem = new ActionDescriptor();
                pItem.putInteger(cID("From"), nFrom);
                pItem.putInteger(cID("T   "), nTo);
                var pDescM = matchP.pStyleDesc;
                if (snap.forceLeadingAbove || snap.forceKinsoku || (snap.para0SpaceAfter && snap.para0SpaceAfter > 0) || (snap.bodyStartIndent && snap.bodyStartIndent > 0)) {
                    var pCloneM = pDescM ? pDescM : new ActionDescriptor();
                    if (snap.forceLeadingAbove) {
                        pCloneM.putEnumerated(sID("leadingType"), sID("leadingType"), sID("leadingAbove"));
                    }
                    if (snap.forceKinsoku) {
                        try { pCloneM.putString(sID("kinsokuSetName"), "PhotoshopKinsokuSoft"); } catch (ek1) {}
                        try { pCloneM.putBoolean(sID("textEveryLineComposer"), true); } catch (ek2) {}
                    }
                    if (snap.para0SpaceAfter && snap.para0SpaceAfter > 0) {
                        var saUnitA = snap.para0SpaceAfterUnit || cID("#Pnt");
                        pCloneM.putUnitDouble(sID("spaceAfter"), saUnitA, (ni === 0) ? snap.para0SpaceAfter : 0.0);
                    }
                    if (snap.bodyStartIndent && snap.bodyStartIndent > 0) {
                        var siUnitA = snap.para0SpaceAfterUnit || cID("#Pnt");
                        var siValA = (ni === 0) ? 0.0 : snap.bodyStartIndent;
                        pCloneM.putUnitDouble(sID("startIndent"), siUnitA, siValA);
                        pCloneM.putUnitDouble(sID("impliedStartIndent"), siUnitA, siValA);
                    }
                    pDescM = pCloneM;
                }
                if (pDescM) pItem.putObject(sID("paragraphStyle"), sID("paragraphStyle"), pDescM);
                pOut.putObject(sID("paragraphStyleRange"), pItem);
                curN = nTo;
            }
        } else if (((snap.para0SpaceAfter && snap.para0SpaceAfter > 0) || (snap.bodyStartIndent && snap.bodyStartIndent > 0)) && newText.indexOf("\r") > 0) {
            var nlSA = newText.indexOf("\r");
            var saUnitB = snap.para0SpaceAfterUnit || cID("#Pnt");
            var pDescB = snap.paraRanges[0].pStyleDesc;
            var pCloneB = pDescB ? pDescB : new ActionDescriptor();
            if (snap.forceLeadingAbove) {
                pCloneB.putEnumerated(sID("leadingType"), sID("leadingType"), sID("leadingAbove"));
            }
            if (snap.forceKinsoku) {
                try { pCloneB.putString(sID("kinsokuSetName"), "PhotoshopKinsokuSoft"); } catch (ek3a) {}
                try { pCloneB.putBoolean(sID("textEveryLineComposer"), true); } catch (ek4a) {}
            }
            if (snap.para0SpaceAfter && snap.para0SpaceAfter > 0) {
                pCloneB.putUnitDouble(sID("spaceAfter"), saUnitB, snap.para0SpaceAfter);
            }
            if (snap.bodyStartIndent && snap.bodyStartIndent > 0) {
                pCloneB.putUnitDouble(sID("startIndent"), saUnitB, 0.0);
                pCloneB.putUnitDouble(sID("impliedStartIndent"), saUnitB, 0.0);
            }
            var pSA0 = new ActionDescriptor();
            pSA0.putInteger(cID("From"), 0);
            pSA0.putInteger(cID("T   "), nlSA + 1);
            pSA0.putObject(sID("paragraphStyle"), sID("paragraphStyle"), pCloneB);
            pOut.putObject(sID("paragraphStyleRange"), pSA0);

            if (snap.para0SpaceAfter && snap.para0SpaceAfter > 0) {
                pCloneB.putUnitDouble(sID("spaceAfter"), saUnitB, 0.0);
            }
            if (snap.bodyStartIndent && snap.bodyStartIndent > 0) {
                pCloneB.putUnitDouble(sID("startIndent"), saUnitB, snap.bodyStartIndent);
                pCloneB.putUnitDouble(sID("impliedStartIndent"), saUnitB, snap.bodyStartIndent);
            }
            var pSA1 = new ActionDescriptor();
            pSA1.putInteger(cID("From"), nlSA + 1);
            pSA1.putInteger(cID("T   "), newText.length + 1);
            pSA1.putObject(sID("paragraphStyle"), sID("paragraphStyle"), pCloneB);
            pOut.putObject(sID("paragraphStyleRange"), pSA1);
        } else {
            var p0 = new ActionDescriptor();
            p0.putInteger(cID("From"), 0);
            p0.putInteger(cID("T   "), newText.length + 1);
            var pDesc0 = snap.paraRanges[0].pStyleDesc;
            if (snap.forceLeadingAbove || snap.forceKinsoku) {
                var pClone0 = pDesc0 ? pDesc0 : new ActionDescriptor();
                if (snap.forceLeadingAbove) {
                    pClone0.putEnumerated(sID("leadingType"), sID("leadingType"), sID("leadingAbove"));
                }
                if (snap.forceKinsoku) {
                    try { pClone0.putString(sID("kinsokuSetName"), "PhotoshopKinsokuSoft"); } catch (ek3) {}
                    try { pClone0.putBoolean(sID("textEveryLineComposer"), true); } catch (ek4) {}
                }
                pDesc0 = pClone0;
            }
            if (pDesc0) {
                p0.putObject(sID("paragraphStyle"), sID("paragraphStyle"), pDesc0);
            }
            pOut.putObject(sID("paragraphStyleRange"), p0);
        }
        txlr.putList(sID("paragraphStyleRange"), pOut);
    }

    var setDesc = new ActionDescriptor();
    var tRef = new ActionReference();
    tRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    setDesc.putReference(cID("null"), tRef);
    setDesc.putObject(cID("T   "), cID("TxLr"), txlr);
    try {
        executeAction(cID("setd"), setDesc, DialogModes.NO);
    } catch (eSet) {
        // ------------------------------------------------------------------
        // FALLBACK (added 2026-11-23)
        // ------------------------------------------------------------------
        // Some layers carry malformed style data from the original PSD and make
        // Photoshop reject the whole ActionManager write with
        // "命令设置当前不可用". Real case: S1_19-Contents / the layer
        // "Irregular_Spark. ..." has OVERLAPPING textStyleRange runs
        // (0..30 twice, 35..67 twice) while contents.length is only 66, so the
        // ranges overrun the text. Even a minimal textKey-only write fails on it,
        // yet the plain DOM assignment works fine.
        // Degrade to a DOM text write so the image still renders (formatting is
        // not re-applied, which is acceptable for these untouched layers) and
        // record a warning instead of aborting the whole task.
        var okDom = false;
        try {
            layer.textItem.contents = newText;
            okDom = true;
        } catch (eDom) {}
        logLine("  WARN_TEXT_WRITE_FALLBACK: [" + trimStr(layer.name) + "] ActionManager rejected" +
                (okDom ? "; DOM write applied" : "; DOM write also failed") +
                " (runs=" + spans.length + ", txtLen=" + newText.length + ")");
        if (!okDom) throw eSet;
    }
}

function isEffectivelyVisible(layer) {
    var cur = layer;
    while (cur && cur.typename !== "Document") {
        if (!cur.visible) return false;
        cur = cur.parent;
    }
    return true;
}


function setDescRGB(parentDesc, keyID, r, g, b) {
    var cType = parentDesc.hasKey(keyID) ? parentDesc.getObjectType(keyID) : sID("RGBColor");
    var cObj = parentDesc.hasKey(keyID) ? parentDesc.getObjectValue(keyID) : new ActionDescriptor();
    cObj.putDouble(cID("Rd  "), r);
    cObj.putDouble(cID("Grn "), g);
    cObj.putDouble(cID("Bl  "), b);
    parentDesc.putObject(keyID, cType, cObj);
}

// Override fill color across all runs of a text layer without disturbing mixed fonts,
// mojiZume, tracking, baselineDirection, or baselineShift.
function setTextLayerRGB(doc, layer, r, g, b) {
    selectSingleLayer(doc, layer);
    var ref = new ActionReference();
    ref.putProperty(cID("Prpr"), cID("TxtS"));
    ref.putEnumerated(cID("TxLr"), cID("Ordn"), cID("Trgt"));
    var desc = new ActionDescriptor();
    desc.putReference(cID("null"), ref);
    var ts = new ActionDescriptor();
    ts.putInteger(sID("textOverrideFeatureName"), 808466226);
    ts.putInteger(sID("typeStyleOperationType"), 3);
    setDescRGB(ts, cID("Clr "), r, g, b);
    desc.putObject(cID("T   "), cID("TxtS"), ts);
    executeAction(cID("setd"), desc, DialogModes.NO);
    return true;
}

// Recolor vector frame stroke via AGMStrokeStyleInfo first (preserving width, inset alignment,
// and fillEnabled), falling back to enabled layerEffects.frameFX if present.
function setVectorLayerStrokeRGB(doc, layer, r, g, b) {
    selectSingleLayer(doc, layer);
    var lr = new ActionReference();
    lr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var lDesc = executeActionGet(lr);
    var kAgm = sID("AGMStrokeStyleInfo");
    if (lDesc.hasKey(kAgm)) {
        var agm = lDesc.getObjectValue(kAgm);
        if (agm.hasKey(sID("strokeEnabled")) && agm.getBoolean(sID("strokeEnabled"))) {
            var kStCont = sID("strokeStyleContent");
            var stCont = agm.hasKey(kStCont) ? agm.getObjectValue(kStCont) : new ActionDescriptor();
            setDescRGB(stCont, cID("Clr "), r, g, b);
            agm.putObject(kStCont, sID("solidColorLayer"), stCont);

            var shapeStyle = new ActionDescriptor();
            shapeStyle.putObject(sID("strokeStyle"), sID("strokeStyle"), agm);
            var setD = new ActionDescriptor();
            var ref = new ActionReference();
            ref.putEnumerated(sID("contentLayer"), cID("Ordn"), cID("Trgt"));
            setD.putReference(cID("null"), ref);
            setD.putObject(cID("T   "), sID("shapeStyle"), shapeStyle);
            executeAction(cID("setd"), setD, DialogModes.NO);
            return true;
        }
    }
    var kLefx = sID("layerEffects");
    if (lDesc.hasKey(kLefx)) {
        var fx = lDesc.getObjectValue(kLefx);
        var kFrame = sID("frameFX");
        if (fx.hasKey(kFrame)) {
            var fr = fx.getObjectValue(kFrame);
            if (!fr.hasKey(sID("enabled")) || fr.getBoolean(sID("enabled"))) {
                setDescRGB(fr, cID("Clr "), r, g, b);
                fx.putObject(kFrame, fx.getObjectType(kFrame), fr);
                var setFx = new ActionDescriptor();
                var fxRef = new ActionReference();
                fxRef.putProperty(cID("Prpr"), cID("Lefx"));
                fxRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
                setFx.putReference(cID("null"), fxRef);
                setFx.putObject(cID("T   "), cID("Lefx"), fx);
                executeAction(cID("setd"), setFx, DialogModes.NO);
                return true;
            }
        }
    }
    return false;
}

// Recolor solid fill of a shape contentLayer while leaving stroke attributes intact.
function setVectorLayerFillRGB(doc, layer, r, g, b) {
    selectSingleLayer(doc, layer);
    var setD = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putEnumerated(sID("contentLayer"), cID("Ordn"), cID("Trgt"));
    setD.putReference(cID("null"), ref);
    var clrWrap = new ActionDescriptor();
    setDescRGB(clrWrap, cID("Clr "), r, g, b);
    setD.putObject(cID("T   "), sID("solidColorLayer"), clrWrap);
    executeAction(cID("setd"), setD, DialogModes.NO);
    return true;
}

// Replace color stops of a GRADIENTFILL contentLayer while keeping angle, scale, type, and transparency intact.
// stops: array of [r, g, b, location(0..4096)]
function recolorGradientFillLayerAM(doc, layer, stops) {
    if (!layer || !stops || stops.length < 2) return false;
    selectSingleLayer(doc, layer);
    var lr = new ActionReference();
    lr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var ld = executeActionGet(lr);
    if (!ld.hasKey(sID("adjustment"))) return false;
    var adjList = ld.getList(sID("adjustment"));
    if (adjList.count === 0) return false;
    var gradLayerDesc = adjList.getObjectValue(0);
    if (!gradLayerDesc.hasKey(cID("Grad"))) return false;
    var gradDesc = gradLayerDesc.getObjectValue(cID("Grad"));

    var clrList = new ActionList();
    for (var i = 0; i < stops.length; i++) {
        var sp = stops[i];
        var cs = new ActionDescriptor();
        var co = new ActionDescriptor();
        co.putDouble(cID("Rd  "), sp[0]);
        co.putDouble(cID("Grn "), sp[1]);
        co.putDouble(cID("Bl  "), sp[2]);
        cs.putObject(cID("Clr "), cID("RGBC"), co);
        cs.putEnumerated(cID("Type"), cID("Clry"), cID("UsrS"));
        cs.putInteger(cID("Lctn"), Math.round(sp[3]));
        cs.putInteger(cID("Mdpn"), 50);
        clrList.putObject(cID("Clrt"), cs);
    }
    gradDesc.putList(cID("Clrs"), clrList);
    gradLayerDesc.putObject(cID("Grad"), cID("Grdn"), gradDesc);

    var setD = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putEnumerated(sID("contentLayer"), cID("Ordn"), cID("Trgt"));
    setD.putReference(cID("null"), ref);
    setD.putObject(cID("T   "), sID("gradientLayer"), gradLayerDesc);
    executeAction(cID("setd"), setD, DialogModes.NO);
    return true;
}

// Apply or update Photoshop layerEffects (frameFX stroke and/or outerGlow) on an ArtLayer or LayerSet.
function setLayerEffectsAM(doc, targetItem, fxSpec) {
    if (!targetItem || !fxSpec) return false;
    selectSingleLayer(doc, targetItem);
    var lr = new ActionReference();
    lr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var lDesc = executeActionGet(lr);
    var kLefx = sID("layerEffects");
    var fx = lDesc.hasKey(kLefx) ? lDesc.getObjectValue(kLefx) : new ActionDescriptor();
    var kScl = sID("scale");
    if (!fx.hasKey(kScl)) {
        var sclPct = (doc.resolution > 0) ? (doc.resolution / 72.0 * 100.0) : 100.0;
        fx.putUnitDouble(kScl, cID("#Prc"), sclPct);
    }

    if (fxSpec.stroke) {
        var st = fxSpec.stroke;
        var fr = new ActionDescriptor();
        fr.putBoolean(sID("enabled"), true);
        fr.putBoolean(sID("present"), true);
        fr.putBoolean(sID("showInDialog"), true);
        fr.putEnumerated(sID("style"), sID("frameStyle"), sID(st.style || "outsetFrame"));
        fr.putEnumerated(sID("paintType"), sID("frameFill"), sID("solidColor"));
        fr.putEnumerated(sID("mode"), sID("blendMode"), sID(st.mode || "normal"));
        fr.putUnitDouble(sID("opacity"), cID("#Prc"), (st.opacity !== undefined && st.opacity !== null) ? st.opacity : 100.0);
        fr.putUnitDouble(sID("size"), cID("#Pxl"), st.size);
        setDescRGB(fr, cID("Clr "), st.rgb[0], st.rgb[1], st.rgb[2]);
        fr.putBoolean(sID("overprint"), false);
        fx.putObject(sID("frameFX"), sID("frameFX"), fr);
    }

    if (fxSpec.outer_glow) {
        var glSpec = fxSpec.outer_glow;
        var kOrGl = sID("outerGlow");
        var hasExistingGl = fx.hasKey(kOrGl);
        var gl = hasExistingGl ? fx.getObjectValue(kOrGl) : new ActionDescriptor();
        gl.putBoolean(sID("enabled"), true);
        gl.putBoolean(sID("present"), true);
        gl.putBoolean(sID("showInDialog"), true);
        if (!hasExistingGl || glSpec.mode !== undefined) {
            gl.putEnumerated(sID("mode"), sID("blendMode"), sID(glSpec.mode || "normal"));
        }
        setDescRGB(gl, cID("Clr "), glSpec.rgb[0], glSpec.rgb[1], glSpec.rgb[2]);
        if (!hasExistingGl || glSpec.opacity !== undefined) {
            gl.putUnitDouble(sID("opacity"), cID("#Prc"), (glSpec.opacity !== undefined && glSpec.opacity !== null) ? glSpec.opacity : 60.0);
        }
        if (!hasExistingGl || glSpec.technique !== undefined) {
            gl.putEnumerated(sID("glowTechnique"), sID("matteTechnique"), sID(glSpec.technique || "softMatte"));
        }
        if (!hasExistingGl || glSpec.choke !== undefined) {
            gl.putUnitDouble(sID("chokeMatte"), cID("#Pxl"), (glSpec.choke !== undefined && glSpec.choke !== null) ? glSpec.choke : 0.0);
        }
        if (glSpec.blur !== undefined && glSpec.blur !== null) {
            gl.putUnitDouble(sID("blur"), cID("#Pxl"), glSpec.blur);
        } else if (!hasExistingGl) {
            gl.putUnitDouble(sID("blur"), cID("#Pxl"), 10.0);
        }
        if (!hasExistingGl) {
            gl.putUnitDouble(sID("noise"), cID("#Prc"), 0.0);
            gl.putUnitDouble(sID("shadingNoise"), cID("#Prc"), 0.0);
            gl.putBoolean(sID("antiAlias"), (glSpec.anti_alias !== undefined) ? !!glSpec.anti_alias : true);
        }
        if (!hasExistingGl || glSpec.range !== undefined) {
            gl.putUnitDouble(sID("inputRange"), cID("#Prc"), (glSpec.range !== undefined && glSpec.range !== null) ? glSpec.range : 50.0);
        }
        fx.putObject(kOrGl, kOrGl, gl);
    }

    if (fxSpec.color_overlay) {
        var coSpec = fxSpec.color_overlay;
        var kSoFi = sID("solidFill");
        var co = new ActionDescriptor();
        co.putBoolean(sID("enabled"), true);
        co.putBoolean(sID("present"), true);
        co.putBoolean(sID("showInDialog"), true);
        co.putEnumerated(sID("mode"), sID("blendMode"), sID(coSpec.mode || "normal"));
        co.putUnitDouble(sID("opacity"), cID("#Prc"), (coSpec.opacity !== undefined && coSpec.opacity !== null) ? coSpec.opacity : 100.0);
        setDescRGB(co, cID("Clr "), coSpec.rgb[0], coSpec.rgb[1], coSpec.rgb[2]);
        fx.putObject(kSoFi, kSoFi, co);
    }

    var setFx = new ActionDescriptor();
    var fxRef = new ActionReference();
    fxRef.putProperty(cID("Prpr"), cID("Lefx"));
    fxRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    setFx.putReference(cID("null"), fxRef);
    setFx.putObject(cID("T   "), cID("Lefx"), fx);
    executeAction(cID("setd"), setFx, DialogModes.NO);
    return true;
}

// Remove Photoshop layerEffects completely from a layer using clearStyle.
function removeLayerEffectsAM(doc, layer) {
    if (!layer) return false;
    selectSingleLayer(doc, layer);
    try {
        var lr = new ActionReference();
        lr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        var ld = executeActionGet(lr);
        if (!ld.hasKey(sID("layerEffects"))) return true;
        var clrD = new ActionDescriptor();
        var clrR = new ActionReference();
        clrR.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        clrD.putReference(cID("null"), clrR);
        executeAction(sID("clearStyle"), clrD, DialogModes.NO);
        return true;
    } catch (eClr) {}
    return false;
}

// Strip unintended dirty text layer effects (bevelEmboss, innerShadow, chromeFX/satin, patternFill)
// while preserving intentional stroke/outerGlow/dropShadow/solidFill/gradientFill.
function sanitizeDirtyLayerEffectsAM(doc, layer) {
    if (!layer) return null;
    try {
        selectSingleLayer(doc, layer);
        var lr = new ActionReference();
        lr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        var ld = executeActionGet(lr);
        var kLefx = sID("layerEffects");
        if (!ld.hasKey(kLefx)) return null;
        var fx = ld.getObjectValue(kLefx);
        var dirtySpecs = [
            { key: cID("ebbl"), name: "bevelEmboss" },
            { key: sID("bevelEmboss"), name: "bevelEmboss" },
            { key: cID("IrSh"), name: "innerShadow" },
            { key: sID("innerShadow"), name: "innerShadow" },
            { key: sID("innerShadowMulti"), name: "innerShadow" },
            { key: cID("ChFX"), name: "chromeFX" },
            { key: sID("chromeFX"), name: "chromeFX" },
            { key: sID("patternFill"), name: "patternFill" }
        ];
        var kEnab = sID("enabled");
        var removed = [];
        var seenName = {};
        var hasDirtyEnabled = false;
        for (var i = 0; i < dirtySpecs.length; i++) {
            var dk = dirtySpecs[i].key;
            var dname = dirtySpecs[i].name;
            if (!fx.hasKey(dk)) continue;
            var vt = fx.getType(dk);
            var isEn = false;
            if (vt === DescValueType.OBJECTTYPE) {
                var sub = fx.getObjectValue(dk);
                if (!sub.hasKey(kEnab) || sub.getBoolean(kEnab)) isEn = true;
            } else if (vt === DescValueType.LISTTYPE) {
                var lst = fx.getList(dk);
                for (var j = 0; j < lst.count; j++) {
                    try {
                        var it = lst.getObjectValue(j);
                        if (!it.hasKey(kEnab) || it.getBoolean(kEnab)) { isEn = true; break; }
                    } catch (eItem) {}
                }
            }
            if (isEn) {
                hasDirtyEnabled = true;
                if (!seenName[dname]) {
                    seenName[dname] = true;
                    removed.push(dname);
                }
            }
        }
        if (!hasDirtyEnabled) return null;
        for (var i2 = 0; i2 < dirtySpecs.length; i2++) {
            var dk2 = dirtySpecs[i2].key;
            if (fx.hasKey(dk2)) {
                try { fx.erase(dk2); } catch (eEr) {}
            }
        }
        var setFx = new ActionDescriptor();
        var fxRef = new ActionReference();
        fxRef.putProperty(cID("Prpr"), cID("Lefx"));
        fxRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        setFx.putReference(cID("null"), fxRef);
        setFx.putObject(cID("T   "), cID("Lefx"), fx);
        executeAction(cID("setd"), setFx, DialogModes.NO);
        return removed;
    } catch (eSan) {}
    return null;
}

function resizeVectorFrameBox(doc, frameLayer, targetW, targetH, cx, cy, noEffects) {
    var bboxFn = noEffects ? getLayerBBoxNoEffects : getLayerBBox;
    var bF0 = bboxFn(frameLayer);
    doc.activeLayer = frameLayer;
    var df = new ActionDescriptor();
    var rf = new ActionReference();
    rf.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    df.putReference(cID("null"), rf);
    df.putEnumerated(cID("FTcs"), cID("QCSt"), cID("Qcsa"));
    df.putUnitDouble(cID("Wdth"), cID("#Prc"), (targetW / Math.max(1, bF0.w)) * 100.0);
    df.putUnitDouble(cID("Hght"), cID("#Prc"), (targetH / Math.max(1, bF0.h)) * 100.0);
    df.putBoolean(sID("scaleStyles"), false);
    executeAction(cID("Trnf"), df, DialogModes.NO);
    var bF1 = bboxFn(frameLayer);
    safeTranslate(frameLayer, cx - bF1.cx, cy - bF1.cy);
    return bboxFn(frameLayer);
}

function hasArtLayerAbove(doc, layer) {
    for (var i = 0; i < doc.layers.length; i++) {
        var topL = doc.layers[i];
        if (topL === layer) return false;
        if (topL.typename === "ArtLayer" && topL.visible && topL.kind !== LayerKind.TEXT) return true;
    }
    return false;
}

// Find enclosing SOLIDFILL/shape frame box for a text layer
function findEnclosingFrameObj(origBox, layerParent, frameLayers) {
    if (!origBox || !frameLayers || frameLayers.length === 0) return null;
    var bestSame = null;
    var bestSameArea = 1e15;
    var bestAny = null;
    var bestAnyArea = 1e15;
    for (var i = 0; i < frameLayers.length; i++) {
        var fl = frameLayers[i];
        var f = fl.bbox;
        var matched = (
            f.left <= origBox.left + 4 &&
            f.right >= origBox.right - 4 &&
            f.top <= origBox.top + 4 &&
            f.bottom >= origBox.bottom - 4 &&
            (f.w - origBox.w) <= 60 &&
            (f.h - origBox.h) <= 120
        );
        if (!matched && fl.layer && fl.layer.kind === LayerKind.SOLIDFILL) {
            var fnm = trimStr(fl.layer.name);
            if (fnm === "框" || startsWith(fnm, "框 ") || fnm === "竖排" || startsWith(fnm, "矩形")) {
                var ix0 = Math.max(f.left, origBox.left);
                var iy0 = Math.max(f.top, origBox.top);
                var ix1 = Math.min(f.right, origBox.right);
                var iy1 = Math.min(f.bottom, origBox.bottom);
                if (ix1 > ix0 && iy1 > iy0) {
                    var interArea = (ix1 - ix0) * (iy1 - iy0);
                    var textArea = Math.max(1.0, origBox.w * origBox.h);
                    if (interArea / textArea >= 0.82) {
                        if (f.h > f.w * 1.4) {
                            matched = (
                                f.left <= origBox.left + 4 &&
                                f.right >= origBox.right - 4 &&
                                f.top <= origBox.top + 6 &&
                                f.bottom >= origBox.bottom - 40 &&
                                (f.w - origBox.w) <= 60 &&
                                (f.h - origBox.h) <= 260
                            );
                        } else if (f.w > f.h * 1.4) {
                            matched = (
                                f.top <= origBox.top + 4 &&
                                f.bottom >= origBox.bottom - 4 &&
                                f.left <= origBox.left + 6 &&
                                f.right >= origBox.right - 40 &&
                                (f.h - origBox.h) <= 60 &&
                                (f.w - origBox.w) <= 260
                            );
                        }
                    }
                }
            }
        }
        if (matched) {
            if (fl.parent === layerParent) {
                if (fl.area < bestSameArea) {
                    bestSameArea = fl.area;
                    bestSame = fl;
                }
            }
            if (fl.area < bestAnyArea) {
                bestAnyArea = fl.area;
                bestAny = fl;
            }
        }
    }
    return bestSame || bestAny;
}

// Lightweight symmetric-padding resize for an enclosing SOLIDFILL vector frame after text edit
function fitEnclosingVectorFrame(doc, textLayer, frameLayer, origTextBox, origFrameBox, padX, padY) {
    if (!doc || !textLayer || !frameLayer || frameLayer.kind !== LayerKind.SOLIDFILL) return null;
    var curT = getLayerBBox(textLayer);
    var f0 = origFrameBox || getLayerBBoxNoEffects(frameLayer);
    var t0 = origTextBox || curT;
    var px = (padX !== undefined && padX !== null && padX >= 0) ? padX : Math.max(6.0, (f0.w - t0.w) * 0.5);
    var py = (padY !== undefined && padY !== null && padY >= 0) ? padY : Math.max(6.0, (f0.h - t0.h) * 0.5);
    var targetW = Math.max(f0.w * 0.5, curT.w + px * 2.0);
    var targetH = Math.max(f0.h * 0.5, curT.h + py * 2.0);
    var newFB = resizeVectorFrameBox(doc, frameLayer, targetW, targetH, f0.cx, f0.cy, true);
    safeTranslate(textLayer, newFB.cx - curT.cx, newFB.cy - curT.cy);
    return newFB;
}

// Export flattened 8-bit lossless ZIP TIFF (RGB or Grayscale) with embedded ICC profile
// so Photoshop preserves Grayscale Dot Gain / sRGB profiles that PNGSaveOptions strips.
function exportFlatLosslessTiff(doc, outFile, targetW, targetH) {
    if (!outFile.parent.exists) outFile.parent.create();
    var flatDoc = doc.duplicate("__lossless_tif__", true);
    try {
        flatDoc.flatten();
        if (targetW && targetH) {
            flatDoc.resizeImage(UnitValue(targetW, "px"), UnitValue(targetH, "px"), null, ResampleMethod.BICUBICSHARPER);
        }
        if (flatDoc.mode === DocumentMode.CMYK) {
            flatDoc.changeMode(ChangeMode.RGB);
        }
        if (flatDoc.bitsPerChannel !== BitsPerChannelType.EIGHT) {
            flatDoc.bitsPerChannel = BitsPerChannelType.EIGHT;
        }
        var tiffOpts = new TiffSaveOptions();
        tiffOpts.imageCompression = TIFFEncoding.TIFFZIP;
        tiffOpts.layers = false;
        tiffOpts.embedColorProfile = true;
        flatDoc.saveAs(outFile, tiffOpts, true, Extension.LOWERCASE);
    } finally {
        flatDoc.close(SaveOptions.DONOTSAVECHANGES);
    }
}

// Backward-compatible wrapper alias
function exportFlatLosslessPng(doc, outFile, targetW, targetH) {
    return exportFlatLosslessTiff(doc, outFile, targetW, targetH);
}

// Legacy Photoshop JPEG export path (only used when --legacy-ps-jpg is explicitly requested).
function exportFlatLegacyJpg(doc, outJpgFile, quality, targetW, targetH) {
    if (!outJpgFile.parent.exists) outJpgFile.parent.create();
    var jpgDoc = doc.duplicate("__legacy_jpg__", true);
    try {
        jpgDoc.flatten();
        if (targetW && targetH) {
            jpgDoc.resizeImage(UnitValue(targetW, "px"), UnitValue(targetH, "px"), null, ResampleMethod.BICUBICSHARPER);
        }
        var jpgOpts = new JPEGSaveOptions();
        jpgOpts.quality = quality || 10;
        jpgOpts.embedColorProfile = true;
        jpgOpts.formatOptions = FormatOptions.STANDARDBASELINE;
        jpgDoc.saveAs(outJpgFile, jpgOpts, true, Extension.LOWERCASE);
    } finally {
        jpgDoc.close(SaveOptions.DONOTSAVECHANGES);
    }
}
