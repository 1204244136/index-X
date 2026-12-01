#target photoshop

// Reuse the editable chapter groups and gradients from the S4_06 Contents PSD.
var contentsRepo = File($.fileName).parent.parent;
var indexXRepo = contentsRepo.parent;
var cacheDir = Folder(indexXRepo.fsName + "/.cache/typeset");
if (!cacheDir.exists) cacheDir.create();
var LOG_FILE = File(cacheDir.fsName + "/s4_07_contents_report.txt");
var OUT_ROOT = Folder(cacheDir.fsName + "/batch_out");

#include "../jsx/rules_config.jsx"
#include "../jsx/core_ps.jsx"
#include "../jsx/typography_engine.jsx"

(function () {
    var donorCandidates = [
        File(OUT_ROOT.fsName + "/S4/S4_06-Contents.psd"),
        File(Folder.myDocuments.parent.fsName + "/OneDrive/某系列/X系列/工程文件/【S4_06】某暗部的少女共栖 6/S4_06-Contents.psd")
    ];
    if (typeof S4_06_CONTENTS_PSD !== "undefined" && S4_06_CONTENTS_PSD) {
        donorCandidates.unshift(File(S4_06_CONTENTS_PSD));
    }
    var donor = null;
    for (var ci = 0; ci < donorCandidates.length; ci++) {
        if (donorCandidates[ci].exists) { donor = donorCandidates[ci]; break; }
    }
    if (!donor) throw new Error("找不到 S4_06 目录模板（可先设置 S4_06_CONTENTS_PSD 或生成至 .cache/typeset/batch_out/S4/S4_06-Contents.psd）");

    // The six rows come from the Japanese navigation and illustrated contents.
    // Top positions are scaled to the PSD's 2886 × 4096 canvas.
    var rows = [
        { title: "学园都市的炸弹魔", page: "012", titleTop: 599, pageTop: 722 },
        { title: "四乙基尼波利塔", page: "050", titleTop: 1069, pageTop: 1186 },
        { title: "内与外", page: "112", titleTop: 1536, pageTop: 1654 },
        { title: "星空不会歧视犯罪少女", page: "198", titleTop: 2001, pageTop: 2122 },
        { title: "崩坏", page: "216", titleTop: 2468, pageTop: 2582 },
        { title: "走出莫比乌斯环", page: "244", titleTop: 2938, pageTop: 3049 }
    ];
    var expectedFonts = { title: "FZFW-ZhuZiAOldMin-B--GB1-0", page: "GaramondPremrPro" };
    var report = [];

    function updateLayer(doc, layer, text, top, center, font) {
        var snap = readTextSnapshot(doc, layer);
        var sourceStyle = pickStyleAt(snap, 0);
        if (sourceStyle.font !== font) throw new Error("模板字体不匹配 " + snap.txt + " " + sourceStyle.font);
        if (snap.txt !== text) {
            var spans = [];
            pushSpan(spans, 0, text.length, sourceStyle, font);
            writeStyledSpans(doc, layer, text, spans, snap);
            layer.name = text;
        }
        var before = getLayerBBoxNoEffects(layer);
        safeTranslate(layer, center - before.cx, top - before.top);
        var box = getLayerBBoxNoEffects(layer);
        report.push("TEXT: " + text + " bbox=[" + Math.round(box.left) + "," + Math.round(box.top) + "," +
            Math.round(box.right) + "," + Math.round(box.bottom) + "]");
        return box;
    }

    var doc = app.open(donor);
    try {
        if (doc.width.as("px") !== 2886 || doc.height.as("px") !== 4096) {
            throw new Error("S4_06 目录模板尺寸与 S4_07 定位方案不符");
        }
        var meta = [];
        collectLayers(doc, [], meta, { val: 0 });
        var center = doc.width.as("px") / 2;
        for (var rowIndex = 0; rowIndex < rows.length; rowIndex++) {
            var row = rows[rowIndex];
            var group = "嵌字/" + (rowIndex + 1);
            var pageLayer = null;
            var titleLayer = null;
            for (var layerIndex = 0; layerIndex < meta.length; layerIndex++) {
                var item = meta[layerIndex];
                if (!item.isText || !item.visible || item.groupPath.join("/") !== group) continue;
                var contents = trimStr(item.layer.textItem.contents);
                if (/^\d{3}$/.test(contents)) pageLayer = item.layer;
                else if (!/^(序\s*章|第[一二三四]章|终\s*章)$/.test(contents)) titleLayer = item.layer;
            }
            if (!pageLayer || !titleLayer) throw new Error("目录模板缺少标题或页码 " + group);
            var titleBox = updateLayer(doc, titleLayer, row.title, row.titleTop, center, expectedFonts.title);
            var pageBox = updateLayer(doc, pageLayer, row.page, Math.max(row.pageTop, titleBox.bottom + 8), center, expectedFonts.page);
            if (pageBox.top - titleBox.bottom < 7) throw new Error("目录标题与页码间距不足 " + row.title);
        }

        var outSeriesDir = Folder(OUT_ROOT.fsName + "/S4");
        if (!outSeriesDir.exists) outSeriesDir.create();
        var psdOpts = new PhotoshopSaveOptions();
        psdOpts.layers = true;
        psdOpts.embedColorProfile = true;
        doc.saveAs(File(outSeriesDir.fsName + "/S4_07-Contents.psd"), psdOpts, true, Extension.LOWERCASE);

        var exportMode = (typeof S4_07_EXPORT_MODE !== "undefined" && S4_07_EXPORT_MODE) ? S4_07_EXPORT_MODE : "psd_composite";
        if (exportMode === "ps_jpg") {
            exportFlatLegacyJpg(doc, File(outSeriesDir.fsName + "/S4_07-Contents.jpg"), 10, null, null);
        } else if (exportMode === "lossless_tiff" || exportMode === "lossless_png") {
            var stagingDir = Folder(cacheDir.fsName + "/staging_lossless/S4");
            if (!stagingDir.exists) stagingDir.create();
            exportFlatLosslessTiff(doc, File(stagingDir.fsName + "/S4_07-Contents.tif"), null, null);
        }

        var rptDir = Folder(cacheDir.fsName + "/render_reports");
        if (!rptDir.exists) rptDir.create();
        var outfile = File(rptDir.fsName + "/S4_07-Contents.render_report.txt");
        outfile.encoding = "UTF-8";
        if (!outfile.open("w")) throw new Error("无法写入 S4_07 目录渲染报告");
        outfile.writeln(report.join("\n"));
        outfile.close();
    } finally {
        doc.close(SaveOptions.DONOTSAVECHANGES);
    }
}());
