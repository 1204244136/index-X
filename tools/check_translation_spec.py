#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""检查中文成品正文的「翻译与修嵌规范」符合性（EPUB 正文层）。只读。

依据《翻译与修嵌规范.docx》中「落实到 EPUB 最终正文」的条款检查，
排除仅为交稿制作服务的机制（|基文[注文] 注音、内联（*译注：）、空行规则、
docx 交稿格式、漫画修嵌），那些在 EPUB 成品中已转换为 ruby / Note 脚注页 /
固定行模板，不再反向检查。

检查类别（对剥离标签后的正文文本与 ruby/加粗标签逐行判定）：
  P1  半角标点（中文语境下应为全角）
  P2  半角波浪号 ~（应为 ～）
  P3  问叹顺序 ！？ （问号应在感叹号左边，统一为 ？！）
  P4  省略号写成连续句号（。。/。。。 应改 …）
  P5  省略号后带句号/点号（……。 ……・ 不保留）
  P6  弯引号 “” ‘’（中文语境应使用直角引号 「」『』）
  P7  日文点号 ・（与全书主导 · 不一致，规范提醒勿混淆）
  P8  正文假名残留（可能为漏翻；原文引用属合法；形状描述保留「く字形」「コ字形」，已豁免）
  P9  单位（公斤/公里，规范建议 千克/千米；赛事项目名如「十公里长跑」豁免）
  P10 注音（ruby <rt> 内日文假名应译为汉语；空 rt / 缺 rt 提示）
  P11 语气词/音译（切！、啊啦、呀吼、吥吥 等规范示例词）
  P12 单个省略号 …（非 …… 连用）
  P13 连续 ASCII 空格（交稿残留或断断续续，需人工确认）
  P14 小数应使用阿拉伯数字（0.7），不得写成汉字数字+小数点（〇.七、三·五）
  P15 淘汰异形词残留（规范推荐《第一批异形词整理表》及《现汉》推荐词形，如「想象」不作「想像」、「似的」不作「似地」、「噼里啪啦」不作「霹哩啪啦」）
  P16 正文繁体字残留（汉化组的繁简混杂 X 版不保留，一律简体；日文引用与包装页豁免）
  P17 译注·中文语境半角括号（纯外文串与颜文字内合法）
  P18 译注·非常用括号字符（【】〈〉［］，需人工判断用途）
  P19 译注·不可见字符（LRM/ZWJ 为排版所需，不报）
  P20 译注·括号不配对
  P21 译注·区间连接符（只报告：改法不唯一）
  P22 译注·语言标签用词（应取规范译名，不取库内多数派）
  P23 译注·语体缺陷与机械套壳病句（第一人称／呼语／口语／冗余指示语／套壳反模式；不拦截自然陈述句）
  P24 译注·冗余谓语词未收敛（原文中／原文注释／均为／原为／俗称 及 即／意为／原指 按语境保留，不报）
  P25 译注·互参用数字注号或顺序指代（重排后会指错）
  P26 日期写法与数字域合规（故事体汉字数字／占位零〇，数字与时间单位无空格）
  P27 形状符合规（注音符号 ㄑ／ㄈ 与生僻古字 匚 不作中文形状符）

报告写入 .cache/epub-work/translation-spec-check.tsv / .json / .md。
默认读取 EPUB/，不修改输入书籍。
"""
import os
import re
import sys
import json
import argparse
import html
from collections import OrderedDict, Counter

if __package__:
    from .cli_output import configure_output
else:
    from cli_output import configure_output
from epub_ids import compile_book_pattern, content_sequence
from xhtml_text import has_foreign_code_period, strip_ruby_annotations

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_ROOT = os.path.join(REPO_ROOT, "EPUB")
DEFAULT_OUTPUT = os.path.join(REPO_ROOT, ".cache", "epub-work")

TAG_RE = re.compile(r"<[^>]*>")
# 整段移除内嵌 <style>/<script> 块（含内容）：CSS/JS 里的半角逗号、分号
# 不属于正文，若不整段移除会被误判为半角标点。属性 style="..." 已由 TAG_RE 剥掉。
STYLE_FULL_RE = re.compile(r"<style\b[^>]*>.*?</style>", re.S | re.I)
SCRIPT_FULL_RE = re.compile(r"<script\b[^>]*>.*?</script>", re.S | re.I)
_STYLE_OR_SCRIPT_OPEN_RE = re.compile(r"<(?:style|script)\b", re.I)
_RUBY_CHILD_OPEN_RE = re.compile(r"<(?:rt|rp)\b", re.I)

def strip_to_text(line):
    """把一行原始 XHTML 转成纯正文文本：先整段移除 <style>/<script> 与 ruby 注音块，
    再剥标签、反转义。外部 CSS（.css 文件）不在 XHTML 文本层，天然不进入检查。

    注音剥除（`<rt>` 与 `<rp>`，含内容）的唯一实现在 `xhtml_text.strip_ruby_annotations`：
    此前只剥 `<rt>`，会把 `<rp>（</rp>` 这类全角括号留在正文文本里（如 `驱动铠（）`）；
    当前规则集对该残留没有命中，但剥离口径应与其它入口一致，不留第二份实现。
    """
    if "<" not in line:
        return html.unescape(line) if "&" in line else line
    t = line
    if ("<s" in t or "<S" in t) and _STYLE_OR_SCRIPT_OPEN_RE.search(t):
        t = STYLE_FULL_RE.sub("", t)
        t = SCRIPT_FULL_RE.sub("", t)
    if ("<r" in t or "<R" in t) and _RUBY_CHILD_OPEN_RE.search(t):
        t = strip_ruby_annotations(t)
    t = strip_tags(t)
    return html.unescape(t) if "&" in t else t

# CJK 表意文字 + 全角标点（用于判断“中文语境”）
CJKX = r"\u3400-\u4dbf\u4e00-\u9fff\uff00-\uffef\u3000-\u303f"
KANA = r"\u3041-\u3096\u30a1-\u30fa\u30fc"

# 文件分类：Afterwords/Note/Information/Introduction/图片页与故事体分流；包装页不套用正文假名与中文数字日期规则
AFTER_RE = re.compile(r"[_-]Afterwords\.xhtml$")
NOTE_RE = re.compile(r"-Note\.xhtml$")
INFO_RE = re.compile(r"-Information\.xhtml$")
INTRO_RE = re.compile(r"-Introduction\.xhtml$")
IMG_PAGE_RE = re.compile(r"-(?:Cover|Back_cover|Illustrations|Manga)\.xhtml$", re.I)
def classify(fn):
    if AFTER_RE.search(fn):
        return "after"
    if NOTE_RE.search(fn):
        return "note"
    if INFO_RE.search(fn):
        return "info"
    if INTRO_RE.search(fn):
        return "intro"
    if IMG_PAGE_RE.search(fn):
        return "img"
    if content_sequence(fn) is not None:
        return "content"
    return "other"


# P9 例外：赛事项目名里的「公里」（如「十公里长跑」「十公里赛跑」）按中文体育
# 定名惯例保留；P9 只约束一般距离、时速等单位用法（如「直径达十公里左右」）。
# 依据 docs/translation-spec.md §1.6「例外（项目名分轨）」。
# 词表是封闭集合：新增赛事类型词须同步该规范文档。
P9_EVENT_SUFFIXES = ("长跑", "赛跑", "路跑", "马拉松", "竞走", "接力", "越野", "健走", "徒步")

# P15 比况助词「似的」的异形「似地」：只在**非黏着**位置报。
# 下列字开头的两字词与「似」构成 似-compound（类似／状似／形似／近似／相似／
# 好似／恰似／神似／酷似／胜似／貌似／疑似／宛似），其后接「地」时 `似地` 只是
# 「似＋地N／地＋V」的拼接，不是比况助词，不报（如「类似地铁出入口」「状似地下暗渠」）。
# 字表是封闭集合：新增须同步 docs/translation-spec.md §1.9 的判定口径。
P15_SIDI_COMPOUND_PREFIX = "类状形近相好恰神酷胜貌疑宛似"

P15_SIDI_RE = re.compile(r"(?<![%s])似地" % P15_SIDI_COMPOUND_PREFIX)

# P15 拟声词「噼里啪啦」的异形写法：霹／劈／噼 起头、里／哩／雳 承接，末字「啦／拉」
# 都归到规范词形；标准写法本身用负向前瞻放过。
P15_PALA_RE = re.compile(r"(?!(?:噼里啪啦))[噼劈霹][里哩雳]啪[啦拉]")

# P11 示例词：翻译规范 1.7 的**机械覆盖**部分（正则, re 标志, 报错说明）。
# 「噗噗」「哔哔」与中文合法拟声（电子音、笑声）同形，**不设机械检查**，转人工判断——
# 规范里保留该禁令，但这里不列规则，否则会命中大量正常文本。
P11_EXAMPLES = (
    (r"(?<![\u3400-\u9fff])切！", 0,
     "「切！」：规范示例建议「チッ！」译为「啧！」而非「切！」（排除“一切！”），"),
    (r"啊啦", 0, "「啊啦」：规范提示「あら」不译为「啊啦」，"),
    (r"呀嘞呀嘞", 0, "「呀嘞呀嘞」：规范提示「やれやれ」不译为「呀嘞呀嘞」，"),
    (r"[呀雅压][吼呵呼嗬嚯轰]", 0,
     "「呀吼/呀呵/呀呼」：规范要求やっほー类招呼语译为「嗨」「你好」等中文招呼语，不音译，"),
    (r"\bYAHOO\b|\bYahoo\b", 0,
     "「YAHOO/Yahoo」：规范要求やっほー类招呼语不得写成拉丁化音译（若确为网站名可忽略），"),
    (r"吥", 0, "「吥吥」：规范要求ぶっぶー类否定拟声译为「错了」「错啦」等，不音译，"),
    (r"\bbubu\b", re.I, "「bubu」：规范要求ぶっぶー类否定拟声不得写成拉丁化音译，"),
)

# P16：正文繁体字残留。字表由 OpenCC TSCharacters（繁->简，Apache-2.0）生成，
# 只保留中文正文中确属繁体形的字；简繁同形或中文规范本就用该字形的写法
# （著/祇/潟/捍/瞭/吋/乾）与已裁定保留的专名用字（姪/燐/鮟/鱇）不入表。
# 重新生成方法：取 TSCharacters 的 key，限定 U+4E00–U+9FFF，减去上述例外。
P16_TRADITIONAL = (
    "丟並亂亙亞佇佈佔併來侖侶侷俁係俔俠俥俬倀倆倈倉個們倖倫倲偉偑側偵偽傌傑傖傘備傢傭傯傳傴債傷傾僂僅僉僑僕僞僤僥僨僱價儀儁儂"
    "億儈儉儎儐儔儕儘償優儲儷儸儺儻儼兇兌兒兗內兩冊冑冪凈凍凜凱別刪剄則剋剎剗剛剝剮剴創剷劃劄劇劉劊劌劍劏劑劚勁動務勛勝勞勢勣"
    "勩勱勳勵勸勻匭匯匱區協卹卻卽厙厠厤厭厲厴參叄叢吒吳吶呂咼員唄唸問啓啞啟啢喎喚喪喫喬單喲嗆嗇嗊嗎嗚嗩嗰嗶嘆嘍嘓嘔嘖嘗嘜嘩嘮"
    "嘯嘰嘵嘸嘽噁噓噚噝噠噥噦噯噲噴噸噹嚀嚇嚌嚐嚕嚙嚥嚦嚧嚨嚮嚲嚳嚴嚶囀囁囂囅囈囉囌囑囪圇國圍園圓圖團垻埡埨埰執堅堊堖堝堯報場"
    "塊塋塏塒塗塚塢塤塵塸塹塿墊墜墠墮墰墳墶墻墾壇壋壎壓壗壘壙壚壜壞壟壠壢壩壪壯壺壼壽夠夢夥夾奐奧奩奪奬奮奼妝姍姦娙娛婁婦婭媧"
    "媯媰媼媽嫋嫗嫵嫺嫻嫿嬀嬃嬈嬋嬌嬙嬡嬤嬪嬰嬸孃孋孌孫學孻孿寀寢實寧審寫寬寵寶將專尋對導尷屆屍屓屜屢層屨屬岡峯峴島峽崍崑崗崙"
    "崢崬嵐嵗嵽嵾嶁嶄嶇嶔嶗嶠嶢嶧嶨嶮嶸嶺嶼嶽巋巒巔巖巘巰巹帥師帳帶幀幃幓幗幘幟幣幫幬幷幹幾庫廁廂廄廈廎廕廚廝廞廟廠廡廢廣廩廬"
    "廳弒弔弳張強彄彆彈彌彎彔彙彠彥彫彲彿後徑從徠復徵徹恆恥悅悞悵悶悽惡惱惲惻愛愜愨愴愷愾慄態慍慘慚慟慣慤慪慫慮慳慶慺慼慾憂憊"
    "憐憑憒憖憚憤憫憮憲憶懇應懌懍懞懟懣懤懨懲懶懷懸懺懼懾戀戇戔戧戩戰戱戲戶扞拋拚挩挱挾捨捫捱捲掃掄掆掗掙掛採揀揚換揮揯損搖搗"
    "搧搵搶摑摜摟摯摳摶摺摻撈撏撐撓撝撟撣撥撫撲撳撻撾撿擁擄擇擊擋擓擔據擠擡擣擬擯擰擱擲擴擷擺擻擼擽擾攄攆攏攔攖攙攛攜攝攢攣攤"
    "攪攬敎敓敗敘敵數斂斃斆斕斬斷於旂旣昇時晉晛晝暈暉暐暘暢暫曄曆曇曉曏曖曠曥曨曬書會朥朧朮東枴柵柺査桱桿梔梘梜條梟梲棄棊棖棗"
    "棟棡棧棲棶椏椲楊楓楨業極榘榦榪榮榲榿構槍槓槤槧槨槮槳槶槼樁樂樅樑樓標樞樢樣樧樫樳樸樹樺樿橈橋機橢橫橯檁檉檔檜檟檢檣檮檯檳"
    "檸檻櫃櫍櫓櫚櫛櫝櫞櫟櫥櫧櫨櫪櫫櫬櫱櫳櫸櫻欄欅權欏欒欓欖欞欽歎歐歟歡歲歷歸歿殘殞殤殨殫殭殮殯殰殲殺殻殼毀毆毿氂氈氌氣氫氬氳"
    "氾汎汙決沒沖況泝洩洶浹浿涇涗涼淒淚淥淨淩淪淵淶淺渙減渢渦測渾湊湋湞湧湯溈準溝溫溮溳溼滄滅滌滎滙滬滯滲滷滸滻滾滿漁漊漍漚漢"
    "漣漬漲漵漸漿潁潑潔潕潙潚潛潤潯潰潷潿澀澆澇澐澗澠澤澦澩澫澮澱澾濁濃濄濆濕濘濚濛濜濟濤濧濫濰濱濺濼濾瀂瀅瀆瀇瀉瀋瀏瀕瀘瀝瀟"
    "瀠瀦瀧瀨瀰瀲瀾灃灄灑灒灕灘灙灝灡灣灤灧灩災為烏烴無煉煒煙煢煥煩煬煱熅熒熗熰熱熲熾燀燁燈燉燒燖燙燜營燦燬燭燴燶燻燼燾爍爐爛"
    "爭爲爺爾牀牆牘牴牽犖犛犢犧狀狹狽猙猶猻獁獃獄獅獎獨獪獫獮獰獱獲獵獷獸獺獻獼玀現琱琺琿瑋瑒瑣瑤瑩瑪瑲璉璊璕璗璡璣璦璫璯環璵"
    "璸璽璿瓅瓊瓏瓔瓚瓛甌甕產産畝畢畫異畵當疇疊痙痠痾瘂瘋瘍瘓瘞瘡瘧瘮瘲瘺瘻療癆癇癉癒癘癟癡癢癤癥癧癩癬癭癮癰癱癲發皁皚皰皸皺"
    "盃盜盞盡監盤盧盪眞眥眾睍睏睜睞瞘瞜瞞瞶瞼矇矓矚矯硃硜硤硨硯碕碩碭碸確碼碽磑磚磠磣磧磯磽磾礄礎礐礙礦礪礫礬礱祕祿禍禎禕禡禦"
    "禪禮禰禱禿秈稅稈稏稜稟種稱穀穇穌積穎穠穡穢穩穫穭窩窪窮窯窵窶窺竄竅竇竈竊竪競筆筍筧筴箇箋箏箚節範築篋篔篠篢篤篩篳篸簀簍簑"
    "簞簡簣簫簹簽簾籃籅籌籔籙籛籜籟籠籤籩籪籬籮籲粵糉糝糞糧糰糲糴糶糹糾紀紂紃約紅紆紇紈紉紋納紐紓純紕紖紗紘紙級紛紜紝紞紡紬紮"
    "細紱紲紳紵紹紺紼紿絀終絃組絅絆絎結絕絛絝絞絡絢給絨絪絰統絲絳絶絹絺綁綃綄綆綈綉綌綎綏綐綑經綖綜綝綞綠綡綢綣綧綪綫綬維綯綰"
    "綱網綳綴綵綸綹綺綻綽綿緄緇緊緋緑緒緓緔緗緘緙線緝緞締緡緣緦編緩緬緯緱緲練緶緹緻緼縈縉縊縋縐縑縕縗縛縝縞縟縣縧縫縭縮縯縱縲"
    "縳縴縵縶縷縹總績繃繅繆繒織繕繚繞繡繢繩繪繫繭繮繯繰繳繶繸繹繻繼繽繾繿纁纆纇纈纊續纍纏纓纔纕纖纘纜缽罃罈罌罎罰罵罷羅羆羈羋"
    "羣羥羨義羶習翫翬翹翽耬耮聖聞聯聰聲聳聵聶職聹聽聾肅脅脈脛脣脩脫脹腎腖腡腦腫腳腸膃膕膚膞膠膢膩膽膾膿臉臍臏臘臚臟臠臢臥臨臺"
    "與興舉舊舖舘艙艤艦艫艱艷芻苧茲荊莊莖莢莧菴菸萇萊萬萴萵葒葤葦葯葷蒍蒐蒓蒔蒕蒞蓀蓆蓋蓮蓯蓴蓽蔄蔔蔘蔞蔣蔥蔦蔭蔯蔿蕁蕆蕎蕒蕓"
    "蕕蕘蕢蕩蕪蕭蕷薀薈薊薌薑薔薘薟薦薩薴薵薹薺藍藎藝藥藪藭藴藶藹藺蘀蘄蘆蘇蘊蘋蘚蘞蘟蘢蘭蘺蘿虆虉處虛虜號虧虯蛺蛻蜆蝀蝕蝟蝦蝨"
    "蝸螄螞螢螮螻螿蟄蟈蟎蟣蟬蟯蟲蟳蟶蟻蠁蠅蠆蠍蠐蠑蠔蠟蠣蠨蠱蠶蠻衆衊術衕衚衛衝袞袷裊裏補裝裡製複褌褘褲褳褸褻襀襇襉襏襖襝襠襤"
    "襪襬襯襲襴覈見覎規覓視覘覡覥覦親覬覯覲覷覺覽覿觀觴觶觸訁訂訃計訊訌討訏訐訒訓訕訖託記訛訝訟訢訣訥訩訪設許訴訶診註証詀詁詆"
    "詎詐詒詔評詖詗詘詛詝詞詠詡詢詣試詩詪詫詬詭詮詰話該詳詵詷詼詿誄誅誆誇誌認誑誒誕誘誚語誠誡誣誤誥誦誨說説誰課誶誹誼誾調諂諄"
    "談諉請諍諏諑諒諓論諗諛諜諝諞諟諡諢諤諦諧諫諭諮諱諲諳諴諶諷諸諺諼諾謀謁謂謄謅謊謎謏謐謔謖謗謙謚講謝謠謡謨謫謬謭謳謹謾譁證"
    "譎譏譓譖識譙譚譜譞譟譫譭譯議譴護譸譽譾讀讅變讋讌讎讒讓讕讖讚讜讞谿豈豎豐豔豬豶貍貓貙貝貞貟負財貢貧貨販貪貫責貯貰貲貳貴貶"
    "買貸貺費貼貽貿賀賁賂賃賄賅資賈賊賑賒賓賕賙賚賜賞賠賡賢賣賤賦賧質賫賬賭賰賴賵賺賻購賽賾贄贅贇贈贊贋贍贏贐贓贔贖贗贛贜赬趕"
    "趙趨趲跡踐踰踴蹌蹕蹟蹠蹣蹤蹺躂躉躊躋躍躎躑躒躓躕躚躡躥躦躪軀車軋軌軍軏軑軒軔軛軝軟軤軫軲軸軹軺軻軼軾較輄輅輇輈載輊輋輒輓"
    "輔輕輗輛輜輝輞輟輥輦輩輪輬輮輯輳輶輸輻輼輾輿轀轂轄轅轆轉轍轎轔轟轡轢轤辦辭辮辯農迴逕這連週進遊運過達違遙遜遞遠遡適遲遶遷"
    "選遺遼邁還邇邊邏邐郟郵鄆鄉鄒鄔鄖鄧鄩鄭鄰鄲鄳鄴鄶鄺酇酈醃醖醜醞醟醣醫醬醱醲釀釁釃釅釋釐釒釓釔釕釗釘釙針釣釤釦釧釩釴釵釷釹"
    "釺釾釿鈀鈁鈃鈄鈅鈇鈈鈉鈍鈎鈐鈑鈒鈔鈕鈞鈡鈣鈥鈦鈧鈮鈰鈳鈴鈷鈸鈹鈺鈽鈾鈿鉀鉅鉆鉈鉉鉊鉋鉍鉑鉕鉗鉚鉛鉝鉞鉢鉤鉥鉦鉧鉬鉭鉮鉳鉶"
    "鉷鉸鉺鉻鉿銀銃銅銈銍銑銓銖銘銚銛銜銠銣銥銦銨銩銪銫銬銱銳銶銷銹銻銼鋁鋃鋅鋇鋌鋏鋐鋒鋗鋙鋝鋟鋣鋤鋥鋦鋨鋩鋪鋭鋮鋯鋰鋱鋶鋸鋹"
    "鋼錀錁錄錆錇錈錏錐錒錕錘錙錚錛錞錟錠錡錢錤錦錨錩錫錮錯録錳錶錸錼鍀鍁鍃鍅鍆鍇鍈鍊鍋鍍鍔鍘鍚鍛鍠鍤鍥鍩鍬鍭鍰鍵鍶鍺鍼鍾鎂鎄"
    "鎇鎊鎌鎓鎔鎖鎘鎚鎛鎝鎡鎢鎣鎦鎧鎩鎪鎬鎭鎮鎰鎲鎳鎵鎶鎸鎿鏃鏇鏈鏌鏍鏏鏐鏑鏗鏘鏜鏝鏞鏟鏡鏢鏤鏨鏰鏵鏷鏹鏺鏻鏽鐃鐄鐇鐋鐍鐏鐐鐒"
    "鐓鐔鐘鐙鐝鐠鐥鐦鐧鐨鐩鐫鐮鐯鐲鐳鐵鐶鐸鐺鐽鐿鑄鑊鑌鑑鑒鑔鑕鑞鑠鑣鑥鑪鑭鑰鑱鑲鑷鑹鑼鑽鑾鑿钁钂長門閂閃閆閈閉開閌閎閏閑閒間"
    "閔閘閡閣閤閥閨閩閫閬閭閱閲閶閹閻閼閽閾閿闃闆闇闈闉闊闋闌闍闐闑闒闓闔闕闖關闞闠闡闢闤闥陘陝陞陣陰陳陸陽隉隊階隑隕際隤隨險"
    "隮隯隱隴隸隻雋雖雙雛雜雞離難雲電霑霢霧霽靂靄靆靈靉靚靜靝靦靨鞏鞝鞦鞽韁韃韆韉韋韌韍韓韙韜韝韞韻響頁頂頃項順頇須頊頌頍頎頏"
    "預頑頒頓頔頗領頜頠頡頤頦頫頭頮頰頲頴頵頷頸頹頻頽顆題額顎顏顒顓顔顗願顙顛類顢顥顧顫顬顯顰顱顳顴風颭颮颯颱颳颶颸颺颻颼飀飄"
    "飆飈飛飠飢飣飥飩飪飫飭飯飱飲飴飼飽飾飿餃餄餅餈餉養餌餎餏餑餒餓餕餖餗餘餚餛餜餞餡館餬餱餳餵餶餷餸餺餼餾餿饁饃饅饈饉饊饋饌"
    "饑饒饗饘饜饞饢馬馭馮馱馳馴馹馼駁駃駉駐駑駒駓駔駕駘駙駛駝駟駡駢駪駭駰駱駸駼駿騁騂騄騅騊騌騍騎騏騑騖騙騞騠騤騧騫騭騮騰騱騵"
    "騶騷騸騾驀驁驂驃驄驅驊驌驍驎驏驕驗驚驛驟驢驤驥驦驪驫骯髏髒體髕髖髮鬆鬍鬚鬢鬥鬧鬨鬩鬮鬱鬹魎魘魚魛魟魢魨魯魴魷魺鮀鮁鮃鮆鮈"
    "鮊鮋鮍鮎鮐鮑鮒鮓鮚鮜鮝鮞鮠鮡鮣鮦鮪鮫鮭鮮鮳鮶鮸鮺鯀鯁鯇鯉鯊鯒鯔鯕鯖鯗鯛鯝鯡鯢鯤鯧鯨鯪鯫鯰鯴鯷鯻鯽鯿鰁鰂鰃鰆鰈鰉鰊鰌鰍鰏鰐"
    "鰒鰓鰛鰜鰟鰠鰣鰤鰥鰧鰨鰩鰭鰮鰱鰲鰳鰵鰶鰷鰹鰺鰻鰼鰾鱀鱂鱅鱈鱉鱒鱔鱖鱗鱘鱚鱝鱟鱠鱣鱤鱧鱨鱭鱯鱲鱷鱸鱺鳥鳧鳩鳬鳲鳳鳴鳶鳾鴆鴇"
    "鴉鴒鴕鴛鴝鴞鴟鴣鴦鴨鴯鴰鴴鴷鴻鴿鵁鵂鵃鵏鵐鵑鵒鵓鵜鵝鵟鵠鵡鵪鵬鵮鵯鵰鵲鵷鵾鶄鶇鶉鶊鶓鶖鶘鶚鶠鶡鶥鶩鶪鶬鶯鶱鶲鶴鶹鶺鶻鶼鶿"
    "鷀鷁鷂鷄鷉鷊鷓鷖鷗鷙鷚鷟鷥鷦鷫鷭鷯鷲鷳鷴鷸鷹鷺鷽鸂鸇鸊鸌鸏鸑鸕鸘鸚鸛鸝鸞鹵鹹鹺鹼鹽麗麥麩麪麫麬麯麳麴麵麼麽黃黌點黨黲黴黶"
    "黷黽黿鼂鼉鼕鼴齊齋齎齏齒齔齕齗齘齙齜齟齠齡齣齦齧齪齬齮齯齲齶齷齼龍龎龐龑龔龕龜鿁鿓"
)
P16_RE = re.compile("[%s]" % P16_TRADITIONAL)
P16_SET = frozenset(P16_TRADITIONAL)

# ---------------------------------------------------------------------------
# 译注页（Note）检查：词表与判定口径的唯一来源
#
# 规范正文见 `docs/translation-spec.md` 3.2 与 `docs/epub-structure-spec.md`「译注页（Note）结构规约」。
# 本文件的常量是机器判定的唯一来源，规范与 `tools/README.md` 只留指针、不复制词表。
# 全库基线：73 个 `S<作品号>-Note.xhtml` / 856 条。
# ---------------------------------------------------------------------------

# 语言标签词表：同一语言只取规范译名，**不取库内多数派**——`纳瓦特语`(4:1)、
# `古诺斯语`(3:1) 的多数派写法恰好都不规范。`希腊语` 与 `古希腊语` **分列不合并**：
# 前者配现代希腊语单音调写法、后者配古希腊语多音调（带气号）写法，是语言的历史阶段差异。
NOTE_LANG_LABELS = {
    "拉丁语": "拉丁语", "拉丁文": "拉丁语", "拉丁语名": "拉丁语",
    "希伯来语": "希伯来语", "希伯来文": "希伯来语",
    "纳瓦特语": "纳瓦特尔语", "纳瓦特尔语": "纳瓦特尔语",
    "古诺斯语": "古诺尔斯语", "古诺尔斯语": "古诺尔斯语",
    "希腊语": "希腊语", "古希腊语": "古希腊语",
    "梵语": "梵语", "英语": "英语", "法语": "法语", "德语": "德语", "俄语": "俄语",
    "意大利语": "意大利语", "西班牙语": "西班牙语", "葡萄牙语": "葡萄牙语",
    "冰岛语": "冰岛语", "乌克兰语": "乌克兰语", "加泰罗尼亚语": "加泰罗尼亚语",
    "越南语": "越南语", "弗里吉亚语": "弗里吉亚语", "匈牙利语": "匈牙利语", "日语": "日语",
}
NOTE_LANG_CANONICAL = frozenset(NOTE_LANG_LABELS.values())
NOTE_LANG_LABEL_RE = re.compile(r"（([^（）：:]{1,10})[：:]([^（）]*)）")

# 剥除直引内容（「」『』）后检查语体，避免角色台词或故事引文里的「我」「其实」误报。
_NOTE_QUOTE_RE = re.compile(r"「[^」]*」|『[^』]*』")

# P23 语体禁止项：拦截第一人称译者随笔腔、对读者呼语、口语化表述、禁用考据口语与未完成标记。
NOTE_STYLE_BAD_PATTERNS = (
    (re.compile(r"(?:我就|我不|我把|我选|我个人|我也不|我也没|这里我)"),
     "含第一人称译者随笔腔，应改写为客观书面语"),
    (re.compile(r"(?:各位读者|读者(?:们|朋友)|或许大家|相信大家|实际上大家|大家都|大家在)"),
     "含对读者呼语，应改写为客观书面语"),
    (re.compile(r"^其实|有种[^，。]{0,12}的感觉|注解一下|硬凹"),
     "含规范禁用的口语化表述，应改写为客观书面语"),
    (re.compile(r"(?<![A-Za-z])neta(?![A-Za-z])|neta自", re.I),
     "含禁用考据口语「neta」，应改用「可能取自／可能来源于」等书面表述"),
    (re.compile(r"（待[^）]{0,12}）|\(待[^)]{0,12}\)"),
     "含未完成考据标记，应补全信息或删除"),
)

# P23 词条界说前的冗余指示语起句：
# 只拦截「这里的X指…」「这里指的可能是…」等冗余前缀，
# 放行「此处为前期过时设定」「此处保留原文」等句级语境锚定。
NOTE_REDUNDANT_DEICTIC_LEAD = (
    (re.compile(r"^(?:这里|此处|本文中?|本作中?|本卷中?|本书中?)(?:的|所称的?)「?[^，。；：]{1,14}」?(?:指的是|是指|指的就是|指|即|是|为|意为)"),
     "词条界说前含冗余指示语（如「这里的X指…」），建议删去指示语"),
    (re.compile(r"^(?:这里|此处)(?:指的(?:是|应该|可能)|是指|可能是指|应该是指)"),
     "起句含冗余指示语（如「这里指的可能是…」），建议改用「可能指／应该是」"),
)

# P23 机械套壳反模式：
# 拦截强套「词头，指…」「指＋完整句」「原文为＋主谓句」「X（X）」造成的病句。
NOTE_ANTIPATTERN_RULES = (
    (re.compile(r"^指(?:作者|插画中?|[A-Za-z\u4e00-\u9fff·]{2,14}(?:说过|的话语中|可由))"),
     "句首「指」后硬接完整事件或说明句，建议直接陈述"),
    (re.compile(r"^[^，。；：]{1,18}，指(?:日本(?:有|饭店)|[^，。]{1,14}(?:有[^，。]{1,16}(?:功能|说法|习惯)|一般是)|原文如此|日文中与[^，。]{1,10}音[近同]的词)"),
     "「词头，指」后接背景命题或套壳定义，易致主谓错位"),
    (re.compile(r"^原文为[^「『“”\"（(，。]{1,16}(?:是有|是用|有两种|误记为|故意)"),
     "「原文为」后接完整主谓句，应改作「原文中…」或重构句式"),
    (re.compile(r"^「?([\u4e00-\u9fffA-Za-z0-9]{2,12})」?（\1）"),
     "冗余「X（X）」括注，被注词与原文相同时不补括注"),
)

# 同义谓语词收敛：只收敛纯冗余写法，**只在本表的键上判定**。
# 按语法与语体分工刻意保留、不作合并：
#   `原文中`（方位状语，接完整陈述句）／`原文注释`（日文原书自带注）
#   `均为`、`原为`（身份或状态原本是）、`俗称`
#   `即`（等号关系）、`意为`／`意思为`（词义翻译）、`原指`（词源变迁）
NOTE_PREDICATE_CONVERGENCE = {
    "指的是": "指", "是指": "指", "指的就是": "指",
    "也称": "又称", "又名": "又称", "亦称": "又称",
    "原文是": "原文为",
    "根据": "据",
    "典出": "出自", "引自": "出自", "见于": "出自",
}
NOTE_PREDICATE_KEEP = frozenset({"即", "意为", "意思为", "原指"})

# 词表里带复合词陷阱的键：命中位置前若为本集合中的字，则该次出现不是收敛义，豁免。
# 实测：`S1_06-Note:note1`「日本神道中所使用的绳索，常见于神社内…」的「常见于」
# 是「常见＋于」而非引证义，盲替换会改成「常出自」；
# 「而是指」中的「是指」承接转折连词「而是」，也不作泛泛替换为「而是指→而指」。
NOTE_PREDICATE_GUARD = {"见于": "常", "是指": "而"}

# 不可见字符：LRM（希伯来文等 RTL 文本在 LTR 环境中的终止符）与 ZWJ（天城文
# 半体合写）是排版所需，**保留**；ZWNJ、ZWSP、BOM 与 NBSP 违规。
NOTE_INVIS_KEEP = frozenset({"\u200e", "\u200d"})
NOTE_INVIS_BAD = {
    "\u200c": "U+200C ZWNJ",
    "\u00a0": "U+00A0 NBSP",
    "\u200b": "U+200B ZWSP",
    "\ufeff": "U+FEFF BOM/ZWNBSP",
}

# 区间连接符：全库 25 处三种写法并存，**只报告不自动改**——`1897-1982` 是生卒年
# 通行写法、`1至1.8米` 改法不唯一，够不上 `text_norm.py`「替换值唯一确定」的门槛。
NOTE_RANGE_PATTERNS = (
    (re.compile(r"\d+\s*至\s*\d+"), "区间用「至」，建议统一为浪纹连接号 ～（生卒年除外）"),
    (re.compile(r"\d{2,4}\s*-\s*\d{2,4}"), "区间用半角连字符，请确认是否为生卒年（生卒年可保留）"),
)

# 互参：稳定 note ID 不代表显示序号；`reorder_notes.py` 只按首引顺序移动条目，
# 保留 ID 与正文引用，不改注释文字。数字注号或「前者／后者」会在增删、重排后指错。
NOTE_XREF_BAD = (
    (re.compile(r"(详见|参见|见)\s*注释\s*\d+"), "以数字注号互参：重排后会指错，应直接给出被注词"),
    (re.compile(r"^(与)?前者|^后者"), "以「前者／后者」顺序指代互参：重排后会指错"),
)

# `S0_00-Note.xhtml` 第 7 行的**说明型条目**（阅读器弹注支持提示）不是译注，
# 不受语体与指示语规则约束——它是给读者看的操作说明，`如果你是跳转到这里的…` 属正常写法。
NOTE_EXPLANATORY_ENTRY = re.compile(r"^如果你是跳转到这里的")

# P17 半角括号判据的两项辅助字符类：
#   LATIN_RE   —— `(N)Ever_Say_Good_bye.` 这类英文串里的半角括号是英文写法，合法；
#   KAOMOJI_RE —— `(╯‵□′)╯︵┻━┻` 这类颜文字由半角 ASCII 符号构成，括号是组成部分，合法。
LATIN_RE = re.compile(r"[A-Za-z]")
KAOMOJI_RE = re.compile(r"[╯╰︵︶‵′□▽≧≦°∀Дﾟ⌒╭╮╲╱]")

# 每条检查：pattern -> (category, severity, message, flags)
# 全部在剥离标签的文本上执行；CJK 语境用后视/前视限定。
CHECK_TEXT = [
    # 半角标点：前后都是中文语境
    (re.compile(r"(?<=[%s])[,;](?=[%s])" % (CJKX, CJKX)), "P1", "error",
     "半角逗号/分号，中文语境应为全角，"),
    (re.compile(r"(?<=[%s])\.(?=[%s])" % (CJKX, CJKX)), "P1", "error",
     "半角句号/点，中文语境应为全角，"),
    (re.compile(r"(?<=[%s])\?(?=[%s])" % (CJKX, CJKX)), "P1", "error",
     "半角问号，应为全角？，"),
    (re.compile(r"(?<=[%s])!(?=[%s!?])" % (CJKX, CJKX)), "P1", "error",
     "半角感叹号，应为全角！，"),
    (re.compile(r"(?<=[%s]):(?=[%s])" % (CJKX, CJKX)), "P1", "error",
     "半角冒号，应为全角：，"),
    # 半角波浪号
    (re.compile(r"(?<=[%s])~|~(?=[%s])" % (CJKX, CJKX)), "P2", "error",
     "半角波浪号~，应为全角～，"),
    # 问叹顺序：问号应在感叹号左边
    (re.compile(r"！？"), "P3", "error",
     "感叹号在问号前，统一为？！（问号始终在感叹号左边），"),
    # 省略号写成连续句号
    (re.compile(r"。{2,}"), "P4", "error",
     "连续句号疑似省略号，应使用……，"),
    # 省略号后带句号/点号
    (re.compile(r"…+[。・.]"), "P5", "error",
     "省略号后保留句号/点号，按规范不保留，"),
    # 弯引号夹中文：前后均为中文语境
    (re.compile(r"(?<=[%s])[“”‘’](?=[%s])" % (CJKX, CJKX)), "P6", "error",
     "弯引号“”/‘’用于中文语境，应使用直角引号「」『』，"),
    (re.compile(r"(?<=[%s])[“”](?=[、。，；：？！」』）])" % CJKX), "P6", "error",
     "弯引号“”用于中文语境，应使用直角引号「」『』，"),
    (re.compile(r"(?<=[「『（、。，；：？！])[“”](?=[%s])" % CJKX), "P6", "error",
     "弯引号“”用于中文语境，应使用直角引号「」『』，"),
    # 日文点号 ・
    (re.compile(r"・"), "P7", "warning",
     "日文点号・，与全书主导的间隔号·不一致，建议统一（规范：勿与日文点号混淆），"),
    # 单位（赛事项目名中的「公里」豁免，见 P9_EVENT_SUFFIXES）
    (re.compile(r"公斤|公里(?!%s)" % "|".join(P9_EVENT_SUFFIXES)), "P9", "warning",
     "单位“公斤/公里”，规范建议对应キロ用 千克/千米（赛事项目名如“十公里长跑”除外），"),
    # 语气词/音译（示例词表见 P11_EXAMPLES；「噗噗」「哔哔」与合法拟声同形，不设机械检查）
    *[(re.compile(pattern, flags), "P11", "info", message)
      for pattern, flags, message in P11_EXAMPLES],
    # 单个省略号（非 …… 连用）
    (re.compile(r"(?<![…])…(?![…])"), "P12", "info",
     "单个省略号…（未与另一个…组成……），请确认是否有意为之，"),
    # 连续 ASCII 空格（仅正文文件触发，标题行另行排除）
    (re.compile(r" {3,}"), "P13", "info",
     "连续 ASCII 空格（3+），疑似交稿残留或断断续续表达，请确认，"),
    # 小数用阿拉伯数字：汉字数字+小数点+汉字数字 不符合中文数字写法
    (re.compile(r"[〇零一二三四五六七八九][.．・·][〇零一二三四五六七八九]+"), "P14", "error",
     "小数应使用阿拉伯数字（如 0.7），不得写成汉字数字+小数点（如 〇.七、三·五），"),
    # 淘汰异形词残留（规范推荐使用《第一批异形词整理表》及《现代汉语词典》推荐词形）
    (re.compile(r"(?<!想)想像(?!(?:这|那)(?:样|般))"), "P15", "warning",
     "淘汰异形词「想像」，规范建议统一为「想象」（若为动词“想”＋“像……”等句法组合可忽略），"),
    (P15_SIDI_RE, "P15", "warning",
     "淘汰异形词「似地」，规范建议统一为比况助词「似的」（黏着组合如“类似地”“状似地”不报），"),
    (P15_PALA_RE, "P15", "warning",
     "淘汰拟声词异形写法，规范建议统一为「噼里啪啦」（「霹哩啪啦」「劈里啪啦」等不作保留），"),
    # 繁体字残留（字表见 P16_TRADITIONAL；包装页与含假名的原文引用行在下文豁免）
    (P16_RE, "P16", "warning",
     "正文出现繁体字，X 版一律用简体（汉化组的繁简混杂不保留；日文原文引用可忽略），"),
]

# P26：日期写法与数字域合规，规则正文见 `docs/translation-spec.md` 1.6 与 7。
# 故事体（含无内容序短篇与特典 `other`）统一用汉字数字＋占位零「〇」；功能页／图页仅拦截数字与单位间夹空格。
P26_STORY_KINDS = frozenset({"content", "after", "other"})
P26_DATE_RULES = (
    (re.compile(r"[一二](?=[〇零一二三四五六七八九]{3}年)[〇零一二三四五六七八九]*零[〇零一二三四五六七八九]*年"),
     True, "error", "四位汉字纪年占位零混用「零」，应使用「〇」（U+3007），"),
    (re.compile(r"(?<![A-Za-z0-9.\-])(?:1[1-9]\d{2}|20\d{2})年代?|(?<![A-Za-z0-9.\-])[1-9]0年代|(?:公元前?|西历|公历|纪元前?)\d{1,4}年代?"),
     True, "error", "故事体历法年份／年代应使用汉字数字（四位年份用〇），"),
    (re.compile(r"(?<![A-Za-z0-9.])(?:[1-9]|1\d|2[0-9])(?:[～~至\-](?:[1-9]|1\d|2[0-9]))?\s*世纪"),
     True, "error", "故事体世纪表达应使用汉字数字，"),
    (re.compile(r"(?<![A-Za-z0-9.\-])(?:1[0-2]|[1-9])\s*月\s*(?:3[01]|[12]?\d)\s*[日号]"),
     True, "error", "故事体日期应使用汉字数字与「日」，"),
    (re.compile(r"(?<![A-Za-z0-9.\-])(?:1[0-2]|[1-9])月(?!(?:\s*(?:3[01]|[12]?\d)\s*[日号])|[份\d])"),
     True, "error", "故事体月份应使用汉字数字，"),
    (re.compile(r"(?<![A-Za-z0-9.\-月第0-9])(?:[1-9]|[12]\d|3[01])日(?![前后内里间多来元币本常文语记志期历游])"),
     True, "warning", "故事体疑似使用阿拉伯纯日期，若非时长应改为汉字数字，"),
    (re.compile(r"(?<![A-Za-z0-9.\-])[0-9]+\s+(?:年|年代|月|日|世纪)"),
     False, "error", "数字与时间单位之间不应保留空格（如 1872 年 应写作 1872年），"),
)

# 假名残留（仅 content 文件）
KANA_RE = re.compile(r"[%s]" % KANA)

# P27：非规范形状符。日文形状描写（`くの字`／`コの字`）的中文成品只允许
# 日文字形符「く字形」「コ字形」与拉丁字母形状（`U字形`、`V字形` 等）。
# 注音符号（U+3105–U+312F）与不用于现代形状描述的生僻古字（`匚` U+531A）
# 不得作为中文形状符——它们既不在 KANA 范围（P8 检不出），也不是中文惯用写法。
# 依据 docs/translation-spec.md §5.13 与 docs/translation-name-rulings.md §9。
P27_SHAPE_RE = re.compile(r"[「『]?([\u3105-\u312f]|匚)[」』]?字[形状]?")

# P8 形状描述白名单：日文形状符是原作高频的折角与围合描写。
# 中文成品保留对应字形符，统一写作裸写形态（不带引号）：
#   `くの字`（平假名折角，如 `くの字に折れ曲がる`） → 「く字形」
#   `コの字`（片假名围合开口，如 `コの字の壁`）     → 「コ字形」
# 两者都是有意义保留的日文字形符，不算漏翻，P8 不予报告。
# 依据 docs/translation-spec.md §5.13「形状描述用日文字形符」与
# docs/translation-name-rulings.md §9 的形状描述条目。
# 只豁免「く/コ」+ 字/字形/字状 这一固定形态，其余假名残留照常报告。
P8_SHAPE_EXEMPT_RE = re.compile(r"(?:く|コ)字形?")

# ruby 注音检查（逐行原始文本）
RT_RE = re.compile(r"<rt\b[^>]*>([^<]*)</rt>")
RUBY_OPEN_RE = re.compile(r"<ruby\b")
RT_OPEN_RE = re.compile(r"<rt\b")


def strip_p8_shape(text):
    """移除 P8 白名单里的形状描述符，供假名残留判定使用。"""
    return P8_SHAPE_EXEMPT_RE.sub("", text)


def unescape(t):
    return html.unescape(t)


def strip_tags(t):
    return TAG_RE.sub("", t)


def short(text, n=60):
    text = text.replace("\n", "␤").replace("\t", " ")
    return text if len(text) <= n else text[:n] + "…"


CJKX_RE = re.compile("[%s]" % CJKX)
_NOTE_PAREN_PAIR_RE = re.compile(r"\(([^()]*)\)")
_NOTE_PAREN_CHAR_RE = re.compile(r"[()]")
_NOTE_WORK_ID_RE = re.compile(r"【S\d+_[0-9A-Za-z_.]*】")
_NOTE_RARE_BRACKET_RE = re.compile(r"[【】〈〉［］]")

_CHECK_TEXT_ERROR = tuple(item for item in CHECK_TEXT if item[2] == "error")
_ERROR_ITEM_TRIGGERS = {
    "P2": "~",
    "P3": "！",
    "P4": "。。",
    "P5": "…",
    "P14": None,
}
_CHECK_TEXT_ERROR_GUARDED = tuple(
    (item, _ERROR_ITEM_TRIGGERS.get(item[1]))
    for item in _CHECK_TEXT_ERROR
)
_CHECK_TEXT_WARN = tuple(item for item in CHECK_TEXT if item[2] != "error" and item[1] != "P16")
_P16_ITEM = next(item for item in CHECK_TEXT if item[1] == "P16")
_ERROR_TEXT_TRIGGER = re.compile(r"[,;.?!:~“”‘’]|！？|。。|…[。・.]|[〇零一二三四五六七八九][.．・·]")
_WARN_INFO_TRIGGER = re.compile(
    r"・|公[斤里]|切！|啊啦|呀嘞呀嘞|[呀雅压][吼呵呼嗬嚯轰]|yahoo|吥|bubu|…|   |想像|似地|[噼劈霹][里哩雳]啪[啦拉]",
    re.I,
)
_P26_TRIGGER = re.compile(r"[0-9]|零[〇零一二三四五六七八九]*年")


def check_note(text, *, errors_only=False):
    """译注页（Note）条目检查；只在 fkind == 'note' 时由 check_text 调用。

    判定口径的唯一来源见本模块的 NOTE_* 常量与 `docs/translation-spec.md` 3.2。
    P17/P20 需要配对逻辑，因此不做成 CHECK_TEXT 的纯正则项。
    """
    hits = []
    body = text.strip()
    # 外壳行（`<h1 class="center">译注</h1>`、`<ul>`、`</ul>`）不参与条目检查
    if not body or body in ("译注", "</ul>"):
        return hits

    def add(cat, sev, msg, seg, n=72):
        hits.append((cat, sev, msg, short(seg, n)))

    # P17 半角括号：**两条并列的违规条件**，满足其一即违规，颜文字整体豁免。
    #   ① 配对片段内含 CJK（含全角标点）——`（endorphins)`、`(Sir … Frazer）`
    #   ② 片段是纯外文但**嵌在中文行文里**：前一个非空格字符是 CJK，且后一个
    #      非空格字符不是拉丁字母——`赫朗格尼尔 (Hrungnir)，`、`赫朗格尼尔 (Hrungnir)是` 违规；
    #      而 `(N)Ever_Say_Good_bye.` 后接 `E`、`Multiple Independently (Targetable) …`
    #      前接 `y`，两者都合法。
    # 未配对的孤立半角括号（`（endorphins)` 的 `)`、`(Sir … Frazer）` 的 `(`）用
    # ±12 字窗口取片段——孤立括号必与全角括号混用，窗口内必含 CJK。
    # 全库回测：Note 页 8 处半角括号 → 违规 6、合法 2，零误报零漏报。
    if "(" in body or ")" in body:
        paired = [(m.start(), m.end() - 1) for m in _NOTE_PAREN_PAIR_RE.finditer(body)]
        covered = {k for a, b in paired for k in range(a, b + 1)}
        targets = [(a, b, body[a:b + 1]) for a, b in paired]
        for m in _NOTE_PAREN_CHAR_RE.finditer(body):
            k = m.start()
            if k not in covered:
                targets.append((k, k, body[max(0, k - 12):k + 13]))
        for i, j, seg in targets:
            # 颜文字豁免：(╯‵□′)╯︵┻━┻ 一类由半角 ASCII 符号构成，括号是组成部分
            if KAOMOJI_RE.search(seg) or KAOMOJI_RE.search(body[max(0, i - 3):j + 4]):
                continue
            if CJKX_RE.search(seg):
                bad = True
            else:
                k = i - 1
                while k >= 0 and body[k] == " ":
                    k -= 1
                n = j + 1
                while n < len(body) and body[n] == " ":
                    n += 1
                prev_ch = body[k] if k >= 0 else ""
                next_ch = body[n] if n < len(body) else ""
                bad = bool(prev_ch and CJKX_RE.match(prev_ch) and not LATIN_RE.match(next_ch))
            if bad:
                add("P17", "error",
                    "中文语境半角括号，应改为全角（）（纯外文串与颜文字内的半角括号合法），", seg)

    # P20 括号配对：全角、半角各自的开闭数量必须相等。**分域判据**——Note 页的
    # `<li>` 是自足单元，可用严格判据；正文存在跨段整段括注，不得套用本判据。
    for op, cl, name in (("（", "）", "全角"), ("(", ")", "半角")):
        if body.count(op) != body.count(cl):
            add("P20", "error",
                "%s括号不配对（开 %d / 闭 %d），" % (name, body.count(op), body.count(cl)), body)

    if errors_only:
        return hits

    # P18 括号字符白名单：`【】``〈〉``［］` 各有合法用途（标题式标记／国标单书名号），
    # 只报告不自动改；`〔〕` 作补充说明时已由 text_norm.py 自动改为圆括号。
    # 作品号定界符 `【S…】`（书目录名与跨书引用用）是标识符而非标点，按 span 跳过。
    id_spans = [(m.start(), m.end()) for m in _NOTE_WORK_ID_RE.finditer(body)]
    for m in _NOTE_RARE_BRACKET_RE.finditer(body):
        if any(start <= m.start() < end for start, end in id_spans):
            continue
        add("P18", "warning",
            "非常用括号字符，请确认是否为标题式标记或单书名号（〔〕已由 text_norm 自动处理），",
            body[max(0, m.start() - 12):m.start() + 13])

    # P19 不可见字符（LRM/ZWJ 是 RTL 与天城文排版所需，见 NOTE_INVIS_KEEP，不报）
    for ch, nm in NOTE_INVIS_BAD.items():
        if ch in body:
            add("P19", "warning", "含不可见字符 %s，应删除或替换为全角空格，" % nm, body)

    # P21 区间连接符（只报告：改法不唯一，够不上自动规范化的门槛）
    for rx, msg in NOTE_RANGE_PATTERNS:
        for m in rx.finditer(body):
            add("P21", "info", msg + "，", body[max(0, m.start() - 10):m.end() + 10])

    # P22 语言标签：同一语言只取规范译名（词表见 NOTE_LANG_LABELS）
    for m in NOTE_LANG_LABEL_RE.finditer(body):
        raw = m.group(1)
        canon = NOTE_LANG_LABELS.get(raw)
        if canon and canon != raw:
            add("P22", "warning", "语言标签「%s」应统一为「%s」，" % (raw, canon), m.group(0))

    # P23 语体缺陷与机械套壳病句（说明型条目豁免；不拦截自然陈述句）
    if not NOTE_EXPLANATORY_ENTRY.match(body):
        unquoted = _NOTE_QUOTE_RE.sub("", body)
        for rx, msg in NOTE_STYLE_BAD_PATTERNS:
            if rx.search(unquoted):
                add("P23", "warning", msg + "，", body)
                break
        for rx, msg in NOTE_REDUNDANT_DEICTIC_LEAD:
            if rx.match(body):
                add("P23", "warning", msg + "，", body)
                break
        for rx, msg in NOTE_ANTIPATTERN_RULES:
            if rx.search(body):
                add("P23", "warning", msg + "，", body)
                break

    # P24 同义谓语词收敛（只查起句区，且不打散 NOTE_PREDICATE_KEEP 三族）
    zone = body[:30]
    for word, canon in NOTE_PREDICATE_CONVERGENCE.items():
        i = zone.find(word)
        if i == -1:
            continue
        # 复合词陷阱：`常见于` 的 `见于` 不是引证义（见 NOTE_PREDICATE_GUARD）
        guard = NOTE_PREDICATE_GUARD.get(word)
        if guard and i > 0 and zone[i - 1] == guard:
            continue
        add("P24", "info", "谓语词「%s」应收敛为「%s」，" % (word, canon), zone)
        break

    # P25 互参：数字注号与顺序指代会被 reorder_notes.py 静默改错
    for rx, msg in NOTE_XREF_BAD:
        for m in rx.finditer(body):
            add("P25", "warning", msg + "，", body[max(0, m.start() - 10):m.end() + 12])

    return hits


def _append_regex_hits(hits, text, rx, cat, sev, msg, *, line=""):
    """按匹配收集命中条目，截取前后 12 字作样例。"""
    for m in rx.finditer(text):
        if (cat == "P5" and m.end() == len(text.rstrip()) and m[0].endswith(".")
                and has_foreign_code_period(line)):
            continue
        s = max(0, m.start() - 12)
        example = text[s:m.end() + 12]
        hits.append((cat, sev, msg, short(example, 72)))


def _check_text_from_stripped(text, line, fkind, *, errors_only=False, has_kana=None):
    hits = []
    if not text.strip():
        return hits

    def get_has_kana():
        nonlocal has_kana
        if has_kana is None:
            has_kana = bool(KANA_RE.search(text))
        return has_kana

    has_err = _ERROR_TEXT_TRIGGER.search(text) is not None
    if errors_only:
        if has_err:
            for (rx, cat, sev, msg), trig in _CHECK_TEXT_ERROR_GUARDED:
                if trig is not None and trig not in text:
                    continue
                _append_regex_hits(hits, text, rx, cat, sev, msg, line=line)
    else:
        has_warn = _WARN_INFO_TRIGGER.search(text) is not None
        if has_err and has_warn:
            for rx, cat, sev, msg in CHECK_TEXT:
                if cat == "P7" and fkind == "note":
                    continue
                if cat == "P13" and (fkind != "content" or "<h1" in line or "<h2" in line):
                    continue
                if cat == "P16" and (fkind != "content" or P16_SET.isdisjoint(text) or get_has_kana()):
                    continue
                _append_regex_hits(hits, text, rx, cat, sev, msg, line=line)
        elif has_err:
            for (rx, cat, sev, msg), trig in _CHECK_TEXT_ERROR_GUARDED:
                if trig is not None and trig not in text:
                    continue
                _append_regex_hits(hits, text, rx, cat, sev, msg, line=line)
            if fkind == "content" and not P16_SET.isdisjoint(text) and not get_has_kana():
                _append_regex_hits(hits, text, *_P16_ITEM)
        elif has_warn:
            for rx, cat, sev, msg in _CHECK_TEXT_WARN:
                if cat == "P7" and fkind == "note":
                    continue
                if cat == "P13" and (fkind != "content" or "<h1" in line or "<h2" in line):
                    continue
                _append_regex_hits(hits, text, rx, cat, sev, msg)
            if fkind == "content" and not P16_SET.isdisjoint(text) and not get_has_kana():
                _append_regex_hits(hits, text, *_P16_ITEM)
        elif fkind == "content" and not P16_SET.isdisjoint(text) and not get_has_kana():
            _append_regex_hits(hits, text, *_P16_ITEM)

    if _P26_TRIGGER.search(text):
        is_story = fkind in P26_STORY_KINDS
        for rx, story_only, sev, msg in P26_DATE_RULES:
            if story_only and not is_story:
                continue
            if errors_only and sev != "error":
                continue
            _append_regex_hits(hits, text, rx, "P26", sev, msg)
    # P27：注音符号／生僻古字作形状符（仅正文内容文件；日文引用行豁免）
    if not errors_only and fkind == "content" and not get_has_kana():
        _append_regex_hits(
            hits, text, P27_SHAPE_RE, "P27", "warning",
            "正文用注音符号或生僻古字作形状符，应改用日文字形符"
            "（く字形／コ字形）或拉丁字母形状（如 U字形），",
        )
    if fkind == "note":
        hits.extend(check_note(text, errors_only=errors_only))
    return hits


def check_text(line, fkind, *, errors_only=False):
    """对剥离标签的文本跑 TEXT 检查，返回 (category, severity, message, example) 列表。

    先整段移除 <style>/<script>/<rt> 块避免 CSS、JS、注音泄漏，再剥标签、反转义。
    类别级豁免：
    - P7 日文点号・：Note 页引用日文原文属合法，跳过；
    - P13 连续空格：仅对正文内容文件判定，且跳过 h1/h2 标题行。
    Note 页另跑 check_note（P17–P25），P26 按故事体与功能页分域判定。
    """
    return _check_text_from_stripped(strip_to_text(line), line, fkind, errors_only=errors_only)


def check_ruby(line, fkind):
    """ruby 注音检查（基于原始行；正文与后记的 <rt> 不得残留日文假名）。"""
    if "<r" not in line:
        return []
    hits = []
    rt_opens = len(RT_OPEN_RE.findall(line))
    ruby_opens = len(RUBY_OPEN_RE.findall(line))
    if ruby_opens and rt_opens == 0:
        hits.append(("P10", "info", "ruby 标签缺少 <rt> 注音，请确认是否漏注音。", short(strip_tags(line), 50)))
    for m in RT_RE.finditer(line):
        content = m.group(1)
        if not content.strip():
            hits.append(("P10", "info", "注音 <rt> 内容为空。", short(strip_tags(line), 50)))
        elif fkind in ("content", "after") and KANA_RE.search(content):
            hits.append(("P10", "warning",
                         "注音 <rt> 含日文假名（%s），按规范日文注音应译为汉语（若为原文引用可忽略）。" % short(content, 20),
                         short(strip_tags(line), 50)))
    return hits


def check_kana(text, line_no=None, fn=None):
    hits = []
    # P8 白名单：「く字形」「コ字形」是规范形状描述符，不按假名残留处理
    for m in KANA_RE.finditer(strip_p8_shape(text)):
        s = max(0, m.start() - 10)
        example = text[s:m.end() + 20]
        hits.append(("P8", "warning",
                     "正文出现日文假名，疑似漏翻；若为原文引用或特殊效果可忽略"
                     "（形状描述保留「く字形」「コ字形」，已豁免）。",
                     short(example, 60)))
        break  # 每行只报一条
    return hits


def audit_line(line: str, fkind: str, *, errors_only=False) -> list[tuple[str, str, str, str]]:
    """按成品分区检查一行行内 XML，供交稿预览和归档检查共用。"""
    hits = [] if errors_only else check_ruby(line, fkind)
    text = strip_to_text(line)
    if text.strip():
        hits.extend(_check_text_from_stripped(text, line, fkind, errors_only=errors_only))
        if fkind == "content" and not errors_only:
            hits.extend(check_kana(text))
    return hits


def audit_book(
    text_dir,
    *,
    errors_only=False,
    text_by_name: dict[str, str] | None = None,
    middot_counter: list[int] | None = None,
) -> list[tuple[str, int, str, str, str, str]]:
    """检查一本书的 `OEBPS/Text/` 目录，返回全部命中；只读，不写任何文件。

    返回 (file, line, category, severity, message, example) 列表，供本文件的
    `main()` 与 `tools/publish_preflight.py` 共用——发布预检只取 `severity ==
    "error"` 的项作阻断，warning／info 仍只报告（见 `tools/README.md` 的门禁列）。
    """
    findings: list[tuple[str, int, str, str, str, str]] = []
    if text_by_name is not None:
        items = [(fn, None) for fn in sorted(text_by_name) if fn.endswith(".xhtml")]
    else:
        items = [
            (fn, os.path.join(text_dir, fn))
            for fn in sorted(os.listdir(text_dir))
            if fn.endswith(".xhtml")
        ]
    for fn, path in items:
        fkind = classify(fn)
        if text_by_name is not None:
            raw = text_by_name[fn]
        else:
            assert path is not None
            with open(path, encoding="utf-8-sig") as f:
                raw = f.read()
        if middot_counter is not None and "·" in raw:
            middot_counter[0] += strip_tags(html.unescape(raw)).count("·")
        for ln, line in enumerate(raw.splitlines(), 1):
            for cat, sev, msg, ex in audit_line(line, fkind, errors_only=errors_only):
                findings.append((fn, ln, cat, sev, msg, ex))
    return findings


def _run():
    configure_output()
    ap = argparse.ArgumentParser(
        description="检查中文成品正文的翻译与修嵌规范符合性（只读，无需日文参考）")
    source = ap.add_mutually_exclusive_group()
    source.add_argument("--root", default=None, help="中文输入根目录（默认 EPUB/）")
    source.add_argument("--cache", default=None, help="兼容参数：显式中文输入根目录")
    ap.add_argument("--output", default=DEFAULT_OUTPUT, help="报告输出目录")
    ap.add_argument("--pattern", default=None, help="按书名子串筛选，如 '*S3_10*'")
    ap.add_argument("--top", type=int, default=12, help="报告里每类最多列出的样例数")
    args = ap.parse_args()

    root = args.root or args.cache or DEFAULT_ROOT
    if not os.path.isdir(root):
        print(f"[错误] 中文输入根目录不存在或不是目录：{root}", file=sys.stderr)
        return 2
    findings = []          # (book, file, line, category, severity, message, example)
    per_book = OrderedDict()
    category_counts = Counter()
    severity_counts = Counter()
    books_checked = set()
    dedup = set()          # 去重键：(book, fn, ln, category)

    def emit(book, fn, ln, cat, sev, msg, ex):
        key = (book, fn, ln, cat)
        if key in dedup:
            return
        dedup.add(key)
        findings.append((book, fn, ln, cat, sev, msg, ex))
        category_counts[cat] += 1
        severity_counts[sev] += 1
        per_book[book][fn].setdefault(cat, []).append((ln, sev, msg, ex))

    pattern_rx = compile_book_pattern(args.pattern) if args.pattern else None
    middot_by_book: dict[str, int] = {}
    for book in sorted(os.listdir(root)):
        text_dir = os.path.join(root, book, "OEBPS", "Text")
        if not os.path.isdir(text_dir) or not any(fn.endswith(".xhtml") for fn in os.listdir(text_dir)):
            continue
        if pattern_rx and not pattern_rx.search(book):
            continue
        books_checked.add(book)
        per_book[book] = OrderedDict()
        mc = [0]
        for fn, ln, cat, sev, msg, ex in audit_book(text_dir, middot_counter=mc):
            per_book[book].setdefault(fn, OrderedDict())
            emit(book, fn, ln, cat, sev, msg, ex)
        middot_by_book[book] = mc[0]

    if not books_checked:
        print("[错误] 没有匹配的中文书籍/正文文件，未执行翻译规范检查", file=sys.stderr)
        return 2

    # ---- 终端摘要 ----
    print("共检查 %d 本书。命中 %d 条（按类别：%s）。" % (
        len(books_checked), len(findings),
        ", ".join("%s=%d" % (c, n) for c, n in sorted(category_counts.items(), key=lambda x: int(x[0][1:])))))
    for cat in ["P1", "P3", "P4", "P5", "P6", "P7", "P8", "P15"]:
        if category_counts.get(cat):
            print("  类别 %s 命中 %d 条" % (cat, category_counts[cat]))

    # ---- TSV ----
    os.makedirs(args.output, exist_ok=True)
    tsv_path = os.path.join(args.output, "translation-spec-check.tsv")
    with open(tsv_path, "w", encoding="utf-8") as f:
        f.write("book\tfile\tline\tcategory\tseverity\tmessage\texample\n")
        for book, fn, ln, cat, sev, msg, ex in sorted(findings):
            f.write("\t".join([book, fn, str(ln), cat, sev, msg, ex]).replace("\n", " ") + "\n")
    print("TSV 已写入: %s" % tsv_path)

    # ---- JSON ----
    json_path = os.path.join(args.output, "translation-spec-check.json")
    payload = {
        "scope": os.path.join(os.fspath(root), "**", "OEBPS", "Text", "*.xhtml"),
        "books_checked": len(books_checked),
        "total_findings": len(findings),
        "category_counts": dict(category_counts),
        "severity_counts": dict(severity_counts),
        "per_book": {b: {f: v for f, v in p.items() if v} for b, p in per_book.items()},
    }
    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("JSON 已写入: %s" % json_path)

    # ---- MD ----
    md_path = os.path.join(args.output, "translation-spec-check.md")
    lines = []
    lines.append("# 翻译与修嵌规范检查报告（EPUB 正文层）\n")
    lines.append("依据《翻译与修嵌规范.docx》中**落实到 EPUB 最终正文**的条款检查。"
                 "交稿层面的机制（`|基文[注文]` 注音、内联 `（*译注：）`、空行规则、docx 交稿格式、漫画修嵌）"
                 "在 EPUB 成品中已转换为 `<ruby>` / Note 脚注页 / 固定行模板，**不反向检查**。\n")
    lines.append("检查范围：`%s/**/OEBPS/Text/*.xhtml`，共 **%d** 本、命中 **%d** 条。\n" % (
        os.path.relpath(root, REPO_ROOT), len(books_checked), len(findings)))
    lines.append("| 类别 | 含义 | 命中 |")
    lines.append("| --- | --- | --- |")
    cat_desc = {
        "P1": "半角标点（中文语境应为全角）",
        "P2": "半角波浪号~（应为～）",
        "P3": "问叹顺序 ！？（问号应在感叹号左边）",
        "P4": "省略号写成连续句号",
        "P5": "省略号后带句号/点号",
        "P6": "弯引号（应使用直角引号）",
        "P7": "日文点号・（与·不一致）",
        "P8": "正文假名残留（需人工确认）",
        "P9": "单位（公斤/公里；赛事项目名豁免）",
        "P10": "注音 ruby 问题",
        "P11": "语气词/音译（规范示例：切！、啊啦、呀吼、吥吥）",
        "P12": "单个省略号…",
        "P13": "连续 ASCII 空格",
        "P14": "小数应使用阿拉伯数字（非汉字数字+小数点）",
        "P15": "淘汰异形词残留（规范推荐词形，如「想象」不作「想像」、「似的」不作「似地」）",
        "P16": "繁体字残留（Note／Information 与含假名的原文引用行豁免）",
        # P17–P25 只对 Note 页（`*-Note.xhtml`）判定，口径见 docs/translation-spec.md 3.2
        "P17": "译注·中文语境半角括号（纯外文串与颜文字内合法）",
        "P18": "译注·非常用括号字符（【】〈〉［］，需人工判断用途）",
        "P19": "译注·不可见字符（LRM/ZWJ 为排版所需，不报）",
        "P20": "译注·括号不配对",
        "P21": "译注·区间连接符（只报告：改法不唯一）",
        "P22": "译注·语言标签用词（应取规范译名，不取库内多数派）",
        "P23": "译注·语体缺陷与机械套壳病句（第一人称／呼语／口语／冗余指示语／套壳反模式；不拦截自然陈述句）",
        "P24": "译注·冗余谓语词未收敛（原文中／原文注释／均为／原为／俗称 及 即／意为／原指 按语境保留，不报）",
        "P25": "译注·互参用数字注号或顺序指代（重排后会指错）",
        "P26": "日期写法与数字域合规（故事体汉字数字／占位零〇，数字与时间单位无空格）",
        "P27": "形状符合规（注音符号／生僻古字不作中文形状符）",
    }
    for cat in sorted(cat_desc, key=lambda x: int(x[1:])):
        lines.append("| %s | %s | %d |" % (cat, cat_desc[cat], category_counts.get(cat, 0)))
    lines.append("")

    # ・ vs · 分册一致性表
    lines.append("## 日文点号 ・ 与间隔号 · 分册分布\n")
    lines.append("`・`(U+30FB) 是日文点号，`·`(U+00B7) 是中文间隔号。规范提醒勿混淆。"
                 "全书绝大多数书用 `·`，少数书出现 `・`，存在跨书不一致：\n")
    nakaguro = {}
    for book, fn, ln, cat, sev, msg, ex in findings:
        if cat == "P7":
            nakaguro[book] = nakaguro.get(book, 0) + 1
    if nakaguro:
        middot = {book: middot_by_book.get(book, 0) for book in books_checked}
        lines.append("| 书 | ・ 出现 | · 出现 |")
        lines.append("| --- | --- | --- |")
        for b in sorted(set(nakaguro) | set(middot)):
            mark = " ← 与 · 混用/不一致" if (nakaguro.get(b, 0) and middot.get(b, 0)) else (
                " ← 全部用 ・" if nakaguro.get(b, 0) else "")
            lines.append("| %s | %d | %d%s |" % (b, nakaguro.get(b, 0), middot.get(b, 0), mark))
        lines.append("")
    else:
        lines.append("未发现 ・。\n")

    # 按书汇总
    lines.append("## 按书命中汇总\n")
    lines.append("| 书 | 命中 | 各类别计数 |")
    lines.append("| --- | --- | --- |")
    book_totals = Counter()
    book_cats = {}
    for book, fn, ln, cat, sev, msg, ex in findings:
        book_totals[book] += 1
        book_cats.setdefault(book, Counter())[cat] += 1
    for b in sorted(book_totals, key=lambda x: -book_totals[x]):
        cstr = ", ".join("%s:%d" % (c, n) for c, n in sorted(book_cats[b].items()))
        lines.append("| %s | %d | %s |" % (b, book_totals[b], cstr))
    lines.append("")

    # 每类样例
    lines.append("## 各类别样例（Top %d）\n" % args.top)
    by_cat = OrderedDict()
    for item in findings:
        by_cat.setdefault(item[3], []).append(item)
    for cat in sorted(by_cat):
        items = by_cat[cat]
        sev = items[0][4]
        sev_label = {"error": "错误", "warning": "警告", "info": "提示"}.get(sev, sev)
        lines.append("### %s %s（%d 条，%s）\n" % (cat, cat_desc.get(cat, cat), len(items), sev_label))
        for book, fn, ln, c, s, msg, ex in items[:args.top]:
            lines.append("- `%s` `%s:%s`：%s`%s`" % (book, fn, ln, msg, ex))
        lines.append("")

    lines.append("---\n")
    lines.append("生成命令：`python tools/check_translation_spec.py`。只读检查，未修改输入书籍。\n")
    with open(md_path, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    print("MD 已写入: %s" % md_path)

    return 0


def main():
    try:
        return _run()
    except (OSError, UnicodeError) as exc:
        print(f"[错误] 翻译规范检查未完成：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
