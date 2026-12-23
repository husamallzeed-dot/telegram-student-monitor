"""Local AI-style classifier for Saudi student service requests.

Free and offline by default: a small multinomial Naive Bayes model over
normalized Arabic tokens/bigrams, trained on built-in Saudi examples plus
examples each owner/client teaches from the bot. An optional external
OpenAI-compatible provider can be enabled explicitly; it is never used
unless the user both configured a key in .env and switched it on in the bot.
"""
from __future__ import annotations

import json
import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass

CATEGORY_LABELS = {
    "homework": "واجبات",
    "projects": "مشاريع",
    "assignments": "تكاليف",
    "medical_excuse": "عذر طبي",
    "companion_excuse": "عذر مرافق مريض",
    "postgraduate": "دراسات عليا",
    "whatsapp_link": "رابط واتساب",
    "telegram_invite": "رابط دعوة تليجرام",
    "telegram_link": "رابط تليجرام",
    "research": "بحوث",
    "reports": "تقارير",
    "presentations": "عروض تقديمية",
    "exams": "اختبارات وكويزات",
    "tutoring": "شرح مواد",
    "summaries": "ملخصات",
    "translation": "ترجمة",
    "editing": "تنسيق وتدقيق",
    "statistics": "تحليل إحصائي",
    "programming": "برمجة",
    "design": "تصميم",
    "cv": "سيرة ذاتية",
    "other": "طلب طالب",
}

# Built-in training set: natural Saudi student phrasing, request intent only.
TRAINING_EXAMPLES: dict[str, list[str]] = {
    "homework": [
        "يا شباب ابي احد يحل لي الواجب", "تكفون مين يحل واجبات",
        "احد يعرف شخص يسوي الواجب", "ابغى احد يخلص لي واجب اليوم",
        "يا بنات مين تحل الواجبات", "احتاج احد يحل لي واجب الرياضيات",
        "ابي حل الواجب ضروري", "مين يقدر يساعدني في الواجب",
        "تكفون ابغى حل واجب الانجليزي", "احد يسوي واجبات جامعة",
        "ابي شخص يحل لي واجب البرمجة", "الواجب بيتسلم اليوم احد يحله",
        "مين عنده حل الواجب", "ابغى حل واجب المحاسبة",
        "احد يقدر يحل لي ذا الواجب", "ابي مدرس يحل لي الواجبات",
        "مين يسوي واجبات عن بعد", "احتاج شخص يخلص لي كل الواجبات",
        "ابغى احد يحل لي واجب الاحصاء", "مين يعرف مكتب يحل واجبات",
        "السلام عليكم ابي احد يحل واجبات", "احتاج احد يحل واجب",
        "ابي احد يسوي واجب", "واجب الفيزياء صعب مين يحله",
        "تكفون مين يحل واجبات؟",
        "احد يعرف شخص يسوي الواجب؟",
        "يا بنات مين تحل الواجبات؟",
        "مين يقدر يساعدني في الواجب؟",
        "احد يسوي واجبات جامعة؟",
        "ابي شخص يحل لي التكليف",
        "يا جماعة الواجب صعب، مين يحله؟",
        "ابغى احد يكتب لي حل الواجب",
        "احتاج حل الواجب قبل التسليم",
        "مين يعرف احد يحل واجبات بسعر مناسب؟",
        "ابي احد يحل لي واجب البرمجة",
        "يا شباب الواجب بيتسلم اليوم، احد يحله؟",
        "مين عنده حل الواجب؟",
        "احد يقدر يحل لي ذا الواجب؟",
        "تكفون ابي احد يشرح لي حل الواجب",
        "مين يسوي واجبات عن بعد؟",
        "يا بنات ابغى احد يحل لي واجب الاحصاء",
        "ابي احد يحل الواجب ويرسله لي",
        "مين يعرف مكتب يحل واجبات؟",
        "ابغى احد يساعدني اخلص الواجب",
        "احد يحل واجب الجامعة السعودية الالكترونية؟",
        "تكفون مين عنده وقت يحل لي الواجب؟",
        "ابي احد يحل لي واجب الفيزياء",
        "يا شباب مين فاضي يحل الواجب؟",
        "ابغى حل واجب الكيمياء اليوم",
        "احد يعرف مدرس يحل واجبات؟",
        "ابي شخص يسوي لي واجب الانجليزي",
        "تكفون الواجب طويل، مين يخلصه؟",
        "مين يقدر يحل واجب الادارة؟",
        "ابغى احد يحل لي واجب التسويق",
        "احتاج حل واجب الاقتصاد",
        "يا بنات احد عندها حل الواجب؟",
        "ابي احد يحل لي واجب الحاسب",
        "مين يسوي واجبات مدرسة؟",
        "ابغى احد يحل لي واجب العربي",
        "احد يقدر يخلص لي الواجب الحين؟",
        "تكفون ابي حل الواجب قبل الساعة ١٢",
    ],
    "projects": [
        "يا شباب ابي احد يسوي لي مشروع", "تكفون مين يسوي مشاريع",
        "احد يعرف شخص يسوي مشروع تخرج", "ابغى احد يخلص لي المشروع",
        "يا بنات مين تسوي مشاريع جامعة", "احتاج احد يسوي لي مشروع برمجة",
        "ابي مشروع جاهز ضروري", "مين يقدر يساعدني في المشروع",
        "تكفون ابغى مشروع ادارة اعمال", "احد يسوي مشاريع عن بعد",
        "ابي شخص يكتب لي مشروع التخرج", "المشروع صعب مين يسويه",
        "ابغى احد يجهز لي مشروع المادة", "احتاج مشروع قبل التسليم",
        "ابي احد يسوي لي مشروع هندسة", "المشروع بيتسلم بكرا احد يخلصه",
        "مين عنده مشروع جاهز", "ابغى مشروع محاسبة",
        "احد يقدر يسوي لي ذا المشروع", "مين يسوي مشروع موقع الكتروني",
        "احتاج شخص يخلص لي مشروع التخرج كامل", "ابي احد يسوي لي مشروع تطبيق جوال",
        "ابغى مشروع نظم معلومات", "مين يقدر يسوي مشروع قواعد بيانات",
        "يا جماعة المشروع صعب، مين يسويه؟",
        "مين يعرف احد يسوي مشاريع بسعر مناسب؟",
        "يا شباب المشروع بيتسلم بكرا، احد يخلصه؟",
        "مين عنده مشروع جاهز؟",
        "تكفون ابي احد يشرح لي المشروع",
        "ابي مدرس يسوي لي المشاريع",
        "يا بنات ابغى احد تسوي لي مشروع تسويق",
        "ابي احد يسوي المشروع ويرسله لي",
        "مين يعرف مكتب يسوي مشاريع؟",
        "ابغى احد يساعدني اخلص المشروع",
        "احد يسوي مشاريع الجامعة السعودية الالكترونية؟",
        "تكفون مين عنده وقت يسوي لي المشروع؟",
        "يا شباب مين فاضي يخلص المشروع؟",
        "احد يعرف مهندس يسوي مشاريع؟",
        "ابي شخص يسوي لي مشروع الاقتصاد",
        "تكفون المشروع طويل، مين يخلصه؟",
        "ابغى احد يسوي لي مشروع شبكات",
        "احتاج مشروع ذكاء اصطناعي",
        "يا بنات احد عندها مشروع جاهز؟",
        "ابي احد يسوي لي مشروع تصميم",
        "مين يسوي مشاريع مدرسة؟",
        "ابغى احد يكتب لي مشروع البحث",
        "احد يقدر يخلص لي المشروع الحين؟",
        "تكفون ابي المشروع قبل الساعة ١٢",
        "تكفون مين يسوي مشاريع؟",
        "احد يعرف شخص يسوي مشروع تخرج؟",
        "يا بنات مين تسوي مشاريع جامعة؟",
        "مين يقدر يساعدني في المشروع؟",
        "احد يسوي مشاريع عن بعد؟",
        "احد يقدر يسوي لي ذا المشروع؟",
        "مين يسوي مشروع موقع الكتروني؟",
        "مين يقدر يسوي مشروع قواعد بيانات؟",
    ],
    "assignments": [
        "يا شباب ابي احد يسوي لي تكليف", "تكفون مين يسوي تكاليف",
        "احد يعرف شخص يحل التكليف", "ابغى احد يخلص لي التكليف",
        "يا بنات مين تسوي تكاليف جامعة", "احتاج احد يسوي لي تكليف المادة",
        "ابي تكليف جاهز ضروري", "مين يقدر يساعدني في التكليف",
        "تكفون ابغى تكليف ادارة اعمال", "احد يسوي تكاليف عن بعد",
        "ابي شخص يكتب لي التكليف", "التكليف صعب مين يحله",
        "ابغى احد يجهز لي تكليف البحث", "احتاج التكليف قبل التسليم",
        "ابي احد يسوي لي تكليف برمجة", "التكليف بيتسلم بكرا احد يخلصه",
        "مين عنده حل التكليف", "ابغى تكليف محاسبة",
        "احد يقدر يسوي لي ذا التكليف", "مين يسوي تكليف انجليزي",
        "احتاج شخص يخلص لي كل التكاليف", "ابغى احد تسوي لي تكليف تسويق",
        "يا جماعة التكليف صعب، مين يحله؟",
        "مين يعرف احد يسوي تكاليف بسعر مناسب؟",
        "يا شباب التكليف بيتسلم بكرا، احد يخلصه؟",
        "تكفون ابي احد يشرح لي التكليف",
        "ابي مدرس يسوي لي التكاليف",
        "يا بنات ابغى احد تسوي لي تكليف تسويق",
        "ابي احد يسوي التكليف ويرسله لي",
        "مين يعرف مكتب يسوي تكاليف؟",
        "ابغى احد يساعدني اخلص التكليف",
        "احد يسوي تكاليف الجامعة السعودية الالكترونية؟",
        "تكفون مين عنده وقت يسوي لي التكليف؟",
        "تكفون مين يسوي تكاليف؟",
        "احد يعرف شخص يحل التكليف؟",
        "يا بنات مين تسوي تكاليف جامعة؟",
        "مين يقدر يساعدني في التكليف؟",
        "احد يسوي تكاليف عن بعد؟",
        "مين عنده حل التكليف؟",
        "احد يقدر يسوي لي ذا التكليف؟",
        "مين يسوي تكليف انجليزي؟",
    ],
    "medical_excuse": [
        "يا شباب ابي عذر طبي صحتي", "تكفون مين يسوي اعذار طبية",
        "احد يعرف شخص يطلع عذر طبي", "ابغى عذر طبي بباركود",
        "يا بنات مين تسوي عذر صحتي", "احتاج عذر طبي اليوم",
        "ابي عذر ورقي ضروري", "مين يقدر يطلع لي عذر طبي",
        "تكفون ابغى عذر صحتي بباركود", "احد يسوي اعذار طبية عن بعد",
        "ابي شخص يجهز لي عذر طبي", "غبت عن الاختبار ابي عذر",
        "ابغى عذر طبي للجامعة", "احتاج عذر قبل رفع الغياب",
        "مين يعرف احد يسوي اعذار بسعر مناسب", "ابي عذر طبي بتاريخ اليوم",
        "تكفون ابي عذر صحتي", "احد يطلع اعذار طبية بباركود",
        "تكفون مين يسوي اعذار طبية؟",
        "احد يعرف شخص يطلع عذر طبي؟",
        "يا بنات مين تسوي عذر صحتي؟",
        "مين يقدر يطلع لي عذر طبي؟",
        "احد يسوي اعذار طبية عن بعد؟",
        "يا جماعة غبت عن الاختبار، ابي عذر",
        "مين يعرف احد يسوي اعذار بسعر مناسب؟",
    ],
    "companion_excuse": [
        "يا شباب ابي عذر مرافق مريض", "تكفون مين يسوي عذر مرافق",
        "احد يعرف شخص يطلع عذر مرافق مريض", "ابغى عذر مرافق بباركود",
        "يا بنات مين تسوي اعذار مرافق", "احتاج عذر مرافق اليوم",
        "ابي عذر مرافق ورقي ضروري", "مين يقدر يطلع لي عذر مرافقة",
        "تكفون ابغى عذر مرافق للمستشفى", "احد يسوي اعذار مرافق عن بعد",
        "ابي شخص يجهز لي عذر مرافق مريض", "كنت مرافق بالمستشفى ابي عذر",
        "ابغى عذر مرافق للجامعة", "احتاج عذر مرافق قبل رفع الغياب",
        "ابي عذر مرافق صحتي", "مين يطلع عذر مرافقة ام",
        "ابغى عذر مرافق ابوي بالمستشفى", "تكفون ابي عذر مرافق بتاريخ اليوم",
    ],
    "postgraduate": [
        "يا شباب ابي احد يساعدني في الدراسات العليا",
        "تكفون مين يسوي ابحاث دراسات عليا",
        "احد يعرف شخص يكتب رسالة ماجستير", "ابغى احد يخلص لي بحث الماجستير",
        "يا بنات مين تسوي رسائل ماجستير", "احتاج احد يساعدني في خطة البحث",
        "ابي احد يكتب لي الاطار النظري", "مين يقدر يسوي لي التحليل الاحصائي",
        "تكفون ابغى احد يراجع رسالة الدكتوراه", "احد يسوي ابحاث دكتوراه عن بعد",
        "ابي شخص يجهز لي مقترح البحث", "رسالة الماجستير صعبة مين يساعد",
        "ابغى احد يكتب لي الدراسات السابقة", "احتاج تعديل رسالة الماجستير قبل التسليم",
        "ابي احد ينسق لي رسالة الماجستير", "مين يسوي تحليل SPSS",
        "ابغى احد يترجم لي ابحاث الدراسات العليا",
        "تكفون ابي احد يساعدني في مناقشة الرسالة",
    ],
    "research": [
        "يا شباب ابي احد يكتب لي بحث", "تكفون مين يسوي بحوث جامعة؟",
        "احد يعرف شخص يجهز بحث تخرج؟", "ابغى احد يخلص لي البحث قبل التسليم",
        "يا بنات مين تكتب بحوث؟", "احتاج باحث يكتب لي بحث علمي",
    ],
    "reports": [
        "ابي احد يكتب لي تقرير", "تكفون مين يسوي تقارير؟",
        "احد يعرف شخص يجهز تقرير تدريب؟", "ابغى تقرير جاهز قبل التسليم مين يسويه؟",
    ],
    "presentations": [
        "ابي احد يسوي لي عرض تقديمي", "تكفون مين يسوي بوربوينت؟",
        "احد يعرف شخص يجهز برزنتيشن؟", "ابغى عرض تقديمي للمادة مين يصممه؟",
    ],
    "exams": [
        "ابي احد يحل لي الاختبار", "تكفون مين يحل كويزات؟",
        "احد يعرف شخص يساعدني في اختبار اونلاين؟", "ابغى احد يجهز لي اسئلة اختبار",
    ],
    "tutoring": [
        "ابي مدرس يشرح لي المادة", "تكفون مين يشرح رياضيات؟",
        "احد يعرف استاذ يدرسني برمجة؟", "ابغى احد يشرح لي المحاضرة",
    ],
    "summaries": [
        "ابي احد يلخص لي المنهج", "تكفون مين يسوي ملخصات؟",
        "احد يعرف شخص يلخص المادة؟", "ابغى ملخص جاهز قبل الاختبار مين يسويه؟",
    ],
    "translation": [
        "ابي احد يترجم لي البحث", "تكفون مين يترجم انجليزي؟",
        "احد يعرف مترجم يترجم المقال؟", "ابغى ترجمة اكاديمية مين يسويها؟",
    ],
    "editing": [
        "ابي احد ينسق لي البحث", "تكفون مين يدقق لغوي؟",
        "احد يعرف شخص يراجع التقرير ويدققه؟", "ابغى تنسيق رسالة مين يسويه؟",
    ],
    "statistics": [
        "ابي احد يسوي لي تحليل احصائي", "تكفون مين يحلل SPSS؟",
        "احد يعرف شخص يجهز نتائج الاستبيان؟", "ابغى تحليل بيانات البحث مين يسويه؟",
    ],
    "programming": [
        "ابي مبرمج يسوي لي موقع", "تكفون مين يبرمج تطبيق؟",
        "احد يعرف شخص يصلح كود البرمجة؟", "ابغى احد ينفذ لي مشروع قواعد بيانات",
    ],
    "design": [
        "ابي مصمم يسوي لي بوستر", "تكفون مين يصمم شعار؟",
        "احد يعرف شخص يصمم انفوجرافيك؟", "ابغى تصميم عرض مين يسويه؟",
    ],
    "cv": [
        "ابي احد يكتب لي سيرة ذاتية", "تكفون مين يسوي CV؟",
        "احد يعرف شخص يجهز سيرة ذاتية احترافية؟", "ابغى تعديل سيرتي الذاتية مين يسويه؟",
    ],
}

# Negative speech acts: same service words, but NOT a request from the sender.
# Training on these is what teaches the model to *think* about intent instead
# of firing on a single keyword.
NEGATIVE_EXAMPLES: dict[str, list[str]] = {
    "neg_info": [
        "متى تسليم الواجب", "وين احصل جدول الاختبارات", "كم باقي على مشروع التخرج",
        "هل التكليف عليه درجات", "متى يفتح تسجيل المواد", "وين موقع الجامعة",
        "ابي انزل مادة بس يرفض يقول قيد على مجال الدراسة",
        "كيف احذف مادة من الجدول", "متى ينزل المعدل", "هل فيه اختبار بكرا",
        "وين قاعة محاضرة الرياضيات", "كم عدد ساعات المشروع",
        "ابي اعرف موعد مناقشة الرسالة", "هل العذر الطبي ينقبل في صحتي",
        "كيف ارفع عذر مرافق في النظام", "متى اخر موعد لتسليم البحث",
        "ابي جدول محاضرات الترم", "وين رابط تسجيل المقررات",
        "هل مادة الذكاء الاصطناعي صعبة", "كم درجة الكويز من المجموع",
    ],
    "neg_advice": [
        "تنصحوني انزل المواد الذاتية ولا لا", "وش رايكم في مادة الاحصاء",
        "ايش رايكم اخذ مشروع تخرج هالترم", "تنصحني ادخل ماجستير ولا اشتغل",
        "رايكم في دكتور المادة يشرح زين", "المعدل مهم بس مين يكتب اسئلة الفاينل",
        "وش افضل تخصص للدراسات العليا", "تنصحوني اسجل تكليف اضافي",
        "ايهم اسهل واجب الرياضيات ولا الفيزياء", "وش رايكم في جدول الترم",
    ],
    "neg_narrative": [
        "و اذكر اول موضوع كانو طالبين تسوي بوستر بعد و نص الشباب هجت معهم",
        "تتذكرون لما طلبوا منا مشروع التخرج العام الماضي",
        "قالوا ان الواجب كان صعب على الكل", "سوينا المشروع وخلصنا منه امس",
        "الشباب كانوا يبغون احد يحل الواجب ذيك السنة",
        "قالت الدكتورة التكليف بيتسلم الاسبوع الجاي",
        "عملنا عرض تقديمي وقدمته المجموعة", "كان طالب عذر طبي ورفضوه",
        "ذكريات مشروع التخرج كانت متعبة", "سمعت ان فيه احد يسوي واجبات زمان",
    ],
    "neg_ad": [
        "نقدم حل واجبات ومشاريع باسعار مناسبة للتواصل خاص",
        "خدماتنا كتابة بحوث ورسائل ماجستير باحترافية احجز الان",
        "متوفر عذر طبي صحتي بباركود بخصم اليوم",
        "نوفر مشاريع تخرج وتكاليف بضمان واسعار منافسة",
        "اشتراك قنوات رياضية IPTV جميع الدوريات بجودة عالية",
        "للطلب راسلنا واتساب نسوي واجبات وتقارير وعروض",
        "عروض خاصة على رسائل الماجستير والدكتوراه لفترة محدودة",
        "فريق مختص لحل الاختبارات والكويزات تواصل معنا",
    ],
    "neg_link": [
        "https://t.me/araam_edu1/3802070", "t.me/+9MW9dltiKdkMGIO",
        "chat.whatsapp.com/AbCdEfGh", "wa.me/966540383398",
        "اللي تبي نقل للجامعة من غرب الرياض https://t.me/+abc",
        "رابط مجموعة المادة t.me/joinchat/xyz",
    ],
    "neg_other": [
        "الواجب صعب", "المشروع طويل", "التكليف متعب", "الله يوفق الجميع",
        "تم تسليم الواجب الحمد لله", "خلصت المشروع اخيرا", "بالتوفيق يا شباب",
        "المحاضرة اليوم مملة", "الدكتور شرح المادة بسرعة", "نزلت درجات الاختبار",
        "ابي اعرف درجات الواجب نزلت ولا لا", "ابي اعرف وش قال الدكتور عن المشروع",
        "مين راح يحضر محاضرة المشاريع بكرا", "مين خلص الواجب يرسله لي اشوف الحل",
        "احد عنده ملخص المادة يرسله", "من صور سبورة المحاضرة اليوم",
        "مشروع التخرج كان صعب بس خلصته الحمد لله", "سويت مشروعي بنفسي واخذت الدرجة كاملة",
    ],
}

_CATEGORY_TERMS: dict[str, set[str]] = {
    "homework": {"واجب", "واجبات", "هومورك", "homework"},
    "projects": {"مشروع", "مشاريع", "تخرج", "project"},
    "assignments": {"تكليف", "تكاليف", "اسايمنت", "assignment"},
    "medical_excuse": {"صحتي", "باركود", "اعذار"},
    "companion_excuse": {"مرافق", "مرافقة", "مريض", "مستشفى", "مستشفي"},
    "postgraduate": {"ماجستير", "دكتوراه", "رسالة", "رسائل", "رسالتي", "رسالت", "spss"},
    "research": {"بحث", "بحوث"},
    "reports": {"تقرير", "تقارير"},
    "presentations": {"عرض", "عروض", "بوربوينت", "برزنتيشن"},
    "exams": {"اختبار", "اختبارات", "امتحان", "كويز", "كويزات", "فاينل", "ميد"},
    "tutoring": {"شرح", "مادة", "مواد", "درس", "دروس", "محاضرة", "احصاء", "رياضيات"},
    "summaries": {"ملخص", "ملخصات", "تلخيص"},
    "translation": {"ترجمة", "مترجم"},
    "editing": {"تنسيق", "تدقيق", "مراجعة", "تصحيح"},
    "statistics": {"تحليل", "إحصائي", "احصاء", "إحصاء", "spss", "استبيان"},
    "programming": {"برمجة", "كود", "موقع", "تطبيق"},
    "design": {"تصميم", "بوستر", "شعار", "انفوجرافيك"},
    "cv": {"cv", "سيرة", "سيره", "ذاتية", "ذاتيه"},
}
_WANT = {"ابي", "ابغى", "ابغي", "ابغا", "اريد", "احتاج", "محتاج", "محتاجة", "ادور", "ابحث", "ودي", "طالب", "مطلوب", "ساعدوني", "ساعدني", "يلزمني", "نفسي", "مضطر", "مضطرة", "تكفون", "تكفى", "فزعتكم", "يفزع", "بغيت", "حاجتي", "ضروري"}
_PERSON = {"احد", "حد", "شخص", "واحد", "وحده", "مدرس", "مدرسة", "استاذ", "مهندس", "مبرمج", "كاتب", "باحث", "مكتب", "فريق", "احدكم", "حولكم", "معارفكم", "دكتور", "مصمم", "مترجم"}
_ACTION = {"يحل", "تحل", "حل", "يسوي", "تسوي", "يكتب", "تكتب", "يخلص", "تخلص", "يجهز", "تجهز", "يطلع", "تطلع", "يساعد", "يقدر", "تقدر", "يراجع", "ينسق", "يعدل", "يترجم", "يشرح", "ينفذ", "ينجز", "يلخص", "يدقق", "يصمم", "يبرمج", "يحلل", "يدرس", "يحضر", "يضبط", "يظبط", "يشتغل", "يكمل", "ينهي", "يعد", "يحضرني", "يفهمني", "يعلمني", "يصلح", "يرتب", "يجهزلي", "ينقذني", "تنقذني", "ينقذ", "يفزع"}
_QUESTION = {"مين", "منو", "من", "هل", "فيه", "يوجد", "عندكم", "عنده", "عندها", "تعرفون", "تعرف", "يعرف"}
_OFFER = {"نقدم", "نوفر", "متوفر", "متاح", "خدماتنا", "اسعار", "خصم", "للتواصل", "احجز", "عروض", "باقات", "ضمان", "راسلنا", "راسلني", "للطلب", "للحجز", "كلمنا", "اشترك"}
_INFO = {"متى", "وين", "اين", "كم", "ليش", "لماذا", "كيف", "وش", "ايش"}
_PAST = {"كان", "كانو", "كانوا", "قال", "قالوا", "قالت", "سوينا", "عملنا", "اذكر", "تتذكر", "تتذكرون", "ذكريات", "سمعت", "خلصت", "سلمت", "قدمت", "امس", "العام", "زمان"}
_ADVICE = {"تنصحوني", "تنصحني", "انصحوني", "رايكم", "رايك"}
_DEADLINE = {"تسليم", "بيتسلم", "يسلم", "قبل", "اليوم", "بكرا", "الحين", "ضروري", "مستعجل", "الليلة"}
_BENEFICIARY = {"لي", "لنا", "عندي", "معي", "حقي"}
_FILLER = {
    "السلام", "عليكم", "مرحبا", "هلا", "اهلا", "يا", "شباب", "بنات", "جماعة",
    "تكفون", "ضروري", "اليوم", "بكرا", "الحين", "الان", "بس", "طيب", "شكرا",
    "يعطيكم", "العافية", "لو", "سمحت", "سمحتم", "في", "من", "على", "الى",
    "عن", "ان", "ما", "لا", "هذا", "هذه", "لي", "مع", "قبل", "بعد", "كل",
}
_DIACRITICS = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u0640]")
_CHAR_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ة": "ه", "ى": "ي", "ؤ": "و", "ئ": "ي"})


def normalize_ai_text(text: str) -> str:
    value = (text or "").lower()
    value = _DIACRITICS.sub("", value).translate(_CHAR_MAP)
    value = re.sub(r"(.)\1{2,}", r"\1", value)
    value = re.sub(r"([اوي])\1+", r"\1", value)
    value = re.sub(r"[^\w\s/+.-]", " ", value, flags=re.UNICODE)
    return re.sub(r"\s+", " ", value).strip()


def _stem(token: str) -> str:
    t = token.strip(".,،؛:!?؟()[]{}\"'«»")
    for prefix in ("وال", "بال", "فال", "كال", "لل", "ال", "و", "ف", "ب", "ل", "ك"):
        if t.startswith(prefix) and len(t) - len(prefix) >= 3:
            t = t[len(prefix):]
            break
    for suffix in ("لي", "ني", "نا", "ها", "هم", "كم", "ون", "ين", "ات", "ه", "ي"):
        if t.endswith(suffix) and len(t) - len(suffix) >= 3:
            t = t[: -len(suffix)]
            break
    return t


def _tokens(text: str) -> list[str]:
    return [t for t in normalize_ai_text(text).split() if t and t not in _FILLER]


def _concept_of(token: str) -> str:
    stem = _stem(token)
    for name, words in (
        ("WANT", _WANT), ("PERSON", _PERSON), ("ACTION", _ACTION),
        ("QUESTION", _QUESTION), ("OFFER", _OFFER), ("INFO", _INFO),
        ("PAST", _PAST), ("ADVICE", _ADVICE),
    ):
        if token in words or stem in {_stem(w) for w in words}:
            return name
    for cat, words in _CATEGORY_TERMS.items():
        if token in words or stem in {_stem(w) for w in words}:
            return "TASK"
    return "X"


def _features(text: str) -> list[str]:
    toks = _tokens(text)
    stems = [_stem(t) for t in toks]
    feats = [f"w:{s}" for s in stems]
    feats += [f"b:{a}_{b}" for a, b in zip(stems, stems[1:])]
    feats += [f"t:{a}_{b}_{c}" for a, b, c in zip(stems, stems[1:], stems[2:])]
    token_set = set(toks) | set(stems)
    for name, words in (
        ("want", _WANT), ("person", _PERSON), ("action", _ACTION),
        ("question", _QUESTION), ("offer", _OFFER), ("info", _INFO),
        ("past", _PAST), ("advice", _ADVICE), ("deadline", _DEADLINE),
        ("beneficiary", _BENEFICIARY),
    ):
        if token_set & {_stem(w) for w in words}:
            feats.append(f"concept:{name}")
    for cat, words in _CATEGORY_TERMS.items():
        if token_set & {_stem(w) for w in words}:
            feats.append(f"cat:{cat}")
    # Sentence shape: concept sequence bigrams capture *who wants what done*
    # ("WANT PERSON ACTION TASK") vs narrative/ad shapes, generalising to
    # phrasings never seen verbatim.
    concepts = [_concept_of(t) for t in toks]
    feats += [f"s:{a}>{b}" for a, b in zip(concepts, concepts[1:])]
    feats.append("shape:" + ">".join(c for c in concepts if c != "X")[:80])
    if re.search(r"https?://|t\.me/|wa\.me/|whatsapp\.com", normalize_ai_text(text)):
        feats.append("concept:link")
    if "؟" in text or "?" in text:
        feats.append("concept:question_mark")
    return feats


@dataclass(frozen=True)
class AIResult:
    matched: bool
    category: str = "other"
    confidence: float = 0.0
    reason: str = ""
    source: str = "local"

    @property
    def label(self) -> str:
        return CATEGORY_LABELS.get(self.category, self.category)

    @property
    def score(self) -> int:
        return max(0, min(10, round(self.confidence * 10)))


class LocalAIClassifier:
    """Naive Bayes over built-in + user-taught examples (retrain = rebuild)."""

    def __init__(
        self,
        user_examples: list[str] | None = None,
        positive_feedback: list[str] | None = None,
        negative_feedback: list[str] | None = None,
    ) -> None:
        self._counts: dict[str, Counter[str]] = defaultdict(Counter)
        self._docs: Counter[str] = Counter()
        self._vocab: set[str] = set()
        for cat, examples in TRAINING_EXAMPLES.items():
            for ex in examples:
                self._train(cat, ex, weight=1)
        for cat, examples in NEGATIVE_EXAMPLES.items():
            for ex in examples:
                # Negatives weigh more: precision matters more than recall.
                self._train(cat, ex, weight=3)
        self.user_examples = list(user_examples or [])
        for ex in self.user_examples:
            cat = self._guess_category(ex)
            # Taught examples weigh more: the owner/client trained them.
            self._train(cat, ex, weight=4)
        self.positive_feedback = list(positive_feedback or [])
        for ex in self.positive_feedback:
            self._train(self._guess_category(ex), ex, weight=6)
        self.negative_feedback = list(negative_feedback or [])
        for ex in self.negative_feedback:
            self._train("neg_feedback", ex, weight=8)

    def _train(self, category: str, text: str, weight: int = 1) -> None:
        feats = _features(text)
        if not feats:
            return
        self._docs[category] += weight
        for feat in feats:
            self._counts[category][feat] += weight
            self._vocab.add(feat)

    def _guess_category(self, text: str) -> str:
        token_set = set(_tokens(text)) | {_stem(t) for t in _tokens(text)}
        if token_set & {_stem(w) for w in _CATEGORY_TERMS["companion_excuse"]}:
            return "companion_excuse"
        if "عذر" in token_set:
            return "medical_excuse"
        if {"دراسات", "عليا"} <= token_set or ({"خطه", "بحث"} <= token_set) or ({"تحليل", "احصائي"} & token_set == {"تحليل", "احصائي"}):
            return "postgraduate"
        best, best_hits = "other", 0
        for cat, words in _CATEGORY_TERMS.items():
            hits = len(token_set & {_stem(w) for w in words})
            if hits > best_hits:
                best, best_hits = cat, hits
        return best

    def classify(self, text: str, sensitivity: str = "balanced") -> AIResult:
        normalized = normalize_ai_text(text)
        if re.fullmatch(r"(?:https?://)?(?:t\.me|telegram\.me)/\S+|(?:https?://)?wa\.me/\S+", normalized):
            return AIResult(False, confidence=0.03, reason="رابط فقط")
        toks = _tokens(text)
        if len(toks) < 2:
            return AIResult(False, confidence=0.03)
        stems = {_stem(t) for t in toks}
        token_set = set(toks) | stems

        def has(words: set[str]) -> bool:
            return bool(token_set & {_stem(w) for w in words})

        category = self._guess_category(text)
        has_category = category != "other"
        want, person, action = has(_WANT), has(_PERSON), has(_ACTION)
        question, info = has(_QUESTION), has(_INFO)
        offer_hits = len(token_set & {_stem(w) for w in _OFFER})
        past, advice = has(_PAST), has(_ADVICE)
        ready = bool(token_set & {"جاهز", "جاهزه", "حل"})
        intent = bool(
            (want and (action or person or has_category))
            or (person and action and has_category)
            or (question and action and (person or has_category))
            or (question and ready and has_category)
        )
        if info and not (want or person):
            intent = False
        if advice and not (person and action and has_category):
            intent = False
        if past and not want:
            intent = False
        if offer_hits >= 2 and not want:
            intent = False

        def best_sim(examples: list[str]) -> float:
            best = 0.0
            for ex in examples:
                ex_stems = {_stem(t) for t in _tokens(ex)}
                if ex_stems:
                    best = max(best, len(stems & ex_stems) / len(ex_stems))
            return best

        taught_sim = best_sim(self.user_examples)
        pos_sim = best_sim(self.positive_feedback)
        neg_sim = best_sim(self.negative_feedback)
        if neg_sim >= 0.75:
            return AIResult(False, category, 0.05, "مشابه لمستبعد نهائيًا")

        feats = _features(text)
        total_docs = sum(self._docs.values()) or 1
        vocab_size = max(1, len(self._vocab))
        log_probs: dict[str, float] = {}
        for cat, counts in self._counts.items():
            denom = sum(counts.values()) + vocab_size
            lp = math.log((self._docs[cat] + 1) / (total_docs + len(self._counts)))
            for feat in feats:
                lp += math.log((counts.get(feat, 0) + 1) / denom)
            log_probs[cat] = lp
        peak = max(log_probs.values()) if log_probs else 0.0
        weights = {c: math.exp(v - peak) for c, v in log_probs.items()}
        total_w = sum(weights.values()) or 1.0
        request_prob = sum(
            w for c, w in weights.items() if not c.startswith("neg_")
        ) / total_w
        pos_cats = {c: w for c, w in weights.items() if not c.startswith("neg_")}
        best_cat = max(pos_cats, key=pos_cats.get) if pos_cats else category
        if has_category:
            best_cat = category

        confidence = 0.15 + 0.7 * request_prob
        if want and action and has_category:
            confidence += 0.1
        elif person and action and has_category:
            confidence += 0.08
        if question and action and has_category:
            confidence += 0.04
        if has(_DEADLINE) and intent:
            confidence += 0.03
        if taught_sim >= 0.6 and intent:
            confidence = max(confidence, 0.7 + 0.25 * taught_sim)
        if pos_sim >= 0.6 and intent:
            confidence = max(confidence, 0.72 + 0.25 * pos_sim)
        if neg_sim >= 0.45:
            confidence -= 0.35 * neg_sim
        if past and not want:
            confidence = min(confidence, 0.3)
        if advice and not (person and action):
            confidence = min(confidence, 0.35)
        if offer_hits >= 2 and not want:
            confidence = min(confidence, 0.25)
        if not intent:
            confidence = min(confidence, 0.45)
        confidence = max(0.0, min(0.98, confidence))
        threshold = {"conservative": 0.8, "balanced": 0.68, "broad": 0.55}.get(sensitivity, 0.68)
        matched = bool(intent and (has_category or taught_sim >= 0.6 or pos_sim >= 0.6)
                       and confidence >= threshold)
        label = CATEGORY_LABELS.get(best_cat, best_cat)
        reason = f"ذكاء محلي: {label} · ثقة {round(confidence * 100)}%" if matched else ""
        return AIResult(matched, best_cat, round(confidence, 3), reason, "local")


_CLASSIFIER_CACHE: dict[tuple, LocalAIClassifier] = {}


def get_local_classifier(user_examples=None, positive_feedback=None,
                         negative_feedback=None) -> LocalAIClassifier:
    key = (tuple(user_examples or ()), tuple(positive_feedback or ()),
           tuple(negative_feedback or ()))
    clf = _CLASSIFIER_CACHE.get(key)
    if clf is None:
        if len(_CLASSIFIER_CACHE) > 32:
            _CLASSIFIER_CACHE.clear()
        clf = LocalAIClassifier(list(key[0]), list(key[1]), list(key[2]))
        _CLASSIFIER_CACHE[key] = clf
    return clf


def classify_local(text: str, sensitivity: str = "balanced",
                   user_examples: list[str] | None = None,
                   positive_feedback: list[str] | None = None,
                   negative_feedback: list[str] | None = None) -> AIResult:
    return get_local_classifier(
        user_examples, positive_feedback, negative_feedback
    ).classify(text, sensitivity)


async def classify_external(
    text: str,
    *,
    api_key: str,
    model: str,
    base_url: str = "https://api.openai.com/v1",
    timeout: float = 12.0,
) -> AIResult | None:
    """Optional OpenAI-compatible provider. Returns None on any failure.

    Only called when the user configured a key in .env AND enabled the
    external toggle in the bot. Never logs the key or the message.
    """
    if not api_key or not model:
        return None
    try:
        import httpx

        prompt = (
            "صنّف رسالة طالب سعودي. أجب JSON فقط: "
            '{"matched":true/false,"category":"homework|projects|assignments|'
            'medical_excuse|companion_excuse|postgraduate|other",'
            '"confidence":0.0-1.0,"reason":"سبب قصير"}. '
            "matched تعني أنه يطلب من أحد تنفيذ خدمة، لا إعلان خدمة ولا سؤال معلومات.\n"
            f"الرسالة: {text[:800]}"
        )
        async with httpx.AsyncClient(timeout=timeout) as http:
            resp = await http.post(
                base_url.rstrip("/") + "/chat/completions",
                headers={"Authorization": f"Bearer {api_key}"},
                json={
                    "model": model,
                    "temperature": 0,
                    "messages": [{"role": "user", "content": prompt}],
                },
            )
            resp.raise_for_status()
            content = resp.json()["choices"][0]["message"]["content"]
        data = json.loads(re.search(r"\{.*\}", content, re.S).group(0))
        category = str(data.get("category", "other"))
        if category not in CATEGORY_LABELS:
            category = "other"
        confidence = max(0.0, min(1.0, float(data.get("confidence", 0))))
        matched = bool(data.get("matched")) and confidence >= 0.6
        label = CATEGORY_LABELS.get(category, category)
        reason = f"ذكاء خارجي: {label} · ثقة {round(confidence * 100)}%" if matched else ""
        return AIResult(matched, category, round(confidence, 3), reason, "external")
    except Exception:
        return None
