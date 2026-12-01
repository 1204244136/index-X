// Render vertical low-punctuation boundary matrix fixture in Photoshop for empirical gap verification.
#target photoshop

var SCRIPT_FILE = File($.fileName);
var REPO_DIR = SCRIPT_FILE.parent.parent.parent;
var REPO_POSIX = REPO_DIR.fsName.replace(/\\/g, "/");

#include "../../jsx/rules_config.jsx"
#include "../../jsx/core_ps.jsx"
#include "../../jsx/typography_engine.jsx"
#include "../../jsx/bouten_engine.jsx"

function _makeSolidStyle(fontPS, sizePx, tracking) {
    return {
        font: fontPS,
        sizeVal: sizePx,
        sizeUnit: cID("#Pxl"),
        tracking: tracking || 0,
        autoLeading: true,
        leadingVal: 0,
        leadingUnit: cID("#Pxl"),
        colorRGB: [0, 0, 0],
        syntheticBold: false,
        syntheticItalic: false,
        hScale: 100.0,
        vScale: 100.0,
        mojiZume: 0.0,
        hShiftEm: 0.0,
        nudgeDelta: 0,
        baselineDir: null
    };
}

function _addMatrixLayer(doc, name, text, dirMode, xPx, yPx, baseStyle, fontPS) {
    var ly = doc.artLayers.add();
    ly.kind = LayerKind.TEXT;
    ly.name = name;
    var ti = ly.textItem;
    ti.direction = dirMode;
    ti.kind = TextType.POINTTEXT;
    ti.position = [UnitValue(xPx, "px"), UnitValue(yPx, "px")];
    ti.font = fontPS;
    ti.size = UnitValue(baseStyle.sizeVal, "px");
    var c = new SolidColor();
    c.rgb.red = 0; c.rgb.green = 0; c.rgb.blue = 0;
    ti.color = c;

    var spans = [];
    var oriStr = (dirMode === Direction.VERTICAL) ? "vertical" : "horizontal";
    pushVerticalSmartSpans(spans, text, 0, text.length, baseStyle, fontPS, false, oriStr, fontPS, true);
    spans = applyMissingGlyphFallbacks(spans, text);
    var snap = readTextSnapshot(doc, ly);
    doc.activeLayer = ly;
    writeStyledSpans(doc, ly, text, spans, snap);
    return ly;
}

initFontCache();
var ttMing = resolveFontPS(["TTMingSongJ-W9-SemiBlack", "SourceHanSerifCN-Heavy"]);
var shMed = resolveFontPS(["SourceHanSansCN-Medium", "SourceHanSansCN-Regular"]);
var shBold = resolveFontPS(["SourceHanSansCN-Bold", "SourceHanSansCN-Medium"]);
var fzfwH = resolveFontPS(["FZFW-ZhuZiMinchoS-H--GB1-0", "SourceHanSerifCN-Bold"]);
var s3Font = resolveFontPS(["FZFW-ZZABTMC--GB1-0"]);

var auditDir = new Folder(REPO_POSIX + "/_audit");
if (!auditDir.exists) auditDir.create();

var oldRuler = app.preferences.rulerUnits;
app.preferences.rulerUnits = Units.PIXELS;
var doc = app.documents.add(UnitValue(1560, "px"), UnitValue(1580, "px"), 72, "vert_punct_matrix", NewDocumentMode.RGB, DocumentFill.WHITE);
try {
    var txt1 = [
        "「明知道她会哭泣，",
        "\u3000依然强行占有的行为。",
        "\u3000既然如此，东、西，都好。",
        "\u3000一点意义也没有了。」",
        "\u3000『哔哩哔哩初中生』。」",
        "\u3000相识已久的『敌人』，",
        "「nipserg次nsig。」"
    ].join("\r");
    _addMatrixLayer(doc, "matrix_trk0", txt1, Direction.VERTICAL, 840, 70, _makeSolidStyle(ttMing, 33.33, 0), ttMing);

    var txt2 = "「等很久了吗？』了，";
    _addMatrixLayer(doc, "matrix_trk_neg40", txt2, Direction.VERTICAL, 220, 70, _makeSolidStyle(ttMing, 33.33, -40), ttMing);

    var txtShV = "「明知道她会哭泣，\r\u3000依然强行占有的行为。";
    _addMatrixLayer(doc, "matrix_sh_vert", txtShV, Direction.VERTICAL, 120, 70, _makeSolidStyle(shMed, 33.33, 0), shMed);

    var txtTtH = "「当麻一直不见人影，\r\u3000我还以为会饿死呢！」";
    _addMatrixLayer(doc, "matrix_tt_horiz", txtTtH, Direction.HORIZONTAL, 420, 780, _makeSolidStyle(ttMing, 33.33, 0), ttMing);

    var txtFzfwV = "「你干脆坐下吧？这是店里推荐的，\r\u3000反正你喝喝看吧。」";
    _addMatrixLayer(doc, "matrix_fzfw_vert", txtFzfwV, Direction.VERTICAL, 280, 540, _makeSolidStyle(fzfwH, 35.0, 0), fzfwH);

    var txtFzfwQe = [
        "「……这话是什么意思？」",
        "「嘿咻！」",
        "「真的超过分吧？！」",
        "「我要结束这一切！！」"
    ].join("\r");
    _addMatrixLayer(doc, "matrix_fzfw_vert_qe", txtFzfwQe, Direction.VERTICAL, 1180, 70, _makeSolidStyle(fzfwH, 35.0, 0), fzfwH);

    var txtFzfwH = "「当、当麻！！\r\u3000你一直消失无踪，\r\u3000可是你那样到底是什么意思？！」";
    _addMatrixLayer(doc, "matrix_fzfw_horiz", txtFzfwH, Direction.HORIZONTAL, 420, 940, _makeSolidStyle(fzfwH, 35.0, 0), fzfwH);

    // Simulate S2 source PSD layer with explicit autoKern=manual, then normalize via engine helpers
    var txtShAk = "新生「ITEM」成员·大能力者（Level 4）「能力追踪（AIM Stalker）」";
    var lyAk = doc.artLayers.add();
    lyAk.kind = LayerKind.TEXT;
    lyAk.name = "matrix_sh_autokern";
    var tiAk = lyAk.textItem;
    tiAk.direction = Direction.VERTICAL;
    tiAk.kind = TextType.POINTTEXT;
    tiAk.position = [UnitValue(360, "px"), UnitValue(70, "px")];
    tiAk.font = shMed;
    tiAk.size = UnitValue(25.0, "px");
    var cAk = new SolidColor();
    cAk.rgb.red = 0; cAk.rgb.green = 0; cAk.rgb.blue = 0;
    tiAk.color = cAk;
    tiAk.contents = txtShAk;
    doc.activeLayer = lyAk;
    var preSt = _makeSolidStyle(shMed, 25.0, 0);
    preSt.autoKern = "manual";
    preSt.baselineDir = "rotated";
    var preSpans = [cloneRun(preSt)];
    preSpans[0].from = 0;
    preSpans[0].to = txtShAk.length + 1;
    var snapAk0 = readTextSnapshot(doc, lyAk);
    writeStyledSpans(doc, lyAk, txtShAk, preSpans, snapAk0);

    var snapAk1 = readTextSnapshot(doc, lyAk);
    var stAkBase = cloneRun(pickStyleAt(snapAk1, 0));
    var outAkSpans = [];
    pushVerticalSmartWithGlossSpans(outAkSpans, txtShAk, 0, txtShAk.length, stAkBase, shMed, false, "vertical", shMed);
    normalizeAutoKernForSpans(outAkSpans, false);
    outAkSpans = applyMissingGlyphFallbacks(outAkSpans, txtShAk);
    writeStyledSpans(doc, lyAk, txtShAk, outAkSpans, snapAk1);

    // SourceHanSansCN-Bold 25px vertical low-punct matrix (mid/after-close/end ，、。 + gloss after)
    var txtShBold = [
        "上条挑战「大楼」时，出现在「魔女」，「这里」时，",
        "东、西，别看这样。她可是高中生。",
        "妹妹们（Sisters），实验（义妹）。"
    ].join("\r");
    var lyShB = doc.artLayers.add();
    lyShB.kind = LayerKind.TEXT;
    lyShB.name = "matrix_sh_bold_vert";
    var tiShB = lyShB.textItem;
    tiShB.direction = Direction.VERTICAL;
    tiShB.kind = TextType.POINTTEXT;
    tiShB.position = [UnitValue(1460, "px"), UnitValue(70, "px")];
    tiShB.font = shBold;
    tiShB.size = UnitValue(25.0, "px");
    var cShB = new SolidColor();
    cShB.rgb.red = 0; cShB.rgb.green = 0; cShB.rgb.blue = 0;
    tiShB.color = cShB;
    tiShB.contents = txtShBold;
    doc.activeLayer = lyShB;
    var snapShB = readTextSnapshot(doc, lyShB);
    var stShBBase = _makeSolidStyle(shBold, 25.0, 0);
    var outShBSpans = [];
    pushVerticalSmartWithGlossSpans(outShBSpans, txtShBold, 0, txtShBold.length, stShBBase, shBold, false, "vertical", shBold);
    normalizeAutoKernForSpans(outShBSpans, false);
    outShBSpans = applyMissingGlyphFallbacks(outShBSpans, txtShBold);
    writeStyledSpans(doc, lyShB, txtShBold, outShBSpans, snapShB);

    var commaFont = resolveFontPS(["FZFW-ZZABTMC--GB1-0"]);
    var commaCases = [
        ["han", "了，剩"], ["latin", "Ｃ，抱"], ["tail", "啦，"], ["after_quote", "」，愿"], ["before_quote", "字，「"]
    ];
    var commaSizes = [35, 60];
    for (var row = 0; row < commaSizes.length; row++) {
        var size = commaSizes[row];
        for (var col = 0; col < commaCases.length; col++) {
            var commaCase = commaCases[col];
            _addMatrixLayer(doc, "matrix_s3_comma_" + size + "_" + commaCase[0], commaCase[1],
                Direction.VERTICAL, 1115 + 100 * col, 820 + 190 * row,
                _makeSolidStyle(commaFont, size, 0), commaFont);
        }
    }

    var s3TcyCases = [
        ["qe", "？！"], ["eq", "！？"], ["ee", "！！"], ["qq", "？？"],
        ["stack", "？？？！！！"]
    ];
    var tcy35 = _makeSolidStyle(s3Font, 35.0, 0);
    var tcy60 = _makeSolidStyle(s3Font, 60.0, 0);
    tcy35.tcyFirstTsume = tcy60.tcyFirstTsume = 0.85;
    for (var i = 0; i < s3TcyCases.length; i++) {
        var sample = s3TcyCases[i];
        var tcyText = insertVerticalTcyBreaks("田" + sample[1] + "田");
        _addMatrixLayer(doc, "matrix_s3_tcy_35px_" + sample[0], tcyText, Direction.VERTICAL,
            140 + 100 * i, 1235, tcy35, s3Font);
        _addMatrixLayer(doc, "matrix_s3_tcy_60px_" + sample[0], tcyText, Direction.VERTICAL,
            720 + 120 * i, 1235, tcy60, s3Font);
    }

    var auditDir = Folder(REPO_DIR.parent.fsName.replace(/\\/g, "/") + "/.cache/typeset/audit");
    if (!auditDir.exists) auditDir.create();
    var outPsd = File(REPO_DIR.parent.fsName.replace(/\\/g, "/") + "/.cache/typeset/audit/vert_punct_matrix.psd");
    var psdOpts = new PhotoshopSaveOptions();
    psdOpts.layers = true;
    psdOpts.embedColorProfile = true;
    doc.saveAs(outPsd, psdOpts, true);

    var outJpg = File(REPO_DIR.parent.fsName.replace(/\\/g, "/") + "/.cache/typeset/audit/vert_punct_matrix.jpg");
    var jpgOpts = new JPEGSaveOptions();
    jpgOpts.quality = 12;
    doc.flatten();
    doc.saveAs(outJpg, jpgOpts, true);
} finally {
    doc.close(SaveOptions.DONOTSAVECHANGES);
    app.preferences.rulerUnits = oldRuler;
}
