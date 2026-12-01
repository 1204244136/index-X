// Shared Plan-Driven Compositor for Clean Illustrations (includes ../jsx/* modules)
// Expects ../../.cache/typeset/active_plan.jsx (compiled by scripts/plan_runner.py prepare) when run directly.
#include "../jsx/rules_config.jsx"
#include "../jsx/core_ps.jsx"
#include "../jsx/typography_engine.jsx"
#include "../jsx/bouten_engine.jsx"
#include "s3_pentagram.jsx"

if (typeof LIB_ONLY === "undefined" || !LIB_ONLY) {
    $.evalFile(File(File($.fileName).parent.parent.parent.fsName + "/.cache/typeset/active_plan.jsx"));
}

function pushTextWithAutoGloss(spans, text, start, end, baseStyle, mainFont, opts) {
    var ori = opts.orientation || "vertical";
    var gFont = opts.glossFont || mainFont;
    var ascF = opts.asciiFont || mainFont;
    var bFlag = !!baseStyle.syntheticBold;
    if (!opts.autoGloss) {
        if (ori === "vertical" && opts.smartLatin !== false) {
            pushVerticalSmartSpans(spans, text, start, end, baseStyle, mainFont, bFlag, ori, ascF);
        } else if (ori !== "vertical" && horizPunctTsumeFor(mainFont) > 0.0001) {
            pushHorizontalPunctAware(spans, text, start, end, baseStyle, mainFont, bFlag);
        } else {
            pushSpan(spans, start, end, baseStyle, mainFont, bFlag);
        }
        return;
    }
    var seg = text.substring(start, end);
    var reGloss = /（[^）\r]+）/g;
    var last = 0;
    var m;
    while ((m = reGloss.exec(seg)) !== null) {
        if (m.index > last) {
            if (ori === "vertical" && opts.smartLatin !== false) {
                pushVerticalSmartSpans(spans, text, start + last, start + m.index, baseStyle, mainFont, bFlag, ori, ascF);
            } else if (ori !== "vertical" && horizPunctTsumeFor(mainFont) > 0.0001) {
                pushHorizontalPunctAware(spans, text, start + last, start + m.index, baseStyle, mainFont, bFlag);
            } else {
                pushSpan(spans, start + last, start + m.index, baseStyle, mainFont, bFlag);
            }
        }
        if (ori === "vertical" && /^（[？！]+）$/.test(m[0])) {
            pushVerticalSmartWithGlossSpans(spans, text, start + m.index, start + m.index + m[0].length, baseStyle, mainFont, bFlag, ori, ascF);
        } else if (ori === "vertical") {
            pushVerticalGlossSpans(spans, text, start + m.index, start + m.index + m[0].length, baseStyle, gFont, {
                glossSz: opts.glossSz,
                glossTrk: opts.glossTrk,
                parenTsume: opts.parenTsume,
                openTrk: opts.openTrk,
                closeTrk: opts.closeTrk,
                asciiFont: gFont,
                bold: bFlag
            });
        } else {
            var stG = cloneRun(baseStyle);
            stG.sizeVal = (opts.glossSz !== undefined && opts.glossSz !== null) ? opts.glossSz : (baseStyle.sizeVal * 0.68);
            stG.tracking = (opts.glossTrk !== undefined && opts.glossTrk !== null) ? opts.glossTrk : 0;
            pushSpan(spans, start + m.index, start + m.index + m[0].length, stG, gFont, bFlag);
        }
        last = m.index + m[0].length;
    }
    if (last < seg.length) {
        if (ori === "vertical" && opts.smartLatin !== false) {
            pushVerticalSmartSpans(spans, text, start + last, end, baseStyle, mainFont, bFlag, ori, ascF);
        } else if (ori !== "vertical" && horizPunctTsumeFor(mainFont) > 0.0001) {
            pushHorizontalPunctAware(spans, text, start + last, end, baseStyle, mainFont, bFlag);
        } else {
            pushSpan(spans, start + last, end, baseStyle, mainFont, bFlag);
        }
    }
}

function setRGB(desc, key, rgb) {
    var col = new ActionDescriptor();
    col.putDouble(cID("Rd  "), rgb[0]);
    col.putDouble(cID("Grn "), rgb[1]);
    col.putDouble(cID("Bl  "), rgb[2]);
    desc.putObject(key, cID("RGBC"), col);
}

function buildEffectGradient(stops, name) {
    var gradient = new ActionDescriptor();
    gradient.putString(cID("Nm  "), name);
    gradient.putEnumerated(cID("GrdF"), cID("GrdF"), cID("CstS"));
    gradient.putDouble(cID("Intr"), 4096);

    var colors = new ActionList();
    var transparency = new ActionList();
    for (var i = 0; i < stops.length; i++) {
        var stop = stops[i];
        var location = Math.round(stop.position * 4096 / 100);
        var color = new ActionDescriptor();
        setRGB(color, cID("Clr "), stop.color);
        color.putEnumerated(cID("Type"), cID("Clry"), cID("UsrS"));
        color.putInteger(cID("Lctn"), location);
        color.putInteger(cID("Mdpn"), 50);
        colors.putObject(cID("Clrt"), color);

        var alpha = new ActionDescriptor();
        alpha.putUnitDouble(cID("Opct"), cID("#Prc"), stop.opacity !== undefined ? stop.opacity : 100);
        alpha.putInteger(cID("Lctn"), location);
        alpha.putInteger(cID("Mdpn"), 50);
        transparency.putObject(cID("TrnS"), alpha);
    }
    gradient.putList(cID("Clrs"), colors);
    gradient.putList(cID("Trns"), transparency);
    return gradient;
}

function buildGradientOverlay(overlay) {
    var gradientFill = new ActionDescriptor();
    gradientFill.putBoolean(sID("enabled"), true);
    gradientFill.putBoolean(sID("present"), true);
    gradientFill.putBoolean(sID("showInDialog"), true);
    gradientFill.putEnumerated(cID("Md  "), cID("BlnM"), sID(overlay.blendMode || "normal"));
    gradientFill.putUnitDouble(cID("Opct"), cID("#Prc"), overlay.opacity !== undefined ? overlay.opacity : 100);
    gradientFill.putObject(cID("Grad"), cID("Grdn"), buildEffectGradient(overlay.stops, "文字渐变"));
    gradientFill.putUnitDouble(cID("Angl"), cID("#Ang"), overlay.angle !== undefined ? overlay.angle : 0);
    gradientFill.putUnitDouble(cID("Scl "), cID("#Prc"), overlay.scale || 100);
    gradientFill.putEnumerated(cID("Type"), cID("GrdT"), cID("Lnr "));
    gradientFill.putBoolean(cID("Rvrs"), !!overlay.reverse);
    gradientFill.putBoolean(cID("Dthr"), false);
    gradientFill.putBoolean(cID("Algn"), true);
    if (overlay.offsetY !== undefined) {
        var offset = new ActionDescriptor();
        offset.putUnitDouble(cID("Hrzn"), cID("#Prc"), 0);
        offset.putUnitDouble(cID("Vrtc"), cID("#Prc"), overlay.offsetY);
        gradientFill.putObject(cID("Ofst"), cID("Pnt "), offset);
    }
    return gradientFill;
}

function writeEffectsDescriptor(fx) {
    var setD = new ActionDescriptor();
    var setR = new ActionReference();
    setR.putProperty(cID("Prpr"), cID("Lefx"));
    setR.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
    setD.putReference(cID("null"), setR);
    setD.putObject(cID("T   "), cID("Lefx"), fx);
    executeAction(cID("setd"), setD, DialogModes.NO);
}

function applyEffectsDescriptor(doc, layer, eff, deferGradient) {
    if (!eff) return;
    doc.activeLayer = layer;
    var fx = new ActionDescriptor();
    fx.putUnitDouble(sID("scale"), cID("#Prc"), 100.0);

    if (eff.stroke) {
        var fr = new ActionDescriptor();
        fr.putBoolean(sID("enabled"), true);
        fr.putBoolean(sID("present"), true);
        fr.putBoolean(sID("showInDialog"), true);
        var stPos = eff.stroke.position || "centeredFrame"; // centeredFrame | insetFrame | outsetFrame
        fr.putEnumerated(sID("style"), sID("frameStyle"), sID(stPos));
        fr.putEnumerated(sID("paintType"), sID("frameFill"), sID("solidColor"));
        fr.putEnumerated(sID("mode"), sID("blendMode"), cID("Nrml"));
        fr.putUnitDouble(sID("opacity"), cID("#Prc"), eff.stroke.opacity !== undefined ? eff.stroke.opacity : 100.0);
        fr.putUnitDouble(sID("size"), cID("#Pxl"), eff.stroke.size || 2.0);
        setRGB(fr, cID("Clr "), eff.stroke.color || [0, 0, 0]);
        fx.putObject(sID("frameFX"), sID("frameFX"), fr);
    }

    if (eff.dropShadow) {
        var ds = eff.dropShadow;
        var dr = new ActionDescriptor();
        dr.putBoolean(sID("enabled"), true);
        dr.putBoolean(sID("present"), true);
        dr.putBoolean(sID("showInDialog"), true);
        dr.putEnumerated(sID("mode"), sID("blendMode"), sID(ds.blendMode || "multiply"));
        setRGB(dr, cID("Clr "), ds.color || [0, 0, 0]);
        dr.putUnitDouble(sID("opacity"), cID("#Prc"), ds.opacity !== undefined ? ds.opacity : 72.0);
        dr.putBoolean(sID("useGlobalAngle"), false);
        dr.putUnitDouble(sID("localLightingAngle"), cID("#Ang"), ds.angle !== undefined ? ds.angle : 120.0);
        dr.putUnitDouble(sID("distance"), cID("#Pxl"), ds.distance !== undefined ? ds.distance : 5.0);
        dr.putUnitDouble(sID("chokeMatte"), cID("#Pxl"), ds.choke || 0.0);
        dr.putUnitDouble(sID("blur"), cID("#Pxl"), ds.blur !== undefined ? ds.blur : 8.0);
        dr.putUnitDouble(sID("noise"), cID("#Prc"), 0.0);
        dr.putBoolean(sID("antiAlias"), true);
        dr.putBoolean(sID("layerConceals"), true);
        fx.putObject(sID("dropShadow"), sID("dropShadow"), dr);
    }

    if (eff.outerGlow) {
        var og = eff.outerGlow;
        var gl = new ActionDescriptor();
        gl.putBoolean(sID("enabled"), true);
        gl.putBoolean(sID("present"), true);
        gl.putBoolean(sID("showInDialog"), true);
        gl.putEnumerated(sID("mode"), sID("blendMode"), sID(og.blendMode || "normal"));
        if (og.gradient && og.gradient.length >= 2) {
            // For a glow, the gradient runs from the glyph edge to the outside.
            gl.putObject(cID("Grad"), cID("Grdn"), buildEffectGradient(og.gradient, "外发光渐变"));
            gl.putEnumerated(sID("glowTechnique"), sID("matteTechnique"), sID("preciseMatte"));
        } else {
            setRGB(gl, cID("Clr "), og.color || [255, 255, 255]);
        }
        if (og.range !== undefined || og.gradient) {
            gl.putUnitDouble(sID("inputRange"), cID("#Prc"), og.range !== undefined ? og.range : 50.0);
        }
        gl.putUnitDouble(sID("opacity"), cID("#Prc"), og.opacity !== undefined ? og.opacity : 85.0);
        gl.putUnitDouble(sID("chokeMatte"), cID("#Pxl"), og.choke || 0.0);
        gl.putUnitDouble(sID("blur"), cID("#Pxl"), og.blur !== undefined ? og.blur : 10.0);
        gl.putUnitDouble(sID("noise"), cID("#Prc"), 0.0);
        gl.putUnitDouble(sID("shadingNoise"), cID("#Prc"), 0.0);
        gl.putBoolean(sID("antiAlias"), true);
        fx.putObject(sID("outerGlow"), sID("outerGlow"), gl);
    }

    if (eff.gradientOverlay && !deferGradient) {
        fx.putObject(cID("GrFl"), cID("GrFl"), buildGradientOverlay(eff.gradientOverlay));
    }

    writeEffectsDescriptor(fx);
}

function setClonedGroupGradient(doc, clone, spec) {
    var group = findLayerRecursive(clone, spec.group);
    if (!group || group.typename !== "LayerSet") {
        throw new Error("Missing gradient group: " + spec.group);
    }
    var subgroup = spec.replace_gradient_on && findLayerRecursive(group, spec.replace_gradient_on);
    if (spec.replace_gradient_on && !subgroup) {
        throw new Error("Missing gradient subgroup: " + spec.replace_gradient_on);
    }
    var gradientKey = cID("GrFl");
    var effectsKey = cID("Lefx");
    if (subgroup) {
        selectSingleLayer(doc, subgroup);
        var subgroupRef = new ActionReference();
        subgroupRef.putIdentifier(cID("Lyr "), subgroup.id);
        var subgroupDesc = executeActionGet(subgroupRef);
        if (subgroupDesc.hasKey(effectsKey)) {
            var subgroupEffects = subgroupDesc.getObjectValue(effectsKey);
            subgroupEffects.erase(gradientKey);
            writeEffectsDescriptor(subgroupEffects);
        }
    }

    selectSingleLayer(doc, group);
    group.blendMode = BlendMode.NORMAL;
    var groupRef = new ActionReference();
    groupRef.putIdentifier(cID("Lyr "), group.id);
    var groupDesc = executeActionGet(groupRef);
    var groupEffects = groupDesc.hasKey(effectsKey)
        ? groupDesc.getObjectValue(effectsKey) : new ActionDescriptor();
    if (!groupEffects.hasKey(sID("scale"))) groupEffects.putUnitDouble(sID("scale"), cID("#Prc"), 100);
    groupEffects.putObject(gradientKey, gradientKey, buildGradientOverlay(spec));
    writeEffectsDescriptor(groupEffects);
}

function getOrCreateGroup(container, name) {
    if (!name) return container;
    for (var i = 0; i < container.layerSets.length; i++) {
        if (container.layerSets[i].name === name) return container.layerSets[i];
    }
    var g = container.layerSets.add();
    g.name = name;
    return g;
}

function moveLayerIntoGroup(layer, targetGroup, placementLayer, placementMode) {
    if (placementLayer) {
        try {
            layer.move(placementLayer, placementMode || ElementPlacement.PLACEAFTER);
            return;
        } catch (e1) {}
    }
    if (layer.parent !== targetGroup) {
        var anchor = targetGroup.artLayers.add();
        anchor.name = "__tmp_anchor__";
        try {
            layer.move(anchor, ElementPlacement.PLACEBEFORE);
        } finally {
            try { anchor.remove(); } catch (e2) {}
        }
    }
}

function findLayerRecursive(container, targetName) {
    for (var i = 0; i < container.layers.length; i++) {
        var ly = container.layers[i];
        if (ly.name === targetName) return ly;
        if (ly.typename === "LayerSet") {
            var hit = findLayerRecursive(ly, targetName);
            if (hit) return hit;
        }
    }
    return null;
}

function rasterizeSpecialsRecursive(item) {
    if (item.typename === "LayerSet") {
        for (var i = 0; i < item.layers.length; i++) {
            rasterizeSpecialsRecursive(item.layers[i]);
        }
    } else if (item.kind !== LayerKind.TEXT) {
        try { item.rasterize(RasterizeType.ENTIRELAYER); } catch (e) {}
    }
}

function positionByAnchor(layer, anchor, x, y) {
    var b = getLayerBBox(layer);
    var curX = b.left, curY = b.top;
    if (anchor === "center") { curX = b.cx; curY = b.cy; }
    else if (anchor === "top-right") { curX = b.right; curY = b.top; }
    else if (anchor === "top-center") { curX = b.cx; curY = b.top; }
    else if (anchor === "bottom-left") { curX = b.left; curY = b.bottom; }
    else if (anchor === "bottom-center") { curX = b.cx; curY = b.bottom; }
    else if (anchor === "bottom-right") { curX = b.right; curY = b.bottom; }
    safeTranslate(layer, x - curX, y - curY);
    return getLayerBBox(layer);
}

function createSolidFillRect(doc, l, t, r, b, fillRGB) {
    var mk = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putClass(sID("contentLayer"));
    mk.putReference(cID("null"), ref);

    var usingDesc = new ActionDescriptor();
    var clrWrap = new ActionDescriptor();
    setRGB(clrWrap, cID("Clr "), fillRGB || [255, 255, 255]);
    usingDesc.putObject(cID("Type"), sID("solidColorLayer"), clrWrap);

    var shp = new ActionDescriptor();
    shp.putInteger(sID("unitValueQuadVersion"), 1);
    shp.putUnitDouble(cID("Top "), cID("#Pxl"), t);
    shp.putUnitDouble(cID("Left"), cID("#Pxl"), l);
    shp.putUnitDouble(cID("Btom"), cID("#Pxl"), b);
    shp.putUnitDouble(cID("Rght"), cID("#Pxl"), r);
    usingDesc.putObject(cID("Shp "), cID("Rctn"), shp);

    mk.putObject(cID("Usng"), sID("contentLayer"), usingDesc);
    executeAction(cID("Mk  "), mk, DialogModes.NO);
    return doc.activeLayer;
}

function polygonPath(points) {
    var path = [];
    for (var i = 0; i < points.length; i++) {
        var point = new PathPointInfo();
        point.anchor = points[i];
        point.leftDirection = points[i];
        point.rightDirection = points[i];
        point.kind = PointKind.CORNERPOINT;
        path.push(point);
    }
    return path;
}

function ellipsePath(spec, inset) {
    var rotation = spec.rotation * Math.PI / 180;
    var cosRotation = Math.cos(rotation);
    var sinRotation = Math.sin(rotation);
    var rx = spec.rx - inset;
    var ry = spec.ry - inset;
    var points = [];
    var steps = 96;
    for (var i = 0; i < steps; i++) {
        var angle = i * 2 * Math.PI / steps;
        var x = rx * Math.cos(angle);
        var y = ry * Math.sin(angle);
        points.push([spec.cx + x * cosRotation - y * sinRotation, spec.cy + x * sinRotation + y * cosRotation]);
    }
    return polygonPath(points);
}

function closedSubpath(points, operation) {
    var subpath = new SubPathInfo();
    subpath.closed = true;
    subpath.operation = operation;
    subpath.entireSubPath = points;
    return subpath;
}

function createVectorShape(doc, spec) {
    var paths = [];
    if (spec.ellipse) {
        paths.push(closedSubpath(ellipsePath(spec.ellipse, 0), ShapeOperation.SHAPEADD));
        paths.push(closedSubpath(ellipsePath(spec.ellipse, spec.ellipse.width), ShapeOperation.SHAPESUBTRACT));
    } else {
        paths.push(closedSubpath(polygonPath(spec.points), ShapeOperation.SHAPEADD));
    }
    var workPath = doc.pathItems.add("__compose_shape__", paths);
    try {
        workPath.select();
        var make = new ActionDescriptor();
        var ref = new ActionReference();
        ref.putClass(sID("contentLayer"));
        make.putReference(cID("null"), ref);
        var usingDesc = new ActionDescriptor();
        var color = new ActionDescriptor();
        setRGB(color, cID("Clr "), spec.fill_color);
        usingDesc.putObject(cID("Type"), sID("solidColorLayer"), color);
        make.putObject(cID("Usng"), sID("contentLayer"), usingDesc);
        executeAction(cID("Mk  "), make, DialogModes.NO);
        var layer = doc.activeLayer;
        layer.name = spec.name;
        return layer;
    } finally {
        workPath.remove();
    }
}

function applyFlushAuthorCredit(doc, ly, spec, rootGroup) {
    var authFont = resolveFontPS(spec.font_candidates || [spec.font || "DengXian", "SourceHanSansCN-Regular"]);
    var sz1 = spec.size || 56.0;
    var sz2a = spec.line2_prefix_size || 29.0;
    var sz2b = spec.line2_name_size || 34.0;
    var ld2 = spec.line2_leading || 40.0;
    var trk2 = spec.line2_tracking || 400;
    var clr = spec.color || [0, 0, 0];

    var lines = String(spec.text).split("\r");
    var line1 = lines[0] || "镰池和马";
    var line2 = lines[1] || "插画/灰村清孝";
    var slashIdx = line2.indexOf("/");
    if (slashIdx < 0) slashIdx = 0; else slashIdx += 1;

    var st1 = { font: authFont, sizeVal: sz1, sizeUnit: cID("#Pnt"), tracking: 0, autoLeading: true, colorRGB: clr, syntheticBold: !!spec.bold };
    var st2a = { font: authFont, sizeVal: sz2a, sizeUnit: cID("#Pnt"), tracking: trk2, autoLeading: false, leadingVal: ld2, colorRGB: clr, syntheticBold: !!spec.bold };
    var st2b = { font: authFont, sizeVal: sz2b, sizeUnit: cID("#Pnt"), tracking: trk2, autoLeading: false, leadingVal: ld2, colorRGB: clr, syntheticBold: !!spec.bold };

    var w2 = 240, w1_0 = 200;
    var tmp = doc.artLayers.add();
    tmp.kind = LayerKind.TEXT;
    try {
        tmp.textItem.contents = line2;
        writePlanStyledSpans(doc, tmp, line2, [
            cloneRun(st2a, authFont, !!spec.bold, null, trk2),
            cloneRun(st2b, authFont, !!spec.bold, null, trk2)
        ], { align: "LEFT", leadingAbove: true });
        var spT2 = [cloneRun(st2a), cloneRun(st2b)];
        spT2[0].from = 0; spT2[0].to = slashIdx;
        spT2[1].from = slashIdx; spT2[1].to = line2.length + 1;
        writePlanStyledSpans(doc, tmp, line2, spT2, { align: "LEFT", leadingAbove: true });
        w2 = getLayerBBox(tmp).w;

        var spT1 = cloneRun(st1); spT1.from = 0; spT1.to = line1.length + 1;
        writePlanStyledSpans(doc, tmp, line1, [spT1], { align: "LEFT", leadingAbove: true });
        w1_0 = getLayerBBox(tmp).w;
    } finally {
        try { tmp.remove(); } catch (eTmp) {}
    }

    var nGap = Math.max(1, line1.length - 1);
    var authTxt = line1 + "\r" + line2;
    var l1End = line1.length + 1;
    function makeSpans(trkVal) {
        var sA = cloneRun(st1); sA.from = 0; sA.to = line1.length - 1; sA.tracking = trkVal;
        var sB = cloneRun(st1); sB.from = line1.length - 1; sB.to = l1End; sB.tracking = 0;
        var sC = cloneRun(st2a); sC.from = l1End; sC.to = l1End + slashIdx;
        var sD = cloneRun(st2b); sD.from = l1End + slashIdx; sD.to = authTxt.length + 1;
        return [sA, sB, sC, sD];
    }

    var trk1 = Math.max(-200, Math.min(550, Math.round(((w2 - w1_0) / nGap) / (w1_0 / Math.max(1, line1.length)) * 1000.0)));
    writePlanStyledSpans(doc, ly, authTxt, makeSpans(trk1), { align: "LEFT", leadingAbove: true });
    var bA = getLayerBBox(ly);
    if (Math.abs(bA.w - w2) > 3) {
        trk1 = Math.max(-200, Math.min(550, trk1 + Math.round(((w2 - bA.w) / nGap) / (w1_0 / Math.max(1, line1.length)) * 1000.0)));
        writePlanStyledSpans(doc, ly, authTxt, makeSpans(trk1), { align: "LEFT", leadingAbove: true });
    }
}

function buildTextLayer(doc, spec, rootGroup) {
    var ly = doc.artLayers.add();
    ly.name = spec.name || "文本";
    ly.kind = LayerKind.TEXT;
    var ori = spec.orientation || "vertical";
    if (ori === "vertical") {
        ly.textItem.direction = Direction.VERTICAL;
    } else {
        ly.textItem.direction = Direction.HORIZONTAL;
    }
    if (spec.area_w && spec.area_h) {
        ly.textItem.kind = TextType.PARAGRAPHTEXT;
        ly.textItem.width = UnitValue(spec.area_w, "px");
        ly.textItem.height = UnitValue(spec.area_h, "px");
    }
    ly.textItem.position = [UnitValue(Math.round(doc.width.as("px") * 0.25), "px"), UnitValue(Math.round(doc.height.as("px") * 0.25), "px")];
    ly.textItem.contents = "A";

    moveLayerIntoGroup(ly, rootGroup);

    if (spec.flush_author) {
        applyFlushAuthorCredit(doc, ly, spec, rootGroup);
    } else {
        var unit = (spec.size_unit === "#Pxl" || spec.size_unit === "px") ? cID("#Pxl") : cID("#Pnt");
        var baseFont = resolveFontPS(spec.font_candidates || [spec.font || "SourceHanSansCN-Regular"]);
        var asciiF = spec.ascii_font ? resolveFontPS([spec.ascii_font]) : baseFont;
        var glossF = spec.gloss_font ? resolveFontPS([spec.gloss_font]) : baseFont;
        var baseStyle = {
            font: baseFont,
            sizeVal: spec.size || 24.0,
            sizeUnit: unit,
            tracking: spec.tracking || 0,
            autoLeading: !(spec.leading && spec.leading > 0),
            leadingVal: spec.leading || 0,
            leadingUnit: unit,
            colorRGB: spec.color || [0, 0, 0],
            syntheticBold: !!spec.bold,
            syntheticItalic: !!spec.italic,
            hScale: spec.h_scale || 100.0,
            vScale: spec.v_scale || 100.0,
            mojiZume: 0.0,
            tcyFirstTsume: COMPOSE_PLAN.tcy_first_tsume,
            hShiftEm: 0.0,
            baselineDir: (ori === "vertical") ? "rotated" : null
        };

        var spans = [];
        var txt = String(spec.text || "");
        var hasExplicitSpans = !!(spec.spans && spec.spans.length > 0);
        if (ori === "vertical" && spec.auto_tcy !== false && !hasExplicitSpans) {
            txt = insertVerticalTcyBreaks(txt);
        }
        if (hasExplicitSpans) {
            for (var si = 0; si < spec.spans.length; si++) {
                var spDef = spec.spans[si];
                var stC = cloneRun(baseStyle);
                stC.from = spDef.from;
                stC.to = spDef.to;
                if (spDef.font) stC.font = resolveFontPS([spDef.font]);
                if (spDef.size !== undefined) stC.sizeVal = spDef.size;
                if (spDef.tracking !== undefined) stC.tracking = spDef.tracking;
                if (spDef.color) stC.colorRGB = spDef.color;
                if (spDef.bold !== undefined) stC.syntheticBold = !!spDef.bold;
                if (spDef.italic !== undefined) stC.syntheticItalic = !!spDef.italic;
                if (spDef.mojiZume !== undefined) stC.mojiZume = spDef.mojiZume;
                if (spDef.hShiftEm !== undefined) stC.hShiftEm = spDef.hShiftEm;
                if (spDef.baselineDir !== undefined) stC.baselineDir = spDef.baselineDir;
                if (spDef.leading !== undefined && spDef.leading > 0) {
                    stC.autoLeading = false;
                    stC.leadingVal = spDef.leading;
                }
                spans.push(stC);
            }
        } else {
            pushTextWithAutoGloss(spans, txt, 0, txt.length, baseStyle, baseFont, {
                orientation: ori,
                autoGloss: (spec.auto_gloss !== false && txt.indexOf("（") >= 0),
                smartLatin: spec.vertical_smart_latin,
                glossFont: glossF,
                asciiFont: asciiF,
                glossSz: spec.gloss_size,
                glossTrk: spec.gloss_tracking,
                parenTsume: spec.paren_tsume,
                openTrk: spec.open_trk,
                closeTrk: spec.close_trk
            });
        }
        spans = applyMissingGlyphFallbacks(spans, txt);
        writePlanStyledSpans(doc, ly, txt, spans, {
            align: spec.align || "LEFT",
            leadingAbove: !!spec.leading_above,
            kinsoku: !!spec.kinsoku
        });
    }

    if (spec.rotation && Math.abs(spec.rotation) > 0.05) {
        ly.rotate(spec.rotation, AnchorPosition.MIDDLECENTER);
    }
    if (spec.effects) {
        applyEffectsDescriptor(doc, ly, spec.effects, true);
    }

    var box = positionByAnchor(ly, spec.anchor || "top-left", spec.x || 0, spec.y || 0);
    if (spec.effects && spec.effects.gradientOverlay) {
        // Photoshop must calculate the gradient against the final text position.
        applyEffectsDescriptor(doc, ly, spec.effects);
    }
    return { layer: ly, bbox: box };
}

function main() {
    var saveDialogs = app.displayDialogs;
    var saveUnits = app.preferences.rulerUnits;
    app.displayDialogs = DialogModes.NO;
    app.preferences.rulerUnits = Units.PIXELS;

    initFontCache();
    var baseFile = File(COMPOSE_PLAN.base_image);
    if (!baseFile.exists) {
        app.preferences.rulerUnits = saveUnits;
        app.displayDialogs = saveDialogs;
        throw new Error("Missing base_image: " + COMPOSE_PLAN.base_image);
    }

    var doc = app.open(baseFile);
    var reportLines = [];
    try {
        if (COMPOSE_PLAN.target_dpi && COMPOSE_PLAN.target_dpi > 0) {
            doc.resizeImage(undefined, undefined, COMPOSE_PLAN.target_dpi, ResampleMethod.NONE);
        }
        reportLines.push("DOC: " + Math.round(doc.width.as("px")) + "x" + Math.round(doc.height.as("px")) + " dpi=" + doc.resolution);

        var topGroupName = COMPOSE_PLAN.root_group || "嵌字";
        var topGroup = getOrCreateGroup(doc, topGroupName);

        // 1) Optional Donor PSD Clones (Logo / Pentagram / Decorative Badges)
        if (COMPOSE_PLAN.donor_clones && COMPOSE_PLAN.donor_clones.length > 0) {
            for (var di = 0; di < COMPOSE_PLAN.donor_clones.length; di++) {
                var dc = COMPOSE_PLAN.donor_clones[di];
                var dFile = File(dc.psd_path);
                if (!dFile.exists) {
                    reportLines.push("WARN_MISSING_DONOR: " + dc.psd_path);
                    continue;
                }
                var donor = app.open(dFile);
                try {
                    var srcItem = findLayerRecursive(donor, dc.source_layer);
                    if (!srcItem) {
                        reportLines.push("WARN_MISSING_DONOR_LAYER: " + dc.source_layer);
                        continue;
                    }
                    var cloned = srcItem.duplicate(doc, ElementPlacement.PLACEATBEGINNING);
                    app.activeDocument = doc;
                    doc.activeLayer = cloned;
                    if (dc.rename) cloned.name = dc.rename;
                    if (dc.rasterize_before_scale !== false) {
                        rasterizeSpecialsRecursive(cloned);
                    }
                    var b0 = getLayerBBox(cloned);
                    var sc = dc.scale || 1.0;
                    if (dc.target_w && dc.target_w > 0) sc = dc.target_w / Math.max(1, b0.w);
                    else if (dc.target_h && dc.target_h > 0) sc = dc.target_h / Math.max(1, b0.h);
                    if (Math.abs(sc - 1.0) > 0.002) {
                        doc.activeLayer = cloned;
                        var td = new ActionDescriptor();
                        var tr = new ActionReference();
                        tr.putEnumerated(cID("Lyr "), cID("Ordn"), cID("Trgt"));
                        td.putReference(cID("null"), tr);
                        td.putEnumerated(cID("FTcs"), cID("QCSt"), cID("Qcsa"));
                        td.putUnitDouble(cID("Wdth"), cID("#Prc"), sc * 100.0);
                        td.putUnitDouble(cID("Hght"), cID("#Prc"), sc * 100.0);
                        td.putBoolean(sID("scaleStyles"), true);
                        executeAction(cID("Trnf"), td, DialogModes.NO);
                    }
                    var dstGrp = dc.group ? getOrCreateGroup(topGroup, dc.group) : topGroup;
                    moveLayerIntoGroup(cloned, dstGrp);
                    var bCloned = positionByAnchor(cloned, dc.anchor || "center", dc.x || 0, dc.y || 0);
                    if (dc.group_gradient) setClonedGroupGradient(doc, cloned, dc.group_gradient);
                    reportLines.push("DONOR: " + cloned.name + " bbox=[" + Math.round(bCloned.left) + "," + Math.round(bCloned.top) + "," + Math.round(bCloned.right) + "," + Math.round(bCloned.bottom) + "]");
                } finally {
                    app.activeDocument = donor;
                    donor.close(SaveOptions.DONOTSAVECHANGES);
                    app.activeDocument = doc;
                }
            }
        }

        // 2) Text Layers
        var textLayerMap = {};
        if (COMPOSE_PLAN.text_layers && COMPOSE_PLAN.text_layers.length > 0) {
            for (var ti = 0; ti < COMPOSE_PLAN.text_layers.length; ti++) {
                var ts = COMPOSE_PLAN.text_layers[ti];
                var targetGrp = ts.group ? getOrCreateGroup(topGroup, ts.group) : topGroup;
                var built = buildTextLayer(doc, ts, targetGrp);
                textLayerMap[ts.name] = built;
                var bb = built.bbox;
                reportLines.push("TEXT: " + ts.name + " bbox=[" + Math.round(bb.left) + "," + Math.round(bb.top) + "," + Math.round(bb.right) + "," + Math.round(bb.bottom) + "] w=" + Math.round(bb.w) + " h=" + Math.round(bb.h));
            }
        }

        var shapes = COMPOSE_PLAN.vector_shapes || [];
        for (var si = 0; si < shapes.length; si++) {
            var shapeSpec = shapes[si];
            var shapeGroup = getOrCreateGroup(topGroup, shapeSpec.group);
            var shape = createVectorShape(doc, shapeSpec);
            moveLayerIntoGroup(shape, shapeGroup, null, ElementPlacement.PLACEATBEGINNING);
            if (shapeSpec.effects) applyEffectsDescriptor(doc, shape, shapeSpec.effects);
            var shapeBox = getLayerBBoxNoEffects(shape);
            reportLines.push("SHAPE: " + shape.name + " bbox=[" +
                [shapeBox.left, shapeBox.top, shapeBox.right, shapeBox.bottom].join(",") + "]");
        }

        // 3) Editable SOLIDFILL Vector Frames (sized to bound text layers or explicit coords)
        if (COMPOSE_PLAN.vector_frames && COMPOSE_PLAN.vector_frames.length > 0) {
            for (var fi = 0; fi < COMPOSE_PLAN.vector_frames.length; fi++) {
                var vf = COMPOSE_PLAN.vector_frames[fi];
                var l = 100, t = 100, r = 140, b = 300;
                var boundObj = vf.bind_text_layer ? textLayerMap[vf.bind_text_layer] : null;
                if (boundObj) {
                    var tb = getLayerBBox(boundObj.layer);
                    var padX = (vf.pad_x !== undefined) ? vf.pad_x : 5.0;
                    var padY = (vf.pad_y !== undefined) ? vf.pad_y : 10.0;
                    var fw = Math.max(vf.min_w || 0, tb.w + padX * 2.0);
                    var fh = Math.max(vf.min_h || 0, tb.h + padY * 2.0);
                    l = Math.round(tb.cx - fw * 0.5);
                    r = Math.round(tb.cx + fw * 0.5);
                    t = Math.round(tb.cy - fh * 0.5);
                    b = Math.round(tb.cy + fh * 0.5);
                } else if (vf.bounds && vf.bounds.length === 4) {
                    l = vf.bounds[0]; t = vf.bounds[1]; r = vf.bounds[2]; b = vf.bounds[3];
                }
                var frameLy = createSolidFillRect(doc, l, t, r, b, vf.fill_color || [255, 255, 255]);
                frameLy.name = vf.name || "竖排";
                if (vf.opacity !== undefined) frameLy.opacity = vf.opacity;
                if (vf.stroke_color || vf.stroke_width || vf.dropShadow) {
                    applyEffectsDescriptor(doc, frameLy, {
                        stroke: (vf.stroke_width > 0 || vf.stroke_color) ? {
                            color: vf.stroke_color || [0, 0, 0],
                            size: vf.stroke_width !== undefined ? vf.stroke_width : 2.0,
                            opacity: vf.stroke_opacity !== undefined ? vf.stroke_opacity : 100.0,
                            position: vf.stroke_position || "insetFrame"
                        } : null,
                        dropShadow: vf.dropShadow || null
                    });
                }
                if (boundObj) {
                    moveLayerIntoGroup(frameLy, boundObj.layer.parent, boundObj.layer, ElementPlacement.PLACEAFTER);
                } else {
                    var fGrp = vf.group ? getOrCreateGroup(topGroup, vf.group) : topGroup;
                    moveLayerIntoGroup(frameLy, fGrp);
                }
                var fb = getLayerBBox(frameLy);
                reportLines.push("FRAME: " + frameLy.name + " bbox=[" + Math.round(fb.left) + "," + Math.round(fb.top) + "," + Math.round(fb.right) + "," + Math.round(fb.bottom) + "] w=" + Math.round(fb.w) + " h=" + Math.round(fb.h));
            }
        }

        // 3.5) Vertical Bouten (傍点) Layers
        if (COMPOSE_PLAN.bouten && COMPOSE_PLAN.bouten.length > 0) {
            var bCnt = applyBoutenForTask(doc, { bouten: COMPOSE_PLAN.bouten });
            reportLines.push("BOUTEN: created=" + bCnt);
        }

        // 4) Save Editable Layered PSD + Flattened JPG
        if (COMPOSE_PLAN.pentagram_svg) {
            var pentagram = refreshS3Pentagram(doc, File(COMPOSE_PLAN.pentagram_svg));
            reportLines.push("PENTAGRAM_SVG: " + pentagram.count);
        }
        var psdFile = File(COMPOSE_PLAN.out_psd);
        if (!psdFile.parent.exists) psdFile.parent.create();
        var psdOpts = new PhotoshopSaveOptions();
        psdOpts.layers = true;
        psdOpts.embedColorProfile = true;
        doc.saveAs(psdFile, psdOpts, true, Extension.LOWERCASE);

        var jpgDoc = doc.duplicate("__compose_jpg__", true);
        try {
            jpgDoc.flatten();
            if (COMPOSE_PLAN.target_w && COMPOSE_PLAN.target_h) {
                jpgDoc.resizeImage(UnitValue(COMPOSE_PLAN.target_w, "px"), UnitValue(COMPOSE_PLAN.target_h, "px"), null, ResampleMethod.BICUBICSHARPER);
            }
            var jpgFile = File(COMPOSE_PLAN.out_jpg);
            if (!jpgFile.parent.exists) jpgFile.parent.create();
            var jpgOpts = new JPEGSaveOptions();
            jpgOpts.quality = COMPOSE_PLAN.jpg_quality || 8;
            jpgOpts.embedColorProfile = true;
            jpgOpts.formatOptions = FormatOptions.STANDARDBASELINE;
            jpgDoc.saveAs(jpgFile, jpgOpts, true, Extension.LOWERCASE);
        } finally {
            jpgDoc.close(SaveOptions.DONOTSAVECHANGES);
        }

        reportLines.push("SAVED_PSD: " + COMPOSE_PLAN.out_psd);
        reportLines.push("SAVED_JPG: " + COMPOSE_PLAN.out_jpg);
        if (COMPOSE_PLAN.render_report) {
            var rf = File(COMPOSE_PLAN.render_report);
            if (!rf.parent.exists) rf.parent.create();
            rf.encoding = "UTF-8";
            rf.open("w");
            for (var ri = 0; ri < reportLines.length; ri++) rf.writeln(reportLines[ri]);
            rf.close();
        }
    } finally {
        app.activeDocument = doc;
        doc.close(SaveOptions.DONOTSAVECHANGES);
        app.preferences.rulerUnits = saveUnits;
        app.displayDialogs = saveDialogs;
    }
}

if (typeof LIB_ONLY === "undefined" || !LIB_ONLY) {
    main();
}
