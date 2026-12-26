<!doctype html>
<html lang="ar" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>خدمة الفرص الطلابية</title>
<script src="https://telegram.org/js/telegram-web-app.js"></script>
<style>
  :root{
    --bg:var(--tg-theme-bg-color,#eef4f1);
    --card:var(--tg-theme-section-bg-color,#ffffff);
    --text:var(--tg-theme-text-color,#122019);
    --hint:var(--tg-theme-hint-color,#68786f);
    --line:var(--tg-theme-section-separator-color,#e2eae5);
    --green:#10b981;--deep:#047857;--teal:#0d9488;--amber:#f59e0b;--red:#ef4444;
    --radius:20px;--shadow:0 8px 24px rgba(4,60,40,.08);
  }
  *{box-sizing:border-box;-webkit-tap-highlight-color:transparent}
  body{margin:0;padding:14px 14px 96px;background:
    radial-gradient(420px 220px at 85% -60px,rgba(16,185,129,.20),transparent 70%),
    radial-gradient(360px 200px at 0% 30%,rgba(13,148,136,.10),transparent 70%),var(--bg);
    color:var(--text);font-family:system-ui,-apple-system,"Segoe UI",Tahoma,Arial,sans-serif}
  @keyframes rise{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:none}}
  @keyframes pulse{0%{box-shadow:0 0 0 0 rgba(255,255,255,.55)}70%{box-shadow:0 0 0 9px rgba(255,255,255,0)}100%{box-shadow:0 0 0 0 rgba(255,255,255,0)}}
  @keyframes sheen{from{transform:translateX(120%) skewX(-18deg)}to{transform:translateX(-220%) skewX(-18deg)}}
  @media (prefers-reduced-motion:reduce){*{animation:none!important;transition:none!important}}
  .hero{position:relative;overflow:hidden;border-radius:24px;padding:20px 18px;color:#fff;
    background:linear-gradient(135deg,#065f46,var(--deep) 45%,var(--teal));
    box-shadow:0 14px 30px rgba(4,120,87,.30);animation:rise .45s ease both}
  .hero::after{content:"";position:absolute;top:0;bottom:0;width:34%;
    background:linear-gradient(90deg,transparent,rgba(255,255,255,.16),transparent);
    animation:sheen 3.6s ease-in-out 1.2s 2}
  .hero h1{margin:0;font-size:21px;display:flex;align-items:center;gap:9px}
  .dot{width:11px;height:11px;border-radius:50%;background:#4ade80;flex:none;animation:pulse 2s infinite}
  .dot.off{background:#fca5a5;animation:none}
  .hero p{margin:7px 0 0;opacity:.93;font-size:13.5px;line-height:1.75}
  .badges{display:flex;gap:7px;flex-wrap:wrap;margin-top:13px}
  .badge{background:rgba(255,255,255,.17);border:1px solid rgba(255,255,255,.25);
    padding:4px 11px;border-radius:99px;font-size:12px;font-weight:700;backdrop-filter:blur(4px)}
  .card{background:var(--card);border:1px solid var(--line);border-radius:var(--radius);
    padding:16px;margin-top:13px;box-shadow:var(--shadow);animation:rise .45s ease both}
  .card:nth-child(2){animation-delay:.05s}.card:nth-child(3){animation-delay:.1s}
  .card h2{margin:0 0 11px;font-size:15.5px;display:flex;justify-content:space-between;align-items:center}
  .muted{color:var(--hint);font-size:13px;line-height:1.75}
  .bar{height:10px;border-radius:99px;background:var(--line);overflow:hidden;margin:11px 0 7px}
  .bar>i{display:block;height:100%;width:0;border-radius:99px;
    background:linear-gradient(90deg,var(--teal),var(--green));transition:width .8s cubic-bezier(.2,.8,.2,1)}
  .chips{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;margin-top:13px}
  .chip{background:var(--card);border:1px solid var(--line);border-radius:17px;padding:12px 6px;
    text-align:center;box-shadow:var(--shadow);animation:rise .45s ease both}
  .chip b{display:block;font-size:19px;color:var(--deep)}
  .chip span{font-size:11.5px;color:var(--hint)}
  .row{display:flex;justify-content:space-between;align-items:center;gap:12px;padding:10px 0;border-top:1px solid var(--line)}
  .row:first-of-type{border-top:0}
  .pill{display:inline-block;padding:3px 11px;border-radius:99px;font-size:12px;font-weight:800;
    background:rgba(16,185,129,.14);color:var(--deep)}
  .pill.warn{background:rgba(245,158,11,.17);color:#92400e}
  .pill.bad{background:rgba(239,68,68,.14);color:#991b1b}
  .opp{padding:11px 0;border-top:1px solid var(--line)}
  .opp:first-of-type{border-top:0}
  .opp b{font-size:14px}.opp p{margin:5px 0 0;color:var(--hint);font-size:13px;line-height:1.75}
  .score{float:left;font-weight:900;color:var(--deep);background:rgba(16,185,129,.13);
    border-radius:99px;padding:2px 9px;font-size:12px}
  .slots{display:grid;grid-template-columns:repeat(5,1fr);gap:8px;margin:4px 0 6px}
  .slot{border:1.5px dashed var(--line);border-radius:15px;padding:10px 2px;text-align:center;
    font-size:11px;color:var(--hint);transition:.25s}
  .slot b{display:block;font-size:16px;margin-bottom:3px}
  .slot.on{border-style:solid;border-color:rgba(16,185,129,.5);background:rgba(16,185,129,.09);color:var(--deep);font-weight:700}
  .slot.off{border-style:solid;border-color:rgba(245,158,11,.55);background:rgba(245,158,11,.09);color:#92400e;font-weight:700}
  .seg{display:grid;grid-template-columns:repeat(3,1fr);gap:5px;background:var(--line);
    padding:5px;border-radius:15px}
  .seg button{border:0;background:transparent;padding:10px 2px;border-radius:11px;
    font-size:12.5px;font-weight:700;color:var(--hint);cursor:pointer;transition:.22s}
  .seg button.sel{background:var(--card);color:var(--deep);box-shadow:0 3px 10px rgba(0,0,0,.12)}
  .grid{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:13px}
  .act{border:1px solid var(--line);border-radius:17px;padding:15px 10px;font-size:14.5px;font-weight:800;
    background:var(--card);color:var(--text);cursor:pointer;box-shadow:var(--shadow);transition:transform .15s}
  .act.primary{background:linear-gradient(135deg,var(--deep),var(--green));border-color:transparent;color:#fff}
  .act:active,.seg button:active{transform:scale(.965)}
  .switch{display:flex;justify-content:space-between;align-items:center;padding:12px 0;border-top:1px solid var(--line)}
  .switch:first-of-type{border-top:0}
  .track{width:52px;height:30px;border-radius:99px;background:var(--line);position:relative;flex:none;cursor:pointer;transition:.25s}
  .track::after{content:"";position:absolute;top:3px;inset-inline-start:3px;width:24px;height:24px;
    border-radius:50%;background:#fff;transition:.25s;box-shadow:0 1px 4px rgba(0,0,0,.25)}
  .track.on{background:var(--green)}.track.on::after{transform:translateX(-22px)}
  .learn{display:grid;grid-template-columns:repeat(3,1fr);gap:9px;text-align:center}
  .learn div{background:rgba(13,148,136,.08);border-radius:15px;padding:11px 4px}
  .learn b{display:block;font-size:18px;color:var(--deep)}.learn span{font-size:11.5px;color:var(--hint)}
  nav{position:fixed;inset-inline:10px;bottom:calc(10px + env(safe-area-inset-bottom));display:flex;gap:4px;
    padding:7px;border-radius:21px;background:color-mix(in srgb,var(--card) 88%,transparent);
    border:1px solid var(--line);box-shadow:0 12px 30px rgba(0,0,0,.16);backdrop-filter:blur(14px)}
  nav button{flex:1;border:0;background:transparent;padding:8px 2px;border-radius:15px;
    font-size:11.5px;font-weight:700;color:var(--hint);cursor:pointer;transition:.22s}
  nav button i{display:block;font-style:normal;font-size:18px;margin-bottom:2px}
  nav button.active{color:var(--deep);background:rgba(16,185,129,.15)}
  section{display:none}section.active{display:block;animation:rise .35s ease both}
  .empty{text-align:center;padding:20px 8px;color:var(--hint);line-height:1.85}
  .ver{text-align:center;color:var(--hint);font-size:11px;margin-top:16px}
  .banner{display:none;background:rgba(245,158,11,.16);border:1px solid rgba(245,158,11,.5);
    color:#92400e;border-radius:15px;padding:11px 13px;margin-top:13px;font-size:13px;line-height:1.75}
  .savebar{position:fixed;inset-inline:14px;bottom:calc(86px + env(safe-area-inset-bottom));
    display:none;z-index:5}
  .savebar button{width:100%;border:0;border-radius:17px;padding:15px;font-size:15.5px;
    font-weight:900;color:#fff;cursor:pointer;background:linear-gradient(135deg,var(--deep),var(--green));
    box-shadow:0 12px 28px rgba(4,120,87,.4)}
  .toast{position:fixed;inset-inline:14px;bottom:calc(150px + env(safe-area-inset-bottom));
    display:none;z-index:6;background:#122019;color:#fff;border-radius:14px;padding:11px 14px;
    font-size:13.5px;text-align:center;box-shadow:0 10px 26px rgba(0,0,0,.3)}
  .phr{display:flex;justify-content:space-between;align-items:center;gap:10px;
    padding:9px 0;border-top:1px solid var(--line);font-size:13.5px}
  .phr:first-of-type{border-top:0}
  .del{border:0;background:rgba(239,68,68,.13);color:#991b1b;border-radius:10px;
    padding:6px 11px;font-weight:800;cursor:pointer;flex:none}
  .addrow{display:flex;gap:8px;margin-top:11px}
  .addrow input{flex:1;min-width:0;border:1.5px solid var(--line);border-radius:13px;
    padding:11px 12px;font-size:14px;background:var(--card);color:var(--text)}
  .addrow button{border:0;border-radius:13px;padding:11px 17px;font-weight:900;color:#fff;
    background:var(--deep);cursor:pointer}
  .stepper{display:flex;align-items:center;gap:10px}
  .stepper button{width:36px;height:36px;border-radius:12px;border:1px solid var(--line);
    background:var(--card);color:var(--deep);font-size:18px;font-weight:900;cursor:pointer}
  .unlink{border:0;background:rgba(239,68,68,.13);color:#991b1b;border-radius:10px;
    padding:6px 11px;font-weight:800;cursor:pointer}
  .ichips{display:flex;flex-wrap:wrap;gap:8px;margin-top:10px}
  .ichip{border:1.5px solid var(--line);background:var(--card);color:var(--text);
    border-radius:99px;padding:8px 13px;font-size:13px;font-weight:800;cursor:pointer}
  .ichip.sel{background:linear-gradient(135deg,var(--deep),var(--green));
    color:#fff;border-color:transparent}
  .funnel{display:flex;align-items:center;gap:6px;margin-top:10px;text-align:center}
  .funnel div{flex:1;background:rgba(16,185,129,.1);border-radius:14px;padding:10px 4px}
  .funnel b{display:block;font-size:19px;color:var(--deep)}
  .funnel span{font-size:11.5px;color:var(--hint)}
  .funnel i{color:var(--hint);font-style:normal}
  .trend{display:flex;align-items:flex-end;gap:6px;height:74px;margin-top:12px}
  .trend div{flex:1;display:flex;flex-direction:column;align-items:center;gap:4px}
  .trend i{display:block;width:100%;border-radius:7px 7px 3px 3px;min-height:4px;
    background:linear-gradient(180deg,var(--green),var(--deep))}
  .trend span{font-size:10px;color:var(--hint)}
</style>
</head>
<body>
  <div class="hero">
    <h1><span id="liveDot" class="dot"></span><span id="heroTitle">خدمتك تعمل الآن</span></h1>
    <p>نراقب الفرص المناسبة لك ونرسلها فور ظهورها.</p>
    <div class="badges"><span class="badge" id="roleBadge">مشترك</span>
      <span class="badge" id="modeBadge">🔔 كل الفرص</span>
      <span class="badge" id="accBadge">الحسابات 0/5</span></div>
  </div>

  <div class="banner" id="launchBanner">للتعديل والحفظ من داخل الصفحة، افتحها من زر
    «📱 التطبيق» أسفل محادثة البوت.</div>

  <section id="tab-home" class="active">
    <div class="chips">
      <div class="chip"><b id="alertsToday">—</b><span>تنبيهات اليوم</span></div>
      <div class="chip"><b id="daysChip">—</b><span>يوم متبقٍ</span></div>
      <div class="chip"><b id="accChip">—</b><span>حسابات مربوطة</span></div>
    </div>
    <div class="card">
      <h2>الاشتراك <span id="subPill" class="pill warn">—</span></h2>
      <div id="subState" class="muted">افتح التطبيق من زر البوت لعرض بياناتك.</div>
      <div class="bar"><i id="subBar"></i></div>
      <div class="row"><span>الحساب</span><b id="linkState">—</b></div>
      <div class="row"><span>جمل الطلب الخاصة</span><b id="phrasesCount">—</b></div>
    </div>
    <div class="card">
      <h2>🚀 مسار فرصك <span id="convPill" class="pill">—</span></h2>
      <div class="funnel">
        <div><b id="funAlerts">—</b><span>تنبيه</span></div><i>←</i>
        <div><b id="funContact">—</b><span>تواصل</span></div><i>←</i>
        <div><b id="funDeals">—</b><span>اتفاق</span></div>
      </div>
      <p class="muted" id="funHint">من بطاقة الفرصة اضغط «تم التواصل» ثم «تم الاتفاق» لتتابع نتائجك.</p>
      <div id="trendBox" hidden="">
        <div class="trend" id="trend"></div>
        <p class="muted" id="trendHint"></p>
      </div>
    </div>
    <div class="card">
      <h2>🎯 آخر الفرص</h2>
      <div id="recent"><div class="empty">لا فرص معروضة بعد.<br>أول فرصة مناسبة ستصلك في المحادثة فورًا.</div></div>
    </div>
    <div class="grid">
      <button class="act primary" id="goRecent">🎯 آخر الفرص</button>
      <button class="act" id="goPhrases">✍️ جملي</button>
    </div>
    <div class="grid" id="reqRow" hidden="">
      <button class="act primary" data-action="reqact">طلب تفعيل الاشتراك</button>
    </div>
  </section>

  <section id="tab-account">
    <div class="card">
      <h2>👤 حساباتي <span id="accPill" class="pill warn">0/5</span></h2>
      <div class="slots" id="slots"></div>
      <div id="accList"></div>
      <p class="muted">تقدر تربط حتى 5 أرقام، وكل حساب يراقب مجموعاته لتنبيهاتك أنت فقط. الأرقام تظهر مخفية جزئيًا.</p>
    </div>
    <div class="card">
      <div class="row"><span>حالة الربط</span><span id="accLink" class="pill warn">غير معروف</span></div>
      <div class="row"><span>الاشتراك</span><b id="accSub">—</b></div>
      <div class="row"><span>المتبقي</span><b id="accDays">—</b></div>
    </div>
    <div class="grid">
      <button class="act primary" data-action="link">🔗 ربط رقم جديد</button>
      <button class="act" data-action="account">حالة الحسابات في البوت</button>
    </div>
    <p class="muted">الفصل من هنا مباشرة، والربط يبدأ من هنا ويكتمل برقمك ورمزك داخل محادثة البوت حفاظًا على حسابك.</p>
  </section>

  <section id="tab-settings">
    <div class="card">
      <h2>🔔 وضع التنبيه</h2>
      <div class="seg" id="modeSeg">
        <button data-mode="all">كل الفرص</button>
        <button data-mode="strong">القوية فقط</button>
        <button data-mode="urgent">العاجلة فقط</button>
      </div>
      <p class="muted">اختر الوضع ثم اضغط «حفظ التعديلات» أسفل الصفحة، ويُطبق على حسابك وحساباتك الخمسة فقط.</p>
    </div>
    <div class="card">
      <h2>⚙️ الإعدادات</h2>
      <div class="switch"><span>🔕 كتم التنبيهات ساعة</span>
        <span id="muteTrack" class="track" role="switch" aria-checked="false"></span></div>
    </div>
    <div class="card">
      <h2>🎯 اهتمامات الخدمة</h2>
      <div class="ichips" id="interestChips"></div>
      <p class="muted">اختر ما يهمك فقط فلا تصلك غيره. بلا اختيار = كل الخدمات. جملك الخاصة تمر دائمًا.</p>
    </div>
    <div class="card">
      <h2>🌙 ساعات الهدوء <span id="heldPill" class="pill" hidden=""></span></h2>
      <div class="switch"><span>حفظ غير العاجل لوقت لاحق</span>
        <span id="quietTrack" class="track" role="switch" aria-checked="false"></span></div>
      <div class="switch"><span>من الساعة</span>
        <span class="stepper"><button id="qStartMinus">−</button>
        <b id="qStart">1:00</b><button id="qStartPlus">＋</button></span></div>
      <div class="switch"><span>إلى الساعة</span>
        <span class="stepper"><button id="qEndMinus">−</button>
        <b id="qEnd">7:00</b><button id="qEndPlus">＋</button></span></div>
      <p class="muted">العاجل جدًا وطلبات اليوم تصلك فورًا حتى في الهدوء، والباقي يصلك عند انتهاء النافذة.</p>
    </div>
    <div class="card" id="phrasesCard">
      <h2>✍️ جمل الطلب الخاصة <span id="phrPill" class="pill">0</span></h2>
      <div id="phrList"></div>
      <div class="addrow">
        <input id="phrInput" type="text" maxlength="200"
          placeholder="جملة طلب كاملة، مثال: ابغى أحد يسوي لي بحث تخرج">
        <button id="phrAdd">إضافة</button>
      </div>
      <p class="muted">ننبّهك عند مشابهتها في مجموعاتك. الإضافة والحذف يُحفظان بزر «حفظ التعديلات».</p>
    </div>
    <p class="muted">كل تعديل هنا يُحفظ في البوت على حسابك فقط بعد التحقق منه، ويصلك تأكيد في المحادثة.</p>
  </section>

  <section id="tab-admin">
    <div class="card">
      <h2>🛠 الإدارة <span id="adminPill" class="pill">—</span></h2>
      <div class="row"><span>الحسابات المتصلة</span><b id="adminConn">—</b></div>
      <div class="row"><span>المراقبة</span><b id="adminPaused">—</b></div>
      <div class="row"><span>المالك الرسمي</span><b id="adminOwner">—</b></div>
    </div>
    <div class="card">
      <h2>🧠 التعلم من اقتراحاتك</h2>
      <div class="learn">
        <div><b id="learnOk">—</b><span>تقييم مناسب</span></div>
        <div><b id="learnNo">—</b><span>ليس طلبًا</span></div>
        <div><b id="learnCand">—</b><span>اقتراح للمراجعة</span></div>
      </div>
      <p class="muted">ما ثبت من تقييماتك يُطبق بعد اختباره، والاقتراحات الجديدة تبقى للمراجعة ولا تُطبق تلقائيًا حتى لا تفسد الدقة.</p>
      <div class="grid">
        <button class="act primary" data-action="review">مراجعة التعلم</button>
        <button class="act" data-action="health">📡 صحة النظام</button>
      </div>
    </div>
    <div class="card">
      <h2>📡 صحة التشغيل <span id="healthPill" class="pill">—</span></h2>
      <div class="row"><span>دقة التقييمات</span><b id="healthPrec">—</b></div>
      <div class="row"><span>متوسط التصنيف</span><b id="healthMs">—</b></div>
      <div class="row"><span>صندوق الصادر / عالق</span><b id="healthOut">—</b></div>
      <div class="row"><span>محفوظ للهدوء</span><b id="healthHeld">—</b></div>
      <div class="row"><span>ذروة الطلبات</span><b id="healthPeak">—</b></div>
      <p class="muted" id="topSvc"></p>
      <div id="auditList"></div>
    </div>
    <div class="card">
      <h2>⚙️ إعدادات الإدارة</h2>
      <div class="switch"><span>📡 المراقبة تعمل</span>
        <span id="pauseTrack" class="track" role="switch" aria-checked="true"></span></div>
      <div class="switch"><span>حد الإرسال</span>
        <span class="stepper"><button id="minMinus">−</button>
        <b id="minScore">—</b><button id="minPlus">＋</button></span></div>
      <div class="switch"><span>🟡 تنبيهات الفرص المحتملة</span>
        <span id="probTrack" class="track" role="switch" aria-checked="false"></span></div>
      <div class="switch"><span>♻️ منع التكرار</span>
        <button class="act" id="dedupBtn" style="padding:8px 16px;box-shadow:none">—</button></div>
      <div class="switch"><span>📋 التقرير اليومي</span>
        <span id="repTrack" class="track" role="switch" aria-checked="false"></span></div>
      <p class="muted" id="clientsSummary"></p>
    </div>
    <div class="grid">
      <button class="act" data-action="clients">المشتركون</button>
      <button class="act" data-action="report">التقارير</button>
      <button class="act" data-action="testmsg">🧪 اختبار رسالة</button>
      <button class="act" data-action="categories">🏷 التصنيفات</button>
    </div>
  </section>

  <p class="ver">النسخة الثامنة · مسار فرص واهتمامات وساعات هدوء</p>
  <div class="toast" id="toast"></div>
  <div class="savebar" id="saveBar"><button id="saveBtn">💾 حفظ التعديلات</button></div>

  <nav id="nav">
    <button data-tab="home" class="active"><i>🏠</i>الرئيسية</button>
    <button data-tab="account"><i>👤</i>حساباتي</button>
    <button data-tab="settings"><i>⚙️</i>الإعدادات</button>
    <button data-tab="admin" id="adminTab" hidden=""><i>🛠</i>الإدارة</button>
  </nav>

<script>
(function(){
  var tg = window.Telegram && window.Telegram.WebApp;
  if (tg) { tg.ready(); tg.expand();
    if (tg.setHeaderColor) try{ tg.setHeaderColor("#047857"); }catch(e){} }
  function data(){
    try{
      var d = new URLSearchParams(location.search).get("d");
      if(!d) return {};
      d = d.replace(/-/g,"+").replace(/_/g,"/");
      while(d.length % 4) d += "=";
      return JSON.parse(decodeURIComponent(escape(atob(d))));
    }catch(e){ return {}; }
  }
  var s = data(), $ = function(id){ return document.getElementById(id); };
  var active = !!s.active, days = +s.days || 0;
  var accList = Array.isArray(s.accounts_list) ? s.accounts_list : [];
  var accCount = s.accounts != null ? +s.accounts : accList.length;
  var accMax = +s.accounts_max || 5;
  var modes = {all:"🔔 كل الفرص", strong:"💪 القوية فقط", urgent:"🔴 العاجلة فقط"};
  var mode = modes[s.alert_mode] ? s.alert_mode : "all";
  var roles = {owner:"👑 المالك الرسمي", deputy:"🛡 نائب المالك", client:"مشترك"};
  var isAdmin = s.role === "owner" || s.role === "deputy";

  if (s.paused){ $("heroTitle").textContent = "المراقبة متوقفة"; $("liveDot").className = "dot off"; }
  else if (!active && s.known) $("heroTitle").textContent = "أهلًا بك 👋";
  $("roleBadge").textContent = roles[s.role] || "مشترك";
  $("modeBadge").textContent = modes[mode];
  $("accBadge").textContent = "الحسابات " + accCount + "/" + accMax;
  $("subState").textContent = s.known
    ? (active ? "اشتراكك مفعّل والمراقبة تعمل لحسابك." : "اشتراكك غير مفعّل بعد.")
    : "افتح التطبيق من زر البوت لعرض بياناتك.";
  $("subPill").textContent = s.known ? (active ? "مفعّل" : "غير مفعّل") : "—";
  $("subPill").className = "pill" + (active ? "" : " warn");
  requestAnimationFrame(function(){ $("subBar").style.width =
    Math.max(0, Math.min(100, days/30*100)) + "%"; });
  $("linkState").textContent = s.known ? (s.linked ? "مربوط 🟢" : "غير مربوط 🟡") : "—";
  $("alertsToday").textContent = s.known ? (+s.alerts || 0) : "—";
  $("daysChip").textContent = s.known ? days : "—";
  $("accChip").textContent = s.known ? accCount : "—";
  $("phrasesCount").textContent = s.known ? (+s.phrases || 0) : "—";

  // خانات الحسابات الخمسة
  var bySlot = {};
  accList.forEach(function(a){ bySlot[+a[0]] = a; });
  var slots = $("slots"), list = $("accList");
  for (var i = 1; i <= accMax; i++){
    var a = bySlot[i], div = document.createElement("div");
    div.className = "slot" + (a ? (a[2] ? " on" : " off") : "");
    var b = document.createElement("b"); b.textContent = a ? (a[2] ? "🟢" : "🟡") : "＋";
    div.append(b, document.createTextNode("حساب " + i));
    slots.appendChild(div);
    if (a){
      var row = document.createElement("div"); row.className = "row";
      var name = document.createElement("span"); name.textContent = a[1] || "حساب مربوط";
      var st = document.createElement("span");
      st.className = "pill" + (a[2] ? "" : " warn");
      st.textContent = a[2] ? "متصل" : "غير متصل";
      var un = document.createElement("button"); un.className = "unlink";
      un.textContent = "فصل";
      (function(slot){
        un.addEventListener("click", function(){
          var ask = "فصل الحساب " + slot + "؟ ستتوقف مراقبة هذا الرقم فقط.";
          if (tg && tg.showConfirm) tg.showConfirm(ask, function(ok){
            if (ok) act("unlink", {slot: slot}); });
          else if (window.confirm(ask)) act("unlink", {slot: slot});
        });
      })(+a[0]);
      var right = document.createElement("span");
      right.style.display = "flex"; right.style.gap = "7px"; right.style.alignItems = "center";
      right.append(st, un);
      row.append(name, right); list.appendChild(row);
    }
  }
  $("accPill").textContent = accCount + "/" + accMax;
  $("accPill").className = "pill" + (accCount ? "" : " warn");
  var acc = $("accLink");
  acc.textContent = s.linked ? "مربوط" : "غير مربوط";
  acc.className = "pill " + (s.linked ? "" : "warn");
  $("accSub").textContent = active ? "مفعّل" : "غير مفعّل";
  $("accDays").textContent = active ? days + " يومًا" : "—";

  // حالة التعديل المحلية: تُحفظ دفعة واحدة بزر الحفظ
  var changes = {}, dirty = false;
  var canSend = !!(tg && typeof tg.sendData === "function" &&
                   !(tg.initDataUnsafe && tg.initDataUnsafe.query_id));
  if (!canSend) $("launchBanner").style.display = "block";
  function toast(msg){
    var t = $("toast"); t.textContent = msg; t.style.display = "block";
    clearTimeout(t._h); t._h = setTimeout(function(){ t.style.display = "none"; }, 2600);
  }
  function markDirty(){
    dirty = true; $("saveBar").style.display = "block";
    if (tg && tg.HapticFeedback) tg.HapticFeedback.selectionChanged();
  }
  function setTrack(el, on){
    el.className = "track" + (on ? " on" : "");
    el.setAttribute("aria-checked", on ? "true" : "false");
  }
  document.querySelectorAll("#modeSeg button").forEach(function(btn){
    if (btn.dataset.mode === mode) btn.classList.add("sel");
    btn.addEventListener("click", function(){
      document.querySelectorAll("#modeSeg button").forEach(function(x){x.classList.remove("sel")});
      btn.classList.add("sel"); mode = btn.dataset.mode;
      $("modeBadge").textContent = modes[mode];
      changes.alert_mode = mode; markDirty(); toast("وضع التنبيه: " + modes[mode]);
    });
  });
  var muted = !!s.muted, mute = $("muteTrack");
  setTrack(mute, muted);
  mute.addEventListener("click", function(){
    muted = !muted; setTrack(mute, muted);
    changes.muted = muted; markDirty();
    toast(muted ? "سيُكتم التنبيه ساعة عند الحفظ" : "سيُلغى الكتم عند الحفظ");
  });

  // جمل الطلب: إضافة/حذف من داخل الصفحة
  var phrases = Array.isArray(s.phrases_list) ? s.phrases_list.slice() : [];
  var phrasesTotal = (+s.phrases_total || +s.phrases || phrases.length);
  var addPhrases = [], delPhrases = [];
  function renderPhrases(){
    var box = $("phrList"); box.textContent = "";
    if (!phrases.length){
      var e = document.createElement("div"); e.className = "empty";
      e.textContent = "لا جمل بعد. أضف جملة طلب كاملة وسننبّهك عند مشابهتها.";
      box.appendChild(e);
    }
    phrases.forEach(function(ph, idx){
      var row = document.createElement("div"); row.className = "phr";
      var t = document.createElement("span"); t.textContent = ph;
      var del = document.createElement("button"); del.className = "del";
      del.textContent = "حذف";
      del.addEventListener("click", function(){
        phrases.splice(idx, 1);
        var ai = addPhrases.indexOf(ph);
        if (ai >= 0) addPhrases.splice(ai, 1); else delPhrases.push(ph);
        changes.add_phrases = addPhrases; changes.del_phrases = delPhrases;
        renderPhrases(); markDirty(); toast("ستُحذف الجملة عند الحفظ");
      });
      row.append(t, del); box.appendChild(row);
    });
    var totalNow = Math.max(0, phrasesTotal + addPhrases.length - delPhrases.length);
    if (phrasesTotal > 30){
      var note = document.createElement("div"); note.className = "empty";
      note.textContent = "يعرض أول 30 من " + totalNow + " جملة، والبنك كامل يعمل في المراقبة.";
      box.appendChild(note);
    }
    $("phrPill").textContent = totalNow;
    $("phrasesCount").textContent = totalNow;
  }
  renderPhrases();
  function addPhrase(){
    var v = $("phrInput").value.trim();
    if (v.split(/\s+/).filter(Boolean).length < 3){
      toast("اكتب جملة كاملة من 3 كلمات على الأقل"); return;
    }
    if (phrases.indexOf(v) >= 0){ toast("الجملة موجودة من قبل"); return; }
    phrases.push(v); addPhrases.push(v);
    changes.add_phrases = addPhrases; changes.del_phrases = delPhrases;
    $("phrInput").value = ""; renderPhrases(); markDirty();
    toast("ستُضاف الجملة عند الحفظ");
  }
  $("phrAdd").addEventListener("click", addPhrase);
  $("phrInput").addEventListener("keydown", function(e){ if (e.key === "Enter") addPhrase(); });

  if (!active && !isAdmin && s.known) $("reqRow").hidden = false;
  function goTab(name){
    document.querySelectorAll("nav button").forEach(function(x){
      x.classList.toggle("active", x.dataset.tab === name); });
    document.querySelectorAll("section").forEach(function(x){
      x.classList.toggle("active", x.id === "tab-" + name); });
    window.scrollTo({top:0,behavior:"smooth"});
  }
  $("goRecent").addEventListener("click", function(){ goTab("home"); });
  $("goPhrases").addEventListener("click", function(){
    goTab("settings");
    setTimeout(function(){ $("phrasesCard").scrollIntoView({behavior:"smooth"}); }, 60);
  });

  if (Array.isArray(s.recent) && s.recent.length){
    var box = $("recent"); box.textContent = "";
    s.recent.slice(0,5).forEach(function(r){
      var div=document.createElement("div"); div.className="opp";
      var b=document.createElement("b"); b.textContent=r[0]||"فرصة";
      var sc=document.createElement("span"); sc.className="score"; sc.textContent=(r[1]||0)+"/100";
      var p=document.createElement("p"); p.textContent=r[2]||"";
      div.append(sc,b,p); box.appendChild(div);
    });
  }

  if (isAdmin){
    $("adminTab").hidden = false;
    $("adminPill").textContent = roles[s.role];
    $("adminConn").textContent = (s.connected != null ? s.connected : "—") + "/" + (s.total != null ? s.total : "—");
    $("adminPaused").textContent = s.paused ? "متوقفة 🔴" : "تعمل 🟢";
    $("adminOwner").textContent = s.owner_pending ? "بانتظار التفعيل من رقمه" : "مفعّل";
    var L = s.learning || {};
    $("learnOk").textContent = L.ok != null ? L.ok : "—";
    $("learnNo").textContent = L.no != null ? L.no : "—";
    $("learnCand").textContent = L.candidates != null ? L.candidates : "—";
    var cs = s.clients_summary || {};
    $("clientsSummary").textContent = "المشتركون: " + (cs.active || 0) +
      " مفعّل من " + (cs.total || 0) + ". التفعيل والرفض من زر «المشتركون».";
    var adm = s.admin_settings || {};
    var pausedNow = !!s.paused;
    setTrack($("pauseTrack"), !pausedNow);
    $("pauseTrack").addEventListener("click", function(){
      pausedNow = !pausedNow; setTrack($("pauseTrack"), !pausedNow);
      changes.paused = pausedNow; markDirty();
      toast(pausedNow ? "ستتوقف المراقبة عند الحفظ" : "ستعمل المراقبة عند الحفظ");
    });
    var minScore = +adm.min_score || 60;
    function showMin(){ $("minScore").textContent = minScore + "/100"; }
    showMin();
    function bumpMin(d){
      minScore = Math.max(30, Math.min(95, minScore + d)); showMin();
      changes.admin_settings = changes.admin_settings || {};
      changes.admin_settings.min_score = minScore; markDirty();
    }
    $("minMinus").addEventListener("click", function(){ bumpMin(-5); });
    $("minPlus").addEventListener("click", function(){ bumpMin(5); });
    var prob = !!adm.probable_alerts, daily = !!adm.daily_report;
    setTrack($("probTrack"), prob); setTrack($("repTrack"), daily);
    $("probTrack").addEventListener("click", function(){
      prob = !prob; setTrack($("probTrack"), prob);
      changes.admin_settings = changes.admin_settings || {};
      changes.admin_settings.probable_alerts = prob; markDirty();
    });
    $("repTrack").addEventListener("click", function(){
      daily = !daily; setTrack($("repTrack"), daily);
      changes.admin_settings = changes.admin_settings || {};
      changes.admin_settings.daily_report = daily; markDirty();
    });
    var dedup = +adm.dedup_hours || 48;
    function showDedup(){ $("dedupBtn").textContent = dedup + " ساعة"; }
    showDedup();
    $("dedupBtn").addEventListener("click", function(){
      dedup = dedup === 24 ? 48 : dedup === 48 ? 72 : 24; showDedup();
      changes.admin_settings = changes.admin_settings || {};
      changes.admin_settings.dedup_hours = dedup; markDirty();
    });
  }

  // مسار الفرص والاتجاه (v8)
  var fun = s.funnel || {};
  $("funAlerts").textContent = fun.alerts != null ? fun.alerts : "—";
  $("funContact").textContent = fun.contacted != null ? fun.contacted : "—";
  $("funDeals").textContent = fun.deals != null ? fun.deals : "—";
  $("convPill").textContent = isAdmin
    ? "اتفاق " + (fun.conv || 0) + "٪ آخر 7 أيام" : "نتائجك";
  if (Array.isArray(s.trend) && s.trend.length){
    $("trendBox").hidden = false;
    var maxT = Math.max.apply(null, s.trend.map(function(x){ return +x[1] || 0; }).concat([1]));
    s.trend.forEach(function(x){
      var d = document.createElement("div");
      var bar = document.createElement("i");
      bar.style.height = Math.max(4, (+x[1] || 0) / maxT * 52) + "px";
      var lab = document.createElement("span"); lab.textContent = x[0];
      var val = document.createElement("span"); val.textContent = x[1];
      d.append(val, bar, lab); $("trend").appendChild(d);
    });
    $("trendHint").textContent = "تنبيهات آخر 7 أيام" +
      (s.peak_hour ? " · ذروة الطلبات حول " + s.peak_hour : "");
  }
  // اهتمامات الخدمة (v8)
  var interests = Array.isArray(s.interests) ? s.interests.slice() : [];
  (s.interest_groups || []).forEach(function(g){
    var b = document.createElement("button");
    b.className = "ichip" + (interests.indexOf(g) >= 0 ? " sel" : "");
    b.textContent = g;
    b.addEventListener("click", function(){
      var i = interests.indexOf(g);
      if (i >= 0) interests.splice(i, 1); else interests.push(g);
      b.classList.toggle("sel", i < 0);
      changes.interests = interests.slice(); markDirty();
      toast(interests.length ? "اهتماماتك: " + interests.join("، ")
                             : "كل الخدمات");
    });
    $("interestChips").appendChild(b);
  });
  // ساعات الهدوء (v8)
  var quiet = s.quiet || {on:false, start:1, end:7};
  function showQuiet(){
    setTrack($("quietTrack"), !!quiet.on);
    $("qStart").textContent = quiet.start + ":00";
    $("qEnd").textContent = quiet.end + ":00";
    changes.quiet = {on: !!quiet.on, start: +quiet.start, end: +quiet.end};
  }
  setTrack($("quietTrack"), !!quiet.on);
  $("qStart").textContent = quiet.start + ":00";
  $("qEnd").textContent = quiet.end + ":00";
  if (+s.held > 0){
    $("heldPill").hidden = false;
    $("heldPill").textContent = s.held + " محفوظ";
  }
  $("quietTrack").addEventListener("click", function(){
    quiet.on = !quiet.on; showQuiet(); markDirty();
    toast(quiet.on ? "ساعات الهدوء ستُفعّل عند الحفظ" : "ستُغلق عند الحفظ");
  });
  [["qStartMinus","start",-1],["qStartPlus","start",1],
   ["qEndMinus","end",-1],["qEndPlus","end",1]].forEach(function(cfg){
    $(cfg[0]).addEventListener("click", function(){
      quiet[cfg[1]] = (+quiet[cfg[1]] + cfg[2] + 24) % 24;
      showQuiet(); markDirty();
    });
  });
  // صحة التشغيل والتدقيق (v8، إدارة)
  if (isAdmin && s.health){
    var H = s.health;
    $("healthPill").textContent = H.score + "/100";
    $("healthPrec").textContent = H.precision + "٪";
    $("healthMs").textContent = H.avg_ms + "ms";
    $("healthOut").textContent = H.outbox + " / " + H.dead;
    $("healthHeld").textContent = H.held;
    $("healthPeak").textContent = s.peak_hour || "—";
    if (Array.isArray(s.top_services) && s.top_services.length)
      $("topSvc").textContent = "أكثر الخدمات طلبًا: " +
        s.top_services.map(function(x){ return x[0] + " (" + x[1] + ")"; }).join("، ");
    (s.audit || []).forEach(function(a){
      var row = document.createElement("div"); row.className = "row";
      var l = document.createElement("span"); l.textContent = a[2];
      var r = document.createElement("b"); r.textContent = a[0] + " · " + a[1];
      row.append(l, r); $("auditList").appendChild(row);
    });
  }

  document.querySelectorAll("nav button").forEach(function(btn){
    btn.addEventListener("click", function(){
      document.querySelectorAll("nav button").forEach(function(x){x.classList.remove("active")});
      document.querySelectorAll("section").forEach(function(x){x.classList.remove("active")});
      btn.classList.add("active");
      $("tab-"+btn.dataset.tab).classList.add("active");
      window.scrollTo({top:0,behavior:"smooth"});
      if (tg && tg.HapticFeedback) tg.HapticFeedback.selectionChanged();
    });
  });
  function act(action, extra){
    if (tg && tg.HapticFeedback) tg.HapticFeedback.impactOccurred("light");
    var payload = {action: action};
    if (extra) for (var k in extra) payload[k] = extra[k];
    // sendData يعمل عند الإطلاق من زر لوحة المفاتيح؛ البوت يتحقق من المرسل في التحديث.
    if (canSend) { tg.sendData(JSON.stringify(payload)); return; }
    // فتح بغير زر لوحة المفاتيح: رابط عميق يحوّل الإجراء لأمر في المحادثة
    if (tg && tg.openTelegramLink && s.bot && !extra) {
      tg.openTelegramLink("https://t.me/" + s.bot + "?start=app_" + action);
    } else if (tg && tg.showAlert) {
      tg.showAlert("افتح الصفحة من زر «📱 التطبيق» أسفل محادثة البوت لتنفيذ هذا الإجراء.");
    }
  }
  $("saveBtn").addEventListener("click", function(){
    if (!dirty) return;
    if (!canSend){
      if (tg && tg.showAlert) tg.showAlert(
        "الحفظ يعمل عند فتح الصفحة من زر «📱 التطبيق» أسفل محادثة البوت.");
      return;
    }
    if (tg && tg.HapticFeedback) tg.HapticFeedback.notificationOccurred("success");
    tg.sendData(JSON.stringify({action: "save", changes: changes}));
  });
  document.querySelectorAll("[data-action]").forEach(function(btn){
    btn.addEventListener("click", function(){ act(btn.dataset.action); });
  });
})();
</script>
</body>
</html>
