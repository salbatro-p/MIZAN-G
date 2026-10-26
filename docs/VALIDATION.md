# سجل التحقق الفعلي

## 0.2.1 — 25 أكتوبر 2026

إصلاح نتائج المراجعة على النسخة الحالية. نقطة الرجوع 0.2.0 ونسخة SQLite المتسقة محفوظتان في `../rollback-v0.2.0-before-2026-10-24/`. لم تُعد الاعتماديات أو تجارب السياسات القديمة أو فحوص الموارد غير المتاحة. التقرير القابل للقراءة آلياً: `reports/validation-v0.2.1.json`، وJUnit وسجلات الواجهة محفوظة في `reports/validation-v0.2.1/`.

| الفحص المنفذ | النتيجة والحدود |
|---|---|
| `pytest -q -p no:cacheprovider --basetemp <work>/pytest-integrated-v021 --junitxml=<report>` | **175 passed، 1 skipped** في 46.142 ثانية. الجولة بدأت قبل اكتمال آخر تعديل في harness؛ لا تُنسب كلها إلى آخر نسخة منه. |
| `pytest ... tests/test_verification_reports.py` بعد آخر تعديل | **36 passed** في 10.336 ثانية؛ يتضمن ثلاث حالات لم تكن في الجولة المجمعة، ويغطي كامل ملف التحقق المتأثر. الإجمالي **178 اختبار Python ناجحاً فريداً + اختبار واحد متجاوز**؛ ليس 211. |
| `node scripts/lab-state-check.mjs` | **51 passed**، منها **43 حالة إعداد مشتركة** مع Python. أعيد فحص التصنيف وحده بعد إضافة no_verified_tests: اختبار واحد ناجح ومتداخل مع الـ51. |
| `npm run build` | TypeScript وVite ناجحان على المصدر النهائي؛ لم تتغير الاعتماديات. |
| `node scripts/browser-review-fixes.cjs` وجولتا `--interactions-only` و`--classification-only` | **6 سيناريوهات مميزة متحققة عبر الجولات**، بخادم HTTP محلي مصطنع: التصنيفات، تعليق headers، تعليق body، لوحة المفاتيح والاستيراد، مهلة Start، مهلة Retry. لا محرك إصلاح أو نموذج أو Docker في هذه الحالات. |
| `node scripts/browser-smoke.cjs` مع API ومحرك فعليين ومخزن QA مستقل | **9 حالات مجتازة**، errors=[]؛ تشغيلات Python حقيقية باقتراحات SIMULATION. تشمل الحفظ والتصدير والإلغاء والمقارنة و390px وRTL. |
| `node scripts/browser-regression.cjs` على نفس خدمة QA | **6 حالات مجتازة**، errors=[]: حالتان live SIMULATION لـRetry وdiff، وأربع حالات API مصطنعة للجاهزية والانتظار وRTL. |
| فحص الصور وإغلاق خدمة QA | صور 1440px و390px والعربية راجعت بصرياً. أربعة تشغيلات اختبار محفوظة بمخزن مستقل؛ صفر تشغيلات نشطة عند الإغلاق، والخدمة توقفت. بيانات المستخدم لم تستخدم للفحص. |

اختبار `test_checkpoint_file_symlink_is_not_read_or_overwritten` تجاوزته البيئة لأن إنشاء symlink يحتاج صلاحية غير متاحة في Windows. ليس نجاحاً؛ رفض الروابط موجود في الشيفرة لكن هذا السيناريو الفعلي لم يُثبت هنا. بقي تحذير Starlette/httpx المعروف؛ لا تغيير اعتماديات لإسكاته.

في فحص المتصفح الأول نجحت الحالات الثلاث الأولى ثم انتهت مهلة انتظار منتقي الملفات. حُفظ التقرير الأول كـfailed ولم يُستبدل. نجح الفحص المركّز لـTab ثم Enter واختيار الملف وحفظه دون تعديل إضافي للمنتج، ثم نجحت حالتا POST اللتان لم تُنفذا سابقاً. أُعيد التصنيف بعد إضافة حالته الجديدة. سبب التعليق الأول غير محسوم؛ يظل مذكوراً في `reports/ui-review-fixes/verification-summary.json`. لا تُجمع إعادة التصنيف كحالة سابعة.

المراجعة الأخيرة كشفت أن subTest ناجحاً في setUp كان يصنف خطأً كخطأ بيئة. أضيف اختبار يثبت الفشل ثم أصلح الشرط، وأعيد ملف التحقق كاملاً. الفحوص الجزئية الأقدم محفوظة في work لكنها لا تضاف إلى الأعداد أعلاه. تقرير unittest يقيس اكتمال الحالات المختبرة؛ لا يمنع العبث داخل مفسر Python نفسه.

الأدلة الحية الجديدة في `reports/ui/v0.2.1/`؛ تقارير 0.1.0 و0.2.0 لم تُستبدل. لم تُعد تجارب التقييم الست القديمة أو فحص Docker الذي كان UNAVAILABLE. فحوص HTTP تختبر البروتوكول والمهل فقط، لا نموذجاً حقيقياً.

تحقق الحزمة مستقل في `../MIZAN-v0.2.1-VERIFICATION.json`: هو المرجع النهائي لبصمات الأرشيف وتشغيل المصدر المنقول. إن لم يذكر passed فلا تعتبر التسليم متحققاً. يستخدم الاعتماديات المثبتة ولا يثبت تثبيتاً نظيفاً أو Docker أو التوافق الرسمي.

## 0.2.0 — 23 أكتوبر 2026

نقطة الرجوع: الأرشيف الأصلي 0.1.0 طابق SHA256 المسجل، وحُفظ مع SQLite backup متسق قبل التعديل. لا إعادة تثبيت اعتمادات أو تجارب السياسات السابقة. تغيرت الخدمة والمحرك والواجهة لذلك اختبرت أجزاؤها المتأثرة.

| الفحص المنفذ | النتيجة والحدود |
|---|---|
| `pytest -q -p no:cacheprovider --basetemp <workspace>/work/pytest-integrated-v020` | **72 passed** في 24.44 ثانية، تحذير Starlette/httpx واحد. جولة مدمجة بعد توصيل عامل REAL. |
| بعد تجميد prompts: `pytest ... tests/test_inference_execution.py tests/test_provider.py tests/test_core.py` | **40 passed** في 20.90 ثانية؛ أضيف اختبار واحد، فيصبح الإجمالي **73 اختباراً فريداً** عبر الجولات. لا نعد الاختبارات المعادة مرتين. |
| `node scripts/lab-state-check.mjs` | **5 passed**: هوية endpoint/model، digest، بدء الساعة، نتائج الإنهاء، استيراد الإعداد القديم. |
| `npm run build` | TypeScript وVite نجحا؛ أعيد البناء بعد إصلاح CSS لأسطر diff. |
| `node scripts/browser-regression.cjs` ضد الخادم الفعلي | **6 حالات مجتازة**، errors=[]؛ 2 live SIMULATION (Retry وعرض diff)، و4 UI fixtures للجاهزية والطابور وRTL. الصور راجعت بصرياً بعرضي 1440 و390. لا اختبار Docker/Gemma في حالات الواجهة المصطنعة. |
| `python scripts/sandbox-acceptance.py --output reports/sandbox-acceptance.json` | **UNAVAILABLE** وexit 2؛ Docker CLI غير موجود، checks={} وruntime_validated=false. اختبارات أوامر Docker السابقة تستخدم بدائل اختبارية. |
| `python -m mizan probe --provider real` بعد دمج العامل | فشل متوقع برسالة غياب endpoint/model وexit 1، بلا fallback. |
| مراجعة مستقلة للفرق | كشفت إعادة قراءة prompts بين الاستدعاءات؛ أصلح بالتقاطها مرة واحدة وتمريرها للعامل، وأضيف اختبار snapshot. المراجعة لا تثبت تشغيل موارد غير متاحة. |

جولة فرعية للعزل واجهت رفض الوصول إلى مجلد pytest العام، فأعيدت بمجلد مؤقت جديد داخل مساحة العمل ونجحت؛ لم تستبعد إخفاقات assertions. فحص المتصفح الأول توقف بسبب مقارنة حرفية بحالة أحرف المعرّف، والثاني بسبب selector يطلب تسمية دون نص المساعدة. صُححت محددات الاختبار. الفحص البصري اللاحق كشف أن أسطر diff تتجاور أفقياً؛ أصلح العرض وأضيف تحقق من مواضع الصفوف، ثم نجحت الحالات الست. دليل النجاح في `reports/ui/browser-regression-report.json`، وصور الإخفاق التطويرية خارج الحزمة.

التقرير القديم ذو 9 سيناريوهات بقي دون استبدال. تقارير التقييم 0.1.0 لم تُعد أو تنسب إلى نتائج 0.2.0. اختبار الاستدلال يرسل HTTP إلى خادم بروتوكول محلي؛ ليس inference لنموذج.

معاينة التسليم على loopback أوقفت بعد التحقق من صفر تشغيلات نشطة. استعملت مخزن QA مستقلاً في work، وتركت مخزن المستخدم `.mizan` دون إضافة تشغيلات الفحص. لا خدمة اختبار مستمرة في الخلفية؛ ابدأ خدمتك عبر scripts/start.ps1.

تحقق أرشيف الإصدار منفصل في `MIZAN-v0.2.0-VERIFICATION.json` بجانب ZIP: فحص بصمات وفك محدود وتشغيل offline من المصدر المنقول بالاعتمادات المثبتة. لا يثبت cold install أو Docker أو مقيم المسابقة. أي فشل في ذلك التقرير يقدّم على وصف الحزمة هنا.

## سجل 0.1.0 المحفوظ

التاريخ: 2026-10-22، Windows 11 / Python 3.12.14 / Node 24.16.0. الأوامر التالية من جذر المشروع. هذه نتائج منفذة، باستثناء البنود الموسومة صراحة غير منفذة.

| الأمر/الفحص | النتيجة |
|---|---|
| `python -m mizan doctor` عبر `.venv/Scripts/python.exe` | 12 معالجاً منطقياً، RAM=34,056,257,536 bytes، Docker unavailable، real model غير مهيأ |
| `python -m mizan run --fixture zero_none --policy selective` | completed، SIMULATION، candidate-01 محفوظ، candidate-02 rejected، patch فعلي |
| `scripts/check.ps1` | **39 passed** خلال 12.56 ثانية، ثم build ناجح |
| `python -m pytest -q tests/test_provider.py tests/test_storage_api.py` بعد تغيير probe | 8 passed؛ يتضمن خادم بروتوكول وهمي محلي، لا inference |
| `npm run build` | TypeScript + Vite ناجح؛ configLoader runner عالج قيود مجلد الأب |
| `python -m pip check` | No broken requirements found |
| `python -m mizan evaluate --output reports/evaluations` | 4 حالات معايرة صحيحة و6 تشغيلات محفوظة، لا benchmark |
| `scripts/start.ps1 -Port 8000` | Uvicorn على loopback، GET health/HTML ناجحان |
| `node scripts/browser-smoke.cjs` | 9 سيناريوهات مجتازة، errors=[]؛ التقرير واللقطات في `reports/ui/` |
| `python -m mizan probe --provider real` دون إعداد | فشل متوقع برسالة صريحة، لا محاكاة بديلة |
| `python -m mizan competition-validate` | UNVERIFIED وexit 2؛ لا validate رسمي |

في جولة الاختبارات الأولى ظهر خللان ثم عولجا: قراءة البايت المقفول في Windows lease كانت تعطي PermissionError بدل خطأ الخدمة الواضح؛ واختبار diff نفسه كتب patch بترجمة CRLF الافتراضية، فصحح ليكتب LF كما يفعل المحرك. اختبار الملف الذي لا ينتهي newline يمر الآن عبر `git apply --check`. فحص المتصفح الأول توقف عند اسم زر يحتوى رمز ＋؛ صحح selector، ثم أُعيدت السيناريوهات كاملة ونجحت.

تحذير واحد من مكتبة Starlette حول إهمال httpx في TestClient؛ ليس إخفاقاً ولا يتعلق باستدلال REAL. لا توجد تحذيرات اختبارات مخفية مستبعدة.

## التحقق من الحزمة

`scripts/package.py` ينتج أرشيفاً نظيفاً و`SOURCE_MANIFEST.json` مع SHA-256 للملفات. `scripts/verify-package.py` يتحقق من مسارات ومحتويات الأرشيف، ويفك نسخة مستقلة داخل `work/`، ثم ينفذ `scripts/offline-smoke.py` من المصدر المنقول باستخدام الاعتمادات الموجودة. النتيجة محفوظة بجانب الأرشيف في `MIZAN_VERIFICATION.json`.

فحص offline يعطّل دوال اتصال socket في عملية Core ويشغل SIMULATION والمثال الموثوق. هذا يثبت المسار البنيوي دون endpoint؛ **ليس اختبار عزل شبكة container أو offline للمقيم الرسمي**. يستعمل الاعتمادات المثبتة، فلا يثبت cold install من دون شبكة. أي تعارض في ملف التحقق الخارجي يقدّم على هذه الوثيقة.

## غير منفذ

Linux/WSL، Docker فعلي، صورة digest ثابتة، Gemma أو GPU inference، المقيم الرسمي، إعادة تثبيت الاعتمادات من بيئة فارغة، اختبارات مستودعات خارجية أو pytest target repos، تدريب/LoRA، نشر عام أو مشاركة. سكربت setup جمع خطوات نُفذت منفردة، واختُبر تحليل PowerShell له؛ لم تُكرر عملية التثبيت كاملة لإثباته.
