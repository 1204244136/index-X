// Auto-generated from data/rules_config.json by scripts/lib/rules.py — DO NOT HAND EDIT
var ENGINE_RULE_VERSIONS = {};

var MISSING_PS_FONTS = {
    "DFMing-UB-80-WIN-GB": true,
    "HYb2gj": true,
    "DidotLTStd-Roman": true,
    "ITCGaramondStd-BkIta": true,
    "NiveauSerifMedium": true,
    "AdobeHeitiStd-Regular": true,
    "SourceHanSansSC-Regular": true,
    "SourceHanSansSC-Medium": true,
    "SourceHanSansSC-Bold": true,
    "SourceHanSansSC-Heavy": true,
    "SourceHanSansHWTC-Bold": true,
    "DFPYuanW3": true,
    "SimSun": true,
    "NSimSun": true,
    "Tensentype-MingSongJ-W9": true,
    "FZLTZHJW--GB1-0": true,
    "SourceSans3Italic_500.000wght_1ital": true,
    "FZLANTY_ZHONGK--GBK1-0": true
};

var PROTECTED_FONTS = {
    "CopperplateGothicBT-BoldCond": true,
    "TsukuAOldMinPr6N-B": true,
    "ShinseiKaiPr5-CBSK1": true,
    "RangyaGothic": true,
    "Lilt-Light-Condensed": true,
    "XAria": true,
    "Test": true,
    "FZLANTY_ZHUNJW--GB1-0": true,
    "FZLANTY_CUJW--GB1-0": true,
    "FZLTCHJW--GB1-0": true,
    "FZLTTHJW--GB1-0": true,
    "DFShaoNvW5": true,
    "DFPShaoNvW5": true,
    "DFPHeiW12": true
};

var VERT_PUNCT_TSUME = {
    "TTMingSongJ-W9-SemiBlack": 0.4,
    "FZFW-ZZABTMC--GB1-0": 0.4,
    "FZFW-ZhuZiMinchoS-H--GB1-0": 0.4,
    "FZFW-ZhuZiGuDianS-SMC--GB1-0": 0.4,
    "STKaiti": 0.4,
    "DengXian": 0.4,
    "BaskOldFace": 0.4,
    "SourceHanSansCN-Regular": 0.0,
    "SourceHanSansCN-Medium": 0.0,
    "SourceHanSansCN-Bold": 0.0,
    "SourceHanSerifCN-Regular": 0.0,
    "SourceHanSerifCN-Medium": 0.0,
    "SourceHanSerifCN-SemiBold": 0.0,
    "SourceHanSerifCN-Bold": 0.0
};
var VERT_PUNCT_CHARS = "\u300c\u300d\u300e\u300f\u3002\uff0c\u3001\uff1a\uff1b\uff1f\uff01";
var VERT_PUNCT_TSUME_DEFAULT = 0.4;
var VERT_MARK_NUDGE = {
    "\u3002": {
        "prev": 150,
        "self": -150
    },
    "\uff0c": {
        "prev": 200,
        "self": -200
    },
    "\u3001": {
        "prev": 120,
        "self": -120
    },
    "\uff1a": {
        "prev": 0,
        "self": 0
    },
    "\uff1b": {
        "prev": 0,
        "self": 0
    }
};
var VERT_MARK_NUDGE_BY_FONT = {
    "FZFW-ZZABTMC--GB1-0": {
        "\uff0c": {
            "prev": 200,
            "self": -200,
            "between_fullwidth_letters": 125
        }
    },
    "FZFW-ZhuZiMinchoS-H--GB1-0": {
        "\uff1f": {
            "prev": 80,
            "self": -80
        },
        "\uff01": {
            "prev": 80,
            "self": -80
        }
    },
    "FZFW-ZhuZiGuDianS-SMC--GB1-0": {
        "\uff1f": {
            "prev": 80,
            "self": -80
        },
        "\uff01": {
            "prev": 80,
            "self": -80
        }
    },
    "SourceHanSansCN-Bold": {
        "\uff0c": {
            "prev": 230,
            "self": 20,
            "prev_after_close": 140
        },
        "\u3001": {
            "prev": 140,
            "self": 20
        },
        "\u3002": {
            "prev": 120,
            "self": 60
        }
    },
    "SourceHanSansCN-Medium": {
        "\uff0c": {
            "prev": 160,
            "self": 40
        },
        "\u3001": {
            "prev": 120,
            "self": 20
        },
        "\u3002": {
            "prev": 110,
            "self": 50
        }
    },
    "SourceHanSansCN-Regular": {
        "\uff0c": {
            "prev": 160,
            "self": 40
        },
        "\u3001": {
            "prev": 120,
            "self": 20
        },
        "\u3002": {
            "prev": 110,
            "self": 50
        }
    }
};
var VERT_MARK_HSHIFT_EM = {
    "\uff1f": -0.22,
    "\uff01": -0.22
};
var VERT_MARK_HSHIFT_EM_BY_FONT = {
    "FZFW-ZZABTMC--GB1-0": {
        "\uff1f": -0.22,
        "\uff01": -0.26
    },
    "FZFW-ZhuZiMinchoS-H--GB1-0": {
        "\uff1f": -0.1,
        "\uff01": -0.24
    },
    "FZFW-ZhuZiGuDianS-SMC--GB1-0": {
        "\uff1f": -0.1,
        "\uff01": -0.24
    },
    "TsukuMinPro-L": {
        "\uff1f": 0.0,
        "\uff01": 0.0
    }
};
var VERT_TCY_SPECS = {
    "SourceHan*": {
        "\uff1f\uff1f": {
            "zume": 0.0,
            "trk": 0,
            "trk2": 0,
            "hScale": 100.0
        },
        "\uff01\uff01": {
            "zume": 0.0,
            "trk": -200,
            "trk2": -200,
            "hScale": 100.0
        },
        "default": {
            "zume": 0.0,
            "trk": -140,
            "trk2": 0,
            "hScale": 100.0
        }
    },
    "TsukuMinPro-L": {
        "\uff1f\uff1f": {
            "zume": 0.0,
            "trk": -60,
            "trk2": -60,
            "hScale": 92.0
        },
        "\uff01\uff01": {
            "zume": 0.0,
            "trk": -180,
            "trk2": -180,
            "hScale": 100.0
        },
        "default": {
            "zume": 0.0,
            "trk": -100,
            "trk2": 0,
            "hScale": 100.0
        }
    },
    "TTMingSongJ-W9-SemiBlack": {
        "\uff1f\uff1f": {
            "zume": 1.0,
            "trk": 40,
            "trk2": 40,
            "hScale": 88.0
        },
        "\uff01\uff01": {
            "zume": 1.0,
            "trk": 200,
            "trk2": 200,
            "hScale": 100.0
        },
        "default": {
            "zume": 1.0,
            "trk": 100,
            "trk2": 100,
            "hScale": 100.0
        }
    },
    "FZFW-ZZABTMC--GB1-0": {
        "default": {
            "zume": 1.0,
            "trk": 100,
            "trk2": 0,
            "hScale": 100.0
        }
    },
    "FZFW-ZhuZiMinchoS-H--GB1-0": {
        "default": {
            "zume": 1.0,
            "trk": 100,
            "trk2": 0,
            "hScale": 100.0
        }
    },
    "default": {
        "default": {
            "zume": 1.0,
            "trk": 100,
            "trk2": 100,
            "hScale": 100.0
        }
    }
};

var HORIZ_PUNCT_CHARS = "\u300c\u300d\u300e\u300f\uff08\uff09\u3002\uff0c\u3001\uff1a\uff1b\uff1f\uff01";
var HORIZ_PUNCT_TSUME = {
    "FZFW-ZhuZiMinchoS-H--GB1-0": 0.5
};
var HORIZ_QE_TSUME = {
    "FZFW-ZhuZiMinchoS-H--GB1-0": 0.7
};
var HORIZ_CLOSE_QUOTE_TRK = 0;
var HORIZ_CLOSE_QUOTE_TRK_BY_FONT = {
    "FZFW-ZhuZiMinchoS-H--GB1-0": -100
};
var VERT_HANG_SPACE_TRK = {
    "TTMingSongJ-W9-SemiBlack": -270,
    "FZFW-ZZABTMC--GB1-0": -310,
    "FZFW-ZhuZiMinchoS-H--GB1-0": -310,
    "STKaiti": -270,
    "SourceHan*": -500,
    "TsukuMinPro-L": -500,
    "default": -270
};
var HORIZ_HANG_SPACE_TRK = {
    "FZFW-ZhuZiMinchoS-H--GB1-0": -300
};
var S1_AUTHOR_BAR_EXCLUDE = [
    "S1_25-Deputy_cover.jpg"
];
var S3_DEPUTY_AUTHOR_LINE2_LEAD_RATIO = 1.38;
var S3_INLINE_NAME_GLOSS = {
    "size_ratio": 0.55,
    "labels": [
        "\u4e00\u65b9\u901a\u884c\uff08Accelerator\uff09",
        "\u6700\u540e\u4e4b\u4f5c\uff08Last Order\uff09"
    ]
};

var MIDDLE_DOT_CHAR = "\u00b7";
var MIDDLE_DOT_TSUME_VERT = {
    "TTMingSongJ-W9-SemiBlack": 0.55,
    "STKaiti": 0.45,
    "DengXian": 0.45,
    "SourceHanSansCN-Regular": 0.0,
    "SourceHanSansCN-Medium": 0.0,
    "SourceHanSansCN-Bold": 0.5,
    "SourceHanSerifCN-Regular": 0.5,
    "SourceHanSerifCN-Medium": 0.5,
    "SourceHanSerifCN-SemiBold": 0.5,
    "SourceHanSerifCN-Bold": 0.5,
    "TsukuMinPro-L": 0.0,
    "FZFW-ZZABTMC--GB1-0": 0.5,
    "FZFW-ZhuZiAOldMin-B--GB1-0": 0.5,
    "FZFW-ZhuZiAOldMin-D--GB1-0": 0.5,
    "FZFW-ZhuZiMinchoS-H--GB1-0": 0.5,
    "FZFW-ZhuZiGuDianS-SMC--GB1-0": 0.5
};
var MIDDLE_DOT_TSUME_HORIZ = {
    "TTMingSongJ-W9-SemiBlack": 0.55,
    "STKaiti": 0.45,
    "DengXian": 0.0,
    "SourceHanSansCN-Regular": 0.0,
    "SourceHanSansCN-Medium": 0.0,
    "SourceHanSansCN-Bold": 0.0,
    "SourceHanSerifCN-Regular": 0.0,
    "SourceHanSerifCN-Medium": 0.0,
    "SourceHanSerifCN-SemiBold": 0.0,
    "SourceHanSerifCN-Bold": 0.0,
    "TsukuMinPro-L": 0.0,
    "FZFW-ZZABTMC--GB1-0": 0.5,
    "FZFW-ZhuZiAOldMin-B--GB1-0": 0.5,
    "FZFW-ZhuZiAOldMin-D--GB1-0": 0.5,
    "FZFW-ZhuZiMinchoS-H--GB1-0": 0.5,
    "FZFW-ZhuZiGuDianS-SMC--GB1-0": 0.5
};
var MIDDLE_DOT_TSUME_DEFAULT = 0.5;
var ZWSP_CHAR = "\u200b";

var FONT_GLYPH_FALLBACKS = [
    {
        "fontPS": "TTMingSongJ-W9-SemiBlack",
        "chars": "\u266a\u266b\u2665\u2661\u2660\u2663\u2666\u54b2\u3000",
        "fallbackCands": [
            "SourceHanSerifCN-Heavy",
            "SourceHanSerifCN-Bold"
        ]
    },
    {
        "fontPS": "FZFW-ZZABTMC--GB1-0",
        "chars": "\u266a",
        "fallbackCands": [
            "SourceHanSerifCN-Heavy",
            "SourceHanSerifCN-Bold"
        ]
    }
];
