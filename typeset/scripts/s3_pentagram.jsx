// Shared by the S3 cover composer and the isolated PSD refresh.

function s3PentagramGroups(container, matches) {
    for (var i = 0; i < container.layers.length; i++) {
        var layer = container.layers[i];
        if (layer.typename !== "LayerSet" || !layer.visible) continue;
        if (layer.name === "五芒星") matches.push(layer);
        else s3PentagramGroups(layer, matches);
    }
}

function s3LayerDescriptor(layer) {
    var ref = new ActionReference();
    ref.putIdentifier(cID("Lyr "), layer.id);
    return executeActionGet(ref);
}

function s3StarFileReference(layer) {
    var d = s3LayerDescriptor(layer);
    var smartObjectKey = sID("smartObject");
    var fileReferenceKey = sID("fileReference");
    if (!d.hasKey(smartObjectKey)) return "";
    var smartObject = d.getObjectValue(smartObjectKey);
    return smartObject.hasKey(fileReferenceKey) ? smartObject.getString(fileReferenceKey) : "";
}

function s3PlaceStar(doc, asset, target, bounds) {
    selectSingleLayer(doc, target);
    var place = new ActionDescriptor();
    place.putPath(cID("null"), asset);
    place.putEnumerated(cID("FTcs"), cID("QCSt"), cID("Qcsa"));
    var offset = new ActionDescriptor();
    offset.putUnitDouble(cID("Hrzn"), cID("#Pxl"), 0);
    offset.putUnitDouble(cID("Vrtc"), cID("#Pxl"), 0);
    place.putObject(cID("Ofst"), cID("Ofst"), offset);
    executeAction(cID("Plc "), place, DialogModes.NO);
    var star = doc.activeLayer;
    star.move(target, ElementPlacement.PLACEBEFORE);
    if (s3StarFileReference(star) !== asset.name) {
        throw new Error("五芒星未置入为 SVG 智能对象");
    }

    var placed = getLayerBBoxNoEffects(star);
    if (Math.min(bounds.w, bounds.h, placed.w, placed.h) <= 0) {
        throw new Error("五芒星的墨迹边界为空");
    }
    selectSingleLayer(doc, star);
    var transform = new ActionDescriptor();
    var ref = new ActionReference();
    ref.putIdentifier(cID("Lyr "), star.id);
    transform.putReference(cID("null"), ref);
    transform.putEnumerated(cID("FTcs"), cID("QCSt"), cID("Qcsa"));
    transform.putUnitDouble(cID("Wdth"), cID("#Prc"), bounds.w / placed.w * 100);
    transform.putUnitDouble(cID("Hght"), cID("#Prc"), bounds.h / placed.h * 100);
    transform.putBoolean(sID("scaleStyles"), false);
    executeAction(cID("Trnf"), transform, DialogModes.NO);
    placed = getLayerBBoxNoEffects(star);
    safeTranslate(star, bounds.cx - placed.cx, bounds.cy - placed.cy);
    placed = getLayerBBoxNoEffects(star);
    if (Math.abs(placed.cx - bounds.cx) > 2 || Math.abs(placed.cy - bounds.cy) > 2 ||
        Math.abs(placed.w - bounds.w) > 3 || Math.abs(placed.h - bounds.h) > 3) {
        throw new Error("五芒星置入后偏离原有位置或尺寸");
    }

    var original = s3LayerDescriptor(target);
    var effectKey = sID("layerEffects");
    if (original.hasKey(effectKey)) {
        var set = new ActionDescriptor();
        var fxRef = new ActionReference();
        fxRef.putProperty(cID("Prpr"), effectKey);
        fxRef.putIdentifier(cID("Lyr "), star.id);
        set.putReference(cID("null"), fxRef);
        set.putObject(cID("T   "), effectKey, original.getObjectValue(effectKey));
        executeAction(cID("setd"), set, DialogModes.NO);
    }
    star.name = target.name;
    star.blendMode = target.blendMode;
    star.opacity = target.opacity;
    star.fillOpacity = target.fillOpacity;
    star.grouped = target.grouped;
    return star;
}

function s3RestoreStarSoftEdge(doc, layer, radius) {
    var desc = s3LayerDescriptor(layer);
    var more = desc.getObjectValue(sID("smartObjectMore"));
    var filterFX = sID("filterFX");
    if (more.hasKey(filterFX)) {
        var filters = more.getList(filterFX).getObjectValue(0).getList(sID("filterFXList"));
        for (var i = 0; i < filters.count; i++) {
            var filter = filters.getObjectValue(i);
            if (filter.getObjectType(sID("filter")) === cID("GsnB")) return;
        }
    }

    selectSingleLayer(doc, layer);
    var blur = new ActionDescriptor();
    blur.putUnitDouble(cID("Rds "), cID("#Pxl"), radius);
    executeAction(cID("GsnB"), blur, DialogModes.NO);
}

function refreshS3Pentagram(doc, asset) {
    if (!asset.exists) throw new Error("缺少五芒星 SVG " + asset.fsName);
    var groups = [];
    s3PentagramGroups(doc, groups);
    if (groups.length !== 1) throw new Error("应当恰有一组可见的五芒星，找到 " + groups.length);

    var group = groups[0];
    var strokes = [];
    for (var i = 0; i < group.layers.length; i++) {
        var layer = group.layers[i];
        if (layer.typename === "ArtLayer" && layer.visible &&
            /^(五角星|五角星底色|五角星 拷贝)$/.test(layer.name)) {
            strokes.push(layer);
        }
    }
    if (strokes.length < 1 || strokes.length > 2) {
        throw new Error("无法识别五芒星组内的星线，共找到 " + strokes.length + " 层");
    }
    var merged = null;
    if (strokes.length === 2 && s3StarFileReference(strokes[0]) === "五角星.ai" &&
        s3StarFileReference(strokes[1]) === "五角星.ai") {
        // The masked AI copies split the crossing tips from the body. The SVG includes both.
        var bodyIndex = strokes[0].name === "五角星 拷贝" ? 0 : 1;
        if (strokes[bodyIndex].name !== "五角星 拷贝") throw new Error("找不到五芒星主体层");
        merged = strokes[1 - bodyIndex];
        strokes = [strokes[bodyIndex]];
    }
    var center = getLayerBBoxNoEffects(strokes[0]);
    var frontCover = /^S3_\d{2}-Cover\./.test(doc.name);
    var fifthDeputy = /^S3_05-Deputy_cover\./.test(doc.name);
    for (var j = 0; j < strokes.length; j++) {
        var original = strokes[j];
        var bounds = getLayerBBoxNoEffects(original);
        var star = original;
        if (s3StarFileReference(original) !== asset.name) {
            star = s3PlaceStar(doc, asset, original, bounds);
            original.remove();
        }
        // Recover the baked alpha falloff at each front cover's placed size.
        if (frontCover) s3RestoreStarSoftEdge(doc, star, Math.round(bounds.w * 0.043) / 10);
        if (fifthDeputy) s3RestoreStarSoftEdge(doc, star, 0.6);
    }
    if (merged) merged.remove();
    return {bounds: [center.left, center.top, center.right, center.bottom], count: strokes.length};
}
