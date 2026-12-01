// Shared Vertical Vector Bouten (傍点) Engine (auto-split from run_batch.jsx)
// ============================================================================
// VERTICAL BOUTEN (傍点 / 着重号) ENGINE  (2026-11-24)
// ============================================================================
function findLayerBoutenSpecs(task, text) {
    var out = [];
    if (!task || !task.bouten || task.bouten.length === 0 || !text) return out;
    for (var i = 0; i < task.bouten.length; i++) {
        var sp = task.bouten[i];
        if (text.indexOf(sp.needle) >= 0 && text.indexOf(sp.target) >= 0) {
            out.push(sp);
        }
    }
    return out;
}

function getBoutenMinLeadRatio(task, text) {
    var specs = findLayerBoutenSpecs(task, text);
    var maxRatio = 0;
    for (var i = 0; i < specs.length; i++) {
        var r = specs[i].min_lead_ratio || 0;
        if (r > maxRatio) maxRatio = r;
    }
    return maxRatio;
}

function cloneParaDescriptor(pDesc, forceTopAlign) {
    var d = new ActionDescriptor();
    if (pDesc) {
        try { d.fromStream(pDesc.toStream()); } catch (e) {}
    }
    if (forceTopAlign) {
        try { d.putEnumerated(sID("align"), sID("alignmentType"), cID("Left")); } catch (eA) {}
    }
    return d;
}

function buildBoutenMeasureSnap(curSnap, tempText, absOffset, forceTopAlign) {
    var pSrc = null;
    if (curSnap.paraRanges && curSnap.paraRanges.length > 0) {
        pSrc = curSnap.paraRanges[0].pStyleDesc;
        for (var i = 0; i < curSnap.paraRanges.length; i++) {
            var pr = curSnap.paraRanges[i];
            if (absOffset >= pr.from && absOffset < pr.to) {
                pSrc = pr.pStyleDesc;
                break;
            }
        }
    }
    return {
        txt: tempText,
        runs: curSnap.runs,
        transformScale: 1.0,
        orientation: curSnap.orientation,
        justification: forceTopAlign ? "LEFT" : curSnap.justification,
        rotated: curSnap.rotated,
        paraRanges: [{
            from: 0,
            to: tempText.length + 1,
            pStyleDesc: cloneParaDescriptor(pSrc, forceTopAlign)
        }]
    };
}

function sliceRunsForSubstring(runs, absStart, absEnd, dstOffset) {
    var out = [];
    for (var i = 0; i < runs.length; i++) {
        var r = runs[i];
        var s = Math.max(absStart, r.from);
        var e = Math.min(absEnd, r.to);
        if (e <= s) continue;
        var cr = cloneRun(r);
        cr.from = dstOffset + (s - absStart);
        cr.to = dstOffset + (e - absStart);
        out.push(cr);
    }
    if (out.length === 0 && runs.length > 0 && absEnd > absStart) {
        var fb = cloneRun(runs[0]);
        fb.from = dstOffset;
        fb.to = dstOffset + (absEnd - absStart);
        out.push(fb);
    }
    return out;
}

function clearLayerEffectsAM(doc, layer) {
    doc.activeLayer = layer;
    try {
        var ref = new ActionReference();
        ref.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        var d = executeActionGet(ref);
        if (!d.hasKey(sID("layerEffects"))) return;
        var fx = d.getObjectValue(sID("layerEffects"));
        fx.putBoolean(sID("masterFXSwitch"), false);
        var setFx = new ActionDescriptor();
        var fxRef = new ActionReference();
        fxRef.putProperty(cID("Prpr"), cID("Lefx"));
        fxRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
        setFx.putReference(cID("null"), fxRef);
        setFx.putObject(cID("T   "), cID("Lefx"), fx);
        executeAction(cID("setd"), setFx, DialogModes.NO);
    } catch (e1) {}
}

function scaleFrameFxDesc(fr, strokeScale) {
    if (!fr) return fr;
    if (fr.hasKey(sID("enabled")) && !fr.getBoolean(sID("enabled"))) return fr;
    if (fr.hasKey(cID("Sz  "))) {
        var u = fr.getUnitDoubleType(cID("Sz  "));
        var v = fr.getUnitDoubleValue(cID("Sz  "));
        var nv = Math.max(Math.min(v, 2.0), Math.round(v * strokeScale * 10.0) / 10.0);
        fr.putUnitDouble(cID("Sz  "), u, nv);
    }
    return fr;
}

function copyScaledLayerEffectsForBouten(doc, srcLayer, dstLayer, strokeScale) {
    doc.activeLayer = srcLayer;
    var ref = new ActionReference();
    ref.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    var srcDesc = executeActionGet(ref);
    if (!srcDesc.hasKey(sID("layerEffects"))) return;
    var fx = srcDesc.getObjectValue(sID("layerEffects"));
    if (fx.hasKey(sID("masterFXSwitch")) && !fx.getBoolean(sID("masterFXSwitch"))) return;

    var sc = strokeScale || 0.60;
    if (fx.hasKey(sID("frameFX"))) {
        var fr = fx.getObjectValue(sID("frameFX"));
        fx.putObject(sID("frameFX"), sID("frameFX"), scaleFrameFxDesc(fr, sc));
    }
    if (fx.hasKey(sID("frameFXMulti"))) {
        var oldList = fx.getList(sID("frameFXMulti"));
        var newList = new ActionList();
        for (var i = 0; i < oldList.count; i++) {
            var item = oldList.getObjectValue(i);
            newList.putObject(sID("frameFX"), scaleFrameFxDesc(item, sc));
        }
        fx.putList(sID("frameFXMulti"), newList);
    }

    doc.activeLayer = dstLayer;
    var setFx = new ActionDescriptor();
    var fxRef = new ActionReference();
    fxRef.putProperty(cID("Prpr"), cID("Lefx"));
    fxRef.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    setFx.putReference(cID("null"), fxRef);
    setFx.putObject(cID("T   "), cID("Lefx"), fx);
    executeAction(cID("setd"), setFx, DialogModes.NO);
}

function createBoutenShapeLayer(doc, name, circles, rgb) {
    if (!circles || circles.length === 0) return null;
    var c0 = circles[0];
    var mk = new ActionDescriptor();
    var rMk = new ActionReference();
    rMk.putClass(sID("contentLayer"));
    mk.putReference(cID("null"), rMk);
    var usng = new ActionDescriptor();
    var clrWrap = new ActionDescriptor();
    var rgbDesc = new ActionDescriptor();
    rgbDesc.putDouble(cID("Rd  "), rgb[0]);
    rgbDesc.putDouble(cID("Grn "), rgb[1]);
    rgbDesc.putDouble(cID("Bl  "), rgb[2]);
    clrWrap.putObject(cID("Clr "), cID("RGBC"), rgbDesc);
    usng.putObject(cID("Type"), sID("solidColorLayer"), clrWrap);
    var shp0 = new ActionDescriptor();
    shp0.putInteger(sID("unitValueQuadVersion"), 1);
    shp0.putUnitDouble(cID("Top "), cID("#Pxl"), c0.cy - c0.r);
    shp0.putUnitDouble(cID("Left"), cID("#Pxl"), c0.cx - c0.r);
    shp0.putUnitDouble(cID("Btom"), cID("#Pxl"), c0.cy + c0.r);
    shp0.putUnitDouble(cID("Rght"), cID("#Pxl"), c0.cx + c0.r);
    usng.putObject(cID("Shp "), cID("Elps"), shp0);
    mk.putObject(cID("Usng"), sID("contentLayer"), usng);
    executeAction(cID("Mk  "), mk, DialogModes.NO);

    var dotLayer = doc.activeLayer;
    dotLayer.name = name;

    for (var i = 1; i < circles.length; i++) {
        var ci = circles[i];
        var addD = new ActionDescriptor();
        var rPath = new ActionReference();
        rPath.putEnumerated(cID("Path"), cID("Ordn"), cID("Trgt"));
        addD.putReference(cID("null"), rPath);
        var shpN = new ActionDescriptor();
        shpN.putInteger(sID("unitValueQuadVersion"), 1);
        shpN.putUnitDouble(cID("Top "), cID("#Pxl"), ci.cy - ci.r);
        shpN.putUnitDouble(cID("Left"), cID("#Pxl"), ci.cx - ci.r);
        shpN.putUnitDouble(cID("Btom"), cID("#Pxl"), ci.cy + ci.r);
        shpN.putUnitDouble(cID("Rght"), cID("#Pxl"), ci.cx + ci.r);
        addD.putObject(cID("T   "), cID("Elps"), shpN);
        executeAction(cID("AddT"), addD, DialogModes.NO);
    }
    return dotLayer;
}

function removeExistingBoutenLayers(container, layerName) {
    var targetName = layerName + "_傍点";
    if (!container || !container.artLayers) return;
    for (var i = container.artLayers.length - 1; i >= 0; i--) {
        if (container.artLayers[i].name === targetName) {
            try { container.artLayers[i].remove(); } catch (e) {}
        }
    }
}

function applyBoutenForTask(doc, task) {
    if (!task.bouten || task.bouten.length === 0) return 0;
    var curMeta = [];
    collectLayers(doc, [], curMeta, { val: 0 });
    var createdCount = 0;

    for (var mi = 0; mi < curMeta.length; mi++) {
        var m = curMeta[mi];
        if (!m.isText || !m.visible) continue;
        var ly = m.layer;
        var curSnap = readTextSnapshot(doc, ly);
        if (curSnap.orientation !== "vertical") continue;

        var specs = findLayerBoutenSpecs(task, curSnap.txt);
        if (specs.length === 0) continue;

        removeExistingBoutenLayers(ly.parent, ly.name);
        if (ly.parent !== doc) removeExistingBoutenLayers(doc, ly.name);

        var lines = curSnap.txt.split("\r");
        var lineStarts = [];
        var accPos = 0;
        for (var li = 0; li < lines.length; li++) {
            lineStarts.push(accPos);
            accPos += lines[li].length + 1;
        }

        var circles = [];
        var firstMatchAbs = -1;
        var lastInfoStr = "";

        var tmp = ly.duplicate();
        try {
            clearLayerEffectsAM(doc, tmp);
            var realBareBox = getLayerBBox(tmp);
            writeStyledSpans(doc, tmp, curSnap.txt, curSnap.runs, buildBoutenMeasureSnap(curSnap, curSnap.txt, 0, false));
            var rewrittenFullBox = getLayerBBox(tmp);
            var dx0 = realBareBox.left - rewrittenFullBox.left;
            var dy0 = realBareBox.top - rewrittenFullBox.top;

            for (var si = 0; si < specs.length; si++) {
                var spec = specs[si];
                var colIdx = -1;
                var startIdx = -1;
                for (var ci = 0; ci < lines.length; ci++) {
                    var idxFound = lines[ci].indexOf(spec.target);
                    if (idxFound >= 0) {
                        colIdx = ci;
                        startIdx = idxFound;
                        break;
                    }
                }
                if (colIdx < 0) continue;

                var count = spec.target.length;
                var endIdx = startIdx + count - 1;
                var absLineStart = lineStarts[colIdx];
                if (firstMatchAbs < 0) firstMatchAbs = absLineStart + startIdx;

                var prefSpans = [];
                var prefTxt = "";
                for (var pc = 0; pc < colIdx; pc++) {
                    var pCol = "\u3000\r";
                    var pSampleOff = lineStarts[pc] + (lines[pc].length > 1 ? 1 : 0);
                    var pSt = cloneRun(pickStyleAt(curSnap, pSampleOff));
                    pSt.mojiZume = 0.0;
                    pSt.hShiftEm = 0.0;
                    pSt.tracking = 0;
                    pSt.baselineDir = "rotated";
                    pSt.from = prefTxt.length;
                    pSt.to = prefTxt.length + pCol.length;
                    prefSpans.push(pSt);
                    prefTxt += pCol;
                }

                // 1) True top Y & X bounds of emphasized target in colIdx
                var fullColTxt = prefTxt + lines[colIdx];
                var fullColSpans = prefSpans.concat(sliceRunsForSubstring(curSnap.runs, absLineStart, absLineStart + lines[colIdx].length, prefTxt.length));
                writeStyledSpans(doc, tmp, fullColTxt, fullColSpans, buildBoutenMeasureSnap(curSnap, fullColTxt, absLineStart, false));
                var fullColBox = getLayerBBox(tmp);
                var colTop = fullColBox.top + dy0;

                var spacePrefix = "";
                var spaceSample = cloneRun(pickStyleAt(curSnap, absLineStart + startIdx));
                spaceSample.mojiZume = 0.0;
                spaceSample.hShiftEm = 0.0;
                spaceSample.tracking = 0;
                spaceSample.baselineDir = "rotated";
                for (var spk = 0; spk < startIdx; spk++) spacePrefix += "\u3000";
                var targetXTxt = prefTxt + spacePrefix + spec.target;
                var targetXSpans = prefSpans.slice(0);
                if (startIdx > 0) {
                    spaceSample.from = prefTxt.length;
                    spaceSample.to = prefTxt.length + startIdx;
                    targetXSpans.push(spaceSample);
                }
                targetXSpans = targetXSpans.concat(sliceRunsForSubstring(curSnap.runs, absLineStart + startIdx, absLineStart + endIdx + 1, prefTxt.length + startIdx));
                writeStyledSpans(doc, tmp, targetXTxt, targetXSpans, buildBoutenMeasureSnap(curSnap, targetXTxt, absLineStart, false));
                var targetXBox = getLayerBBox(tmp);
                var targetLeft = targetXBox.left + dx0;
                var targetRight = targetXBox.right + dx0;
                var emPx = Math.max(8.0, targetRight - targetLeft);

                var colGap = 9999.0;
                if (colIdx > 0) {
                    var prevPrefSpans = [];
                    var prevPrefTxt = "";
                    for (var ppc = 0; ppc < colIdx - 1; ppc++) {
                        var ppCol = "\u3000\r";
                        var ppSampleOff = lineStarts[ppc] + (lines[ppc].length > 1 ? 1 : 0);
                        var ppSt = cloneRun(pickStyleAt(curSnap, ppSampleOff));
                        ppSt.mojiZume = 0.0;
                        ppSt.hShiftEm = 0.0;
                        ppSt.tracking = 0;
                        ppSt.baselineDir = "rotated";
                        ppSt.from = prevPrefTxt.length;
                        ppSt.to = prevPrefTxt.length + ppCol.length;
                        prevPrefSpans.push(ppSt);
                        prevPrefTxt += ppCol;
                    }
                    var prevAbsStart = lineStarts[colIdx - 1];
                    var prevColTxt = prevPrefTxt + lines[colIdx - 1];
                    var prevColSpans = prevPrefSpans.concat(sliceRunsForSubstring(curSnap.runs, prevAbsStart, prevAbsStart + lines[colIdx - 1].length, prevPrefTxt.length));
                    writeStyledSpans(doc, tmp, prevColTxt, prevColSpans, buildBoutenMeasureSnap(curSnap, prevColTxt, prevAbsStart, false));
                    var prevColBox = getLayerBBox(tmp);
                    var prevColLeft = prevColBox.left + dx0;
                    colGap = prevColLeft - targetRight;
                }

                // 2) Top-aligned per-character Y measurement & least-squares rhythm fit
                writeStyledSpans(doc, tmp, fullColTxt, fullColSpans, buildBoutenMeasureSnap(curSnap, fullColTxt, absLineStart, true));
                var topAlignedColBox = getLayerBBox(tmp);
                var dyAlign = colTop - topAlignedColBox.top;

                var rawCy = [];
                for (var k = startIdx; k <= endIdx; k++) {
                    var subCol = lines[colIdx].substring(0, k + 1);
                    var pfxTxt = prefTxt + subCol;
                    var pfxSpans = prefSpans.concat(sliceRunsForSubstring(curSnap.runs, absLineStart, absLineStart + k + 1, prefTxt.length));
                    writeStyledSpans(doc, tmp, pfxTxt, pfxSpans, buildBoutenMeasureSnap(curSnap, pfxTxt, absLineStart, true));
                    var bk = getLayerBBox(tmp);
                    var charBottom = bk.bottom + dyAlign;

                    var singleCh = lines[colIdx].charAt(k);
                    var chSpans = sliceRunsForSubstring(curSnap.runs, absLineStart + k, absLineStart + k + 1, 0);
                    writeStyledSpans(doc, tmp, singleCh, chSpans, buildBoutenMeasureSnap(curSnap, singleCh, absLineStart, true));
                    var bs = getLayerBBox(tmp);
                    rawCy.push(charBottom - bs.h * 0.5);
                }

                var smoothCy = rawCy.slice(0);
                if (count >= 2) {
                    var meanI = (count - 1) * 0.5;
                    var sumY = 0;
                    for (var yi = 0; yi < count; yi++) sumY += rawCy[yi];
                    var meanY = sumY / count;
                    var num = 0, den = 0;
                    for (var ri = 0; ri < count; ri++) {
                        var di = ri - meanI;
                        num += di * (rawCy[ri] - meanY);
                        den += di * di;
                    }
                    var pitch = (den > 0) ? (num / den) : 0;
                    for (var fi = 0; fi < count; fi++) {
                        smoothCy[fi] = meanY + (fi - meanI) * pitch;
                    }
                }

                var dotRatio = spec.dot_ratio || 0.17;
                var offsetRatio = spec.offset_ratio || 0.27;
                var dotD = Math.max(4.5, emPx * dotRatio);
                var dotR = dotD * 0.5;
                var dotCX = (colIdx === 0)
                    ? (targetRight + emPx * offsetRatio)
                    : (targetRight + Math.min(emPx * offsetRatio, colGap * 0.44));

                for (var oi = 0; oi < count; oi++) {
                    circles.push({ cx: dotCX, cy: smoothCy[oi], r: dotR });
                }
                lastInfoStr = "em=" + emPx.toFixed(1) + " r=" + dotR.toFixed(1) + " cx=" + Math.round(dotCX) + (colIdx > 0 ? (" gap=" + colGap.toFixed(1)) : "");
            }
        } finally {
            try { tmp.remove(); } catch (eRm) {}
        }

        if (circles.length > 0) {
            var colorRgb = (firstMatchAbs >= 0) ? pickStyleAt(curSnap, firstMatchAbs).colorRGB : [0, 0, 0];
            doc.activeLayer = ly;
            var dotLayer = createBoutenShapeLayer(doc, ly.name + "_傍点", circles, colorRgb);
            if (dotLayer) {
                dotLayer.move(ly, ElementPlacement.PLACEBEFORE);
                copyScaledLayerEffectsForBouten(doc, ly, dotLayer, 0.50);
                createdCount++;
                logLine("  BOUTEN: [" + dotLayer.name + "] dots=" + circles.length + " " + lastInfoStr + " realBareH=" + realBareBox.h.toFixed(1) + " rwH=" + rewrittenFullBox.h.toFixed(1));
            }
        }
    }
    return createdCount;
}
