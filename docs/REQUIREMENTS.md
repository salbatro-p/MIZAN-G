# المتطلبات وربطها بالتنفيذ والتحقق

مصدر الترقيم: مواصفات `MASTER_SPEC_AR.md`؛ خريطة تتبع للنسخة **0.2.1**، محدّثة في **25 أكتوبر 2026**، وليست إعلان إكمال الأبحاث. نتائج الجولات وأعدادها في [VALIDATION.md](VALIDATION.md)؛ الأدلة القديمة لا تعني إعادة تنفيذها في هذه الجولة. يظل Docker الفعلي واستدلال Gemma والمقيم الرسمي غير متحققين.

| المعرف | المتطلب | موضع التنفيذ | حالة التحقق |
|---|---|---|---|
| MZ-01 | Core مستقل وCLI | core/، adapters/cli.py | مجتاز CLI واختبارات engine |
| MZ-02 | إعدادات typed ثابتة لكل run | core/models.py، service.py، configs/، web/src/types.ts | تحقق Python ونسخة ثابتة لكل طلب؛ عولج اختلاف قبول الإعدادات في الواجهة، وتفاصيل التحقق في VALIDATION |
| MZ-03 | فحص البيئة والقواعد دون افتراضات | doctor، ENVIRONMENT.md، COMPETITION_RULES.md | البيئة مقاسة؛ القواعد غير محسومة |
| MZ-04 | أثر وسند المتطلبات | engine.requirements | issue/README مسجلان؛ التفكيك الدلالي العام غير مكتمل |
| MZ-05 | تحديد موضع الخلل ببحث محدود | core/localization.py | مستخدم فعلياً في المسار؛ لا graph أو dynamic tracing |
| MZ-06 | موفّر محاكاة صريح وفشل REAL الواضح | inference/providers.py، execution.py، fixtures.py | بروتوكول HTTP محلي مجتاز، prompts ثابتة، لا Gemma حقيقي |
| MZ-07 | فصل Test/Repair | core/models.py، engine.py، prompts/ | اختبار يؤكد عدم وصول المرشح لسياق Test |
| MZ-08 | تأهيل الاختبار وثباته | verification/qualification.py، tools/unittest_harness.py، fixed_test.py/hash | تقرير unittest منظم يميز الفشل السلوكي وخطأ التطبيق/البيئة وعدم اكتمال التنفيذ؛ يقارن هويات الاختبارات وsubTests وحالات skip وexpectedFailure المسجلة. لا يقبل الخروج الصامت أو تجاوز جميع الفحوص، ولا يضمن مقاومة التلاعب داخل المفسر |
| MZ-09 | ثلاث سياسات مشتركة | policies/selection.py | off/always/selective مجتازة؛ لا ادعاء تحسن مقاس |
| MZ-10 | نسخ مستقلة وتعديل المصدر فقط | tools/paths.py، service.py، candidate-xx | تثبيت مصدر الطابور؛ البصمة الجديدة sha256-v2 بترميز أطوال غير ملتبس؛ تعديل ملفات الاختبارات مرفوض. السجلات التاريخية لا تُعاد بصمتها أو تُرقى إلى دليل جديد |
| MZ-11 | أفضل مرشح بعد مرشح أسوأ | engine.selection_rule | اختيار أفضل مرشح مؤهل مع حفظ السابق عند استنفاد الميزانية؛ القبول يعتمد على تقارير مكتملة ومقارنة الفحوص بالأصل، وليس رمز الخروج وحده |
| MZ-12 | ميزانية وقت/calls/مخرجات وإلغاء | core/budget.py، tools/runner.py، inference/execution.py | مهلة كلية وإلغاء بطء HTTP وحدود العمليات؛ أصلح اكتشاف تجاوز حد المخرجات عند الكتابة الجزئية. التنظيف له سماح محدود، وعدم تأكيده يوقف الجولة |
| MZ-13 | رفض تنفيذ مستودع مجهول على المضيف | identify_fixture/validate_trusted_workspace | allowlist مجتاز؛ لا fallback غير معزول |
| MZ-14 | حدود وعزل container | tools/sandbox.py، TestRunner، sandbox-acceptance.py | digest وقيود الموارد وربط الفاحص للقراءة فقط وإيقاف التنفيذ عند cleanup_failed؛ اختبارات عقود محلية، والقبول الحقيقي UNAVAILABLE لغياب Docker |
| MZ-15 | حماية المسارات والروابط | tools/paths.py، storage/store.py | رفض المسارات والروابط واستعادة JSON بحدود حجم وهوية؛ اختبار إنشاء symlink فعلي للاستعادة تجاوزته بيئة Windows لغياب الصلاحية. لا دعم archive import |
| MZ-16 | SQLite migrations + events/artifacts | storage/store.py، service.py | schema v1 فقط، مع إغلاق حتمي للاتصالات وcommit/rollback؛ استعادة checkpoint جزئي ومزامنة SQLite وsummary/run/events وpatch. لا ادعاء اختبار ترحيلات بين مخططات متعددة |
| MZ-17 | idempotency وقفل وعدم التصادم | service.py، storage/lease.py | تكرار البدء/الإلغاء وخدمتان لنفس المخزن مجتاز |
| MZ-18 | استعادة عرض وعدم تكرار job | Lab polling/localStorage + API | حفظ الاختيار عبر refresh؛ مهلة للطلبات تمنع تعليق التحديث؛ restart يعرض الأدلة المستعادة دون إعادة المهمة أو تكرار حدث الانقطاع |
| MZ-19 | استئناف آمن | retry(parent_id) + checkpoints | Retry يثبت المصدر الحالي في طلب جديد؛ الاستعادة بعد الانقطاع تحفظ حالة error وأدلة partial. ترفض هوية مختلفة وتحفظ checkpoint المرفوض والتصحيح المزاح؛ السجل القديم الناقص يصرح بأن هويته غير مثبتة. لا Pause/Resume |
| MZ-20 | واجهة فعلية وسجل/diff/تصدير/مقارنة | web/src/ + api/app.py | أصلح عرض التصنيف السلوكي للفحص بدلاً من انتهاء العملية، والوصول إلى استيراد JSON بلوحة المفاتيح. أدلة Edge تميز تشغيلات SIMULATION عن بيانات API المصطنعة؛ تفصيلها في VALIDATION |
| MZ-21 | ترجمة/RTL/tokens/استجابة | locales.ts، tokens.css، styles.css | عرض واسع وهاتف وRTL؛ مفاتيح تصنيف أوضح وتنظيف القواعد والمفاتيح غير المستعملة؛ لا ادعاء تدقيق وصول أو تباين شامل |
| MZ-22 | معايرة المقيم | evaluation.run_calibration | original/correct/partial/environment بتنفيذ unittest وتقاريره المنظمة؛ يمكن فحص المعايرة دون إعادة تجارب السياسات. ليست معايرة مقيم المسابقة |
| MZ-23 | splits ثابتة ومنع التسرب | configs/splits.json، validate_splits | رفض التداخل والقوائم الفارغة والمكررة وغير الصالحة؛ كلا المثالين معروف للمحاكي، وليس holdout بحثياً |
| MZ-24 | تجارب متساوية وحفظ provenance | evaluation.py، core/provenance.py | التقارير البنيوية السابقة محفوظة ببصماتها ونسخها وميزانيتها؛ لا تُعد نتائج جديدة بعد تغيير التنفيذ. لا استدلال أو ذاكرة peak أو مقيم رسمي |
| MZ-25 | موائم وتسليم رسمي offline | competition-validate | غير متحقق؛ الأمر تقرير عوائق، وليس validate رسمي |
| MZ-26 | توثيق واستئناف وأرشيف نظيف | README/PROJECT_STATE/NEXT_SESSION/docs/scripts | موجود؛ تحقق الحزمة والمصدر في VALIDATION.md |
| MZ-27 | LoRA/تدريب اختياري | غير منفذ | مؤجل لحاجة مقاسة وتراخيص وقواعد متحققة |

تغيير حالة أي سطر يستلزم دليلاً جديداً. لا ترفع «مكتوب» إلى «مختبر» ولا «محاكاة» إلى «نموذج حقيقي» عند الاستئناف.

فحص هوية checkpoint يقارن ما توفر من repository_hash وبيانات الطلب والمتطلب المسجل؛ هو فحص اتساق محلي، وليس مصادقة ضد تعديل الملفات وقاعدة البيانات معاً. كذلك لا يشكل فاحص unittest حاجزاً ضد شيفرة خبيثة داخل مفسره. هذه الحدود مستقلة عن سلامة النسخ أو نجاح اختبارات الانقطاع والعقود.
