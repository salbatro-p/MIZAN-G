# البنية والعقود

تطبيق محلي واحد بطبقات، لا microservices. لا يعتمد Core على React أو FastAPI؛ يستعمل Pydantic والمكتبة القياسية. CLI وAPI يستدعيان `RunService` الذي يدير الطابور والتخزين ويستدعي `run_engine`.

```text
Lab (React) ── local HTTP/polling ── FastAPI
                                      │
CLI ────────────────────────────── RunService
                                      ├── SQLite + artifact directories
                                      └── Core engine
                                           ├── immutable RunConfig
                                           ├── bounded snapshot + lexical localization
                                           ├── inference Test / Repair contexts
                                           ├── off / always / selective policy
                                           ├── qualify + freeze tests
                                           ├── source-only candidates, separate directories
                                           └── bounded runner + evidence selection
```

## العقد الأساسي

`run_engine(repo: Path, issue: str, config: RunConfig, artifact_dir: Path, emit, cancel: Event) -> dict`

الناتج يحتوي status، mode، selected_candidate، diff، checks، candidates، requirements، localization، provenance، limitations، duration_seconds وtool_calls. حالات الإنهاء completed/no_patch/error/cancelled/budget_exhausted. `completed` تعني وجود مرشح اجتاز الفحوص المنفذة؛ لا تعني correct أو قبول المقيم الرسمي. تحفظ `patch.diff` و`summary.json` بعد المرشحين وعند الخروج.

`RunConfig` مجمد، يتحقق من القيم ويرفض المفاتيح الزائدة. endpoint يمنع credentials/query/fragment. كل run له نسخة JSON مستقلة. في REAL تلتقط prompts مرة واحدة في المحرك، تحفظ في prompts.json، وتمرر كما هي إلى كل عامل؛ تستخدم بصماتها الفعلية في provenance.

`invoke_real` ينفذ كل طلب في عملية spawn مستقلة ويرجع JSON محدوداً عبر pipe. العملية الأم تراقب المهلة الكلية والإلغاء، وتنهي وتضم العامل على جميع المسارات. هذا ضبط لعمر الاتصال، وليس sandbox لكود المستودع. مفتاح API يبقى في بيئة موفّر الاستدلال ولا يمرر إلى عمليات اختبارات المستودع.

المتطلبات تسجل نص issue ومصدره وعقد README للمثال المعتمد. البحث ترتيب نصي محدود؛ لا تحليل كامل لديناميكية Python. لا يلزم توليد graph لبدء التشغيل.

## الاستدلال والتحقق

`SimulationProvider` يقبل التطابق الكامل مع مثالين مدققين فقط؛ حتى مرشحو الإصلاح المسموح بتشغيلهم على المضيف ضمن allowlist صريح. أي مستودع آخر أو ناتج REAL يتطلب Docker. REAL لا يتحول إلى SIMULATION تلقائياً.

TestContext لا يحتوي أي مرشح. RepairContext يحتوي الأصول والمتطلبات والأدلة المؤهلة. يمنع موائم patch تغيير tests/config أو إضافة ملفات تنفيذ جديدة. يقبل فقط بدائل لملفات Python قائمة. الاختبار المؤهل يثبت بـSHA-256. التوقع القادم من النموذج وحده ليس سنداً دلالياً موثوقاً، لذا تسجل الاختبارات العامة غير المؤهلة كغير حاسمة.

كل مرشح يبدأ من snapshot الأصلي، لا من المرشح السابق. القبول يتطلب مرور كل الفحوص القائمة والمضافة المؤهلة. التعادل يحسم بأقل أسطر diff متغيرة ثم المرشح الأسبق؛ ليس هذا برهان صحة.

## التنفيذ والحماية

`run_process` يستخدم argv دون shell، يزيل متغيرات الأسرار من بيئة الطفل، يحد المخرجات والوقت، ويحتوي شجرة العمليات عبر Windows Job Object أو process group على POSIX. المضيف لا يشغّل إلا fixtures المطابقة. أداة Docker تبني container غير متصل، read-only، user=65534، cap-drop، no-new-privileges، CPU=1، RAM=512m، pids=64 وtmpfs=64m؛ لا Docker socket ولا image pull. **لم يُختبر container فعلياً في هذه البيئة.**

قيود اللقطة: نصوص UTF-8 مختارة، 300 ملف، 200KB للملف، 2MB إجمالاً. تجاهل المجلدات المخفية والبيئات والكاش؛ الروابط/junctions مرفوضة. هذا حد وظيفي: ليست نسخة كاملة لجميع أنواع المستودعات. لا توجد ميزة فك archives، لذلك لا يُقبل archive import غير مفحوص.

## الحفظ والتوازي والاستعادة

SQLite schema v1 عبر `PRAGMA user_version`، مع WAL ومفاتيح أجنبية وأحداث append-only مرتبة بـseq. البيانات الكبيرة خارج الصفوف في `.mizan/runs/<id>/`. التنقيح يحتفظ بـoriginal، qualification، candidate-xx، fixed_test.py، config، summary، patch، events وrun metadata.

في 0.2.0 تحفظ الخدمة مدخلات الطلب قبل إدراجه في `inputs/<id>`، وinput.json يحفظ hash وعدد الملفات ومسار المصدر. يرفض التنفيذ تغير البصمة. قراءة `started_at` تشتق أول حدث running دون migration؛ انتظار الطابور لا يحسبه مؤشر الواجهة. التقاط مدخلات الطلب قبل الإدراج خارج ميزانية المحرك.

قفل OS لمجلد البيانات يمنع recovery متضارباً بين API وCLI. خدمة واحدة، worker واحد، نسخ عمل مستقلة لكل run. request_id مع fingerprint يمنع تكرار البدء ويكشف إعادة استخدامه لمحتوى مختلف. الإلغاء idempotent ولا يحذف الأدلة. بعد تعطل الخدمة توسم queued/running القديمة interrupted/error. `retry` ينشئ هوية وسnapshot جديدين مرتبطين عبر parent_id؛ لا يدمج أدلة قديمة إذا تغير المصدر.

## API وLab

`GET /api/config|health|fixtures|runs`، و`POST /api/runs`، وتفاصيل/events/export/patch/cancel/retry لكل تشغيل. مقارنة تشغيلين وCSV/JSON للتجارب. `/api/provider/probe` يفحص الاتصال، و`/api/sandbox/probe` الصورة المثبتة. جاهزية Lab تطابق endpoint/model وdigest المحفوظة. retry يقبل request_id اختيارياً لمنع التكرار. لا endpoint لأوامر shell. الخادم loopback مع Host/origin checks؛ ليس خدمة عامة متعددة المستخدمين.

Lab يراقب كل 2.5 ثانية، والأحداث كل 1.5 ثانية؛ يعاود الاتصال تلقائياً بعد الخطأ. تختزن هوية العرض والإعدادات المستقبلية في localStorage، ويجلب refresh السجلات من API. واجهة إلغاء قد تتأخر حتى دورة العرض التالية بينما الخلفية تتوقف. tabs بدل حشر الشيفرة، وdesign tokens وملف ترجمة مستقلان. القيم البحثية من السجلات فقط، مع SIMULATION ظاهرة.

لا توجد مهمة دائمة مخفية؛ الخادم عملية محلية تتطلب بقاء الجهاز والخدمة عاملين.
